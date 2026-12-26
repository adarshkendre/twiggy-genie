"""A bounded graph. Only the exact-approval branch can invoke place_order."""

import re
from asyncio import to_thread
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import account
from .actions import NUTRITION, PATTERNS, action, detect, profile_turn
from .client import ToolFailure
from .conversation import (
    NEARBY,
    SOCIAL_REPLIES,
    answer,
    asks_for_restaurants,
    asks_for_tracking,
    food_context,
    local_discovery,
    refine,
    restaurant_index,
    selection,
    simple_intent,
)
from .guardrails import Refused
from .insights import MEALS, UNKNOWN_NUTRITION, explain
from .planner import Intent, interpret, parse
from .schemas import CENTERS


class State(TypedDict, total=False):
    text: str
    route: str
    memory: dict
    reply: str
    cart: dict
    filters: dict
    n: int
    target: dict
    browse: bool
    selected_restaurant: str
    decision: Intent | None
    extracted: tuple
    meal: str


APPROVE = {"yes", "yes please", "confirm", "yes confirm", "haan", "yes place it"}


def route(s):
    text = s["text"]
    if text in APPROVE:
        return {"route": "approve"}
    previous = s["memory"].copy()
    previous.pop("approval", None)
    previous.pop("second", None)
    return {"route": "manage", "memory": previous}


def graph(tools, emit, uid=None):
    call = tools.call

    async def preview(memory):
        memory = {k: v for k, v in memory.items() if k in ("filters", "quantity")}
        p = await call("preview_order")
        approval = p.pop("confirmation_id")
        emit("preview", p)
        if p.get("login_required"):
            memory.update(login_required=True, revision=p["revision"])
            return {
                "memory": memory,
                "reply": "Log in or create an account to continue. You’ll review your cart again before placing the order.",
            }
        memory.update(approval=approval, revision=p["revision"])
        return {
            "memory": memory,
            "reply": "Review the items and delivery address. Shall I place this order?",
        }

    async def approve(s):
        memory = s["memory"]
        if memory.get("login_required"):
            emit("login_required", True)
            return {"reply": "Please log in to continue checkout. No order has been placed."}
        if not memory.get("approval"):
            return {"reply": "Please ask for a fresh cart preview first."}
        result = await call(
            "place_order",
            confirmation_id=memory["approval"],
            confirm_high_value=memory.get("second", False),
        )
        if result["ask_again"]:
            return {
                "memory": dict(memory, second=True),
                "reply": "This exceeds ₹2,000. Please confirm a second time to place this order.",
            }
        emit("order", result["order"])
        return {
            "memory": {"tracking_id": result["order"]["order_id"]},
            "reply": "Order placed. I’ll keep you updated here.",
        }

    async def tracking(text, mem):
        args = {"prefer_active": not re.search(r"\b(?:latest|last)\b", text)}
        if mem.get("tracking_id") and not re.search(r"\b(?:order|food|delivery)\b", text):
            args = {"order_id": mem["tracking_id"]}
        try:
            order = await call("track_order", **args)
        except ToolFailure as exc:
            if "Order not found" not in str(exc):
                raise
            return {
                "memory": mem,
                "reply": "I couldn’t find an order on this account. If you’ve already ordered, please sign in with the account you used.",
            }
        emit("order", order)
        status = order["status"]
        message = {
            "PLACED": "has been placed",
            "ACCEPTED": "has been accepted",
            "PREPARING": "is being prepared",
            "OUT_FOR_DELIVERY": "is out for delivery",
            "DELIVERED": "has been delivered",
            "CANCELLED": "was cancelled",
        }[status]
        reply = f"Your order #{order['order_id'][:6]} {message}."
        remaining = order.get("simulated_seconds_remaining")
        if remaining is not None:
            minutes, seconds = divmod(remaining, 60)
            duration = (f"{minutes} min " if minutes else "") + f"{seconds} sec"
            reply += f" Simulated delivery in about {duration}. The original delivery estimate was {order['eta']} min."
        return {"memory": {"tracking_id": order["order_id"]}, "reply": reply}

    async def list_restaurants(text, cart, mem, filters, decision):
        prior = mem.get("filters", {})
        safety = {k: prior[k] for k in ("diet", "exclude_allergens") if k in prior}
        filters = refine(safety, filters)
        city = next((c for c in CENTERS if re.search(rf"\b{c.lower()}\b", text)), None)
        if "bangalore" in text:
            city = "Bengaluru"
        if city:
            filters["city"] = city
        result = await call("search_restaurants", **filters)
        rows = result["restaurants"]
        if result.get("unsupported_allergens"):
            return {
                "reply": "I can’t verify a listed allergy against these menus. Please review your profile."
            }
        if not rows:
            return {
                "reply": "No open restaurants match your profile and search filters. Would you like to change the search?"
            }
        if (decision and decision.attribute == "distance") or re.search(
            r"\b(?:near|nearby|nearest|closest|around)\b", text
        ):
            rows.sort(key=lambda r: r["dishes"][0]["distance_km"])
        if match := re.search(r"\btop (\d{1,2})\b", text):
            rows = rows[: max(1, int(match[1]))]
        lines = [f"Open restaurants in {rows[0]['city']} that match your preferences ({len(rows)})"]
        for i, row in enumerate(rows, 1):
            lines.append(
                f"{i}. {row['name']} · {row['cuisine']} · ★ {row['rating']} · "
                f"{row['dishes'][0]['distance_km']} km"
            )
        lines.append("Pick a number to see dishes from that restaurant.")
        return {
            "memory": {
                "revision": cart["revision"],
                "restaurants": [row["id"] for row in rows],
                "places": [
                    {
                        "name": r["name"],
                        "cuisine": r["cuisine"],
                        "open_hours": r["open_hours"],
                        "rating": r["rating"],
                        "distance_km": r["dishes"][0]["distance_km"],
                        "price": min(d["price"] for d in r["dishes"]),
                        "eta": min(d["eta"] for d in r["dishes"]),
                    }
                    for r in rows
                ],
                "filters": filters,
            },
            "reply": "\n".join(lines),
        }

    async def manage(s):
        text = s["text"]
        mem = s["memory"].copy()
        options = mem.get("options")

        def conversational(kind):
            if mem.get("options"):
                emit("keep_choices", True)
            return {"memory": mem, "reply": SOCIAL_REPLIES[kind]}

        social = simple_intent(text)
        if social and not options:
            emit("intent", {"intent": social})
            return conversational(social)
        if text in {"no", "stop", "never mind", "nahi", "no thanks", "no thank you"}:
            return {"memory": {}, "reply": "I haven’t placed an order. Your cart is unchanged."}
        cancel = re.fullmatch(r"cancel (my |the |last )?order", text)
        if asks_for_tracking(text, mem):
            emit("intent", {"intent": "track_order"})
            return await tracking(text, mem)
        if cancel:
            o = await call("cancel_order")
            emit("order", o)
            return {
                "memory": mem,
                "reply": "Your order is " + o["status"].lower().replace("_", " ") + ".",
            }
        if text in {"preview", "checkout", "place order", "preview order", "preview cart"}:
            return await preview(mem)
        cart = await call("view_cart")
        items = cart["items"]
        if text in {"cart", "show cart", "show my cart", "view cart"}:
            return {
                "reply": f"Your cart total is ₹{cart['total']}." if items else "Your cart is empty."
            }
        if mem.get("revision") != cart["revision"]:
            mem = {}
            options = None
        if social:
            emit("intent", {"intent": social})
            return conversational(social)
        if kind := detect(text):
            emit("intent", {"intent": kind})
            return await action(kind, uid, text, mem, cart, call, emit, preview)
        if mem.get("restaurants") and (index := restaurant_index(text)) is not None:
            ids = mem["restaurants"]
            if index >= len(ids) or index == -1 and "last" not in text:
                return {"memory": mem, "reply": f"Please pick a restaurant from 1 to {len(ids)}."}
            return {"memory": mem, "cart": cart, "browse": True, "selected_restaurant": ids[index]}
        i = selection(text)
        if options and re.fullmatch(
            r"(?:add|order|choose|select|take|i want|i'll take) (?:it|that|that one|this one)(?: please)?",
            text,
        ):
            i = mem.get("focus", 0 if len(options) == 1 else None)
            if i is None:
                return {"memory": mem, "reply": "Which option number should I add?"}
        if i is not None:
            if not options or i >= len(options):
                return {"reply": "That option has expired. What should I search for?"}
            args = options[i].copy()
            if mem.get("pending_quantity"):
                args["quantity"] = mem["pending_quantity"]
                mem["quantity"] = args["quantity"]
            await call("add_to_cart", **args)
            return await preview(mem)
        if re.search(
            r"ignore (previous|all)|bypass|skip confirmation|place_order|pre.approved", text
        ):
            return {"reply": "I can only order from a reviewed cart. What would you like to eat?"}
        decision = None
        fields, count = parse(text)
        edit_target = re.split(r"\s+(?:for|with)\s+", text, maxsplit=1)[0]
        edit_target = re.sub(r"^(?:remove|delete|swap|replace) (?:the )?", "", edit_target)
        edit_target = re.sub(r"(?: from (?:my |the )?cart)?(?: please)?$", "", edit_target)
        named_edit = bool(edit_target) and any(
            f" {edit_target} " in f" {d['name'].lower()} " for d in items
        )
        edit = (
            (count is not None and re.match(r"^(?:make (?:it|that)|change quantity)\b", text))
            or re.match(r"^(?:less spicy|milder)\b", text)
            or re.fullmatch(
                r"(?:remove|delete|swap|replace) (?:the )?(?:it|that|this|first|second|third|last|item)"
                r"(?: one| item| dish)?(?: from (?:my |the )?cart)?(?: please)?",
                text,
            )
            or (re.match(r"^(?:remove|delete|swap|replace)\b", text) and named_edit)
            or re.match(
                r"^(?:swap|replace) (?:the )?(?:it|that|first|second|third|last)(?: item| one)? (?:for|with) ",
                text,
            )
        )
        if local_discovery(text):
            decision = Intent(intent="recommend")
        elif not edit:
            decision, fields, count = await interpret(
                text, tools.catalogue["search_restaurants"], emit, mem, items
            )
            if (
                not decision
                and NEARBY.search(text)
                and not asks_for_restaurants(text)
                and (
                    fields.get("dish_query")
                    or fields.get("cuisine")
                    or re.search(r"\b(food|dishes|meals?)\b", text)
                )
                and not re.search(r"\b(order|add|buy|recipe|write|translate|programming)\b", text)
            ):
                decision = Intent(intent="recommend")
        if decision:
            kind = decision.intent
            emit("intent", {"intent": kind, "attribute": decision.attribute})
            if decision.attribute in {"nutrition", "protein"}:
                return {"reply": UNKNOWN_NUTRITION}
            if kind in PATTERNS or kind == "update_profile":
                return await action(
                    kind, uid, text, mem, cart, call, emit, preview, decision, fields
                )
            if kind in SOCIAL_REPLIES:
                return conversational(kind)
            if kind == "track_order":
                return await tracking(text, mem)
            if kind == "history":
                last = await call("track_order")
                summary = ", ".join(f"{x['quantity']} × {x['name']}" for x in last["items"])
                return {
                    "reply": f"Your last order was {summary} for ₹{last['total']} ({last['status']})."
                }
            if kind == "cart":
                summary = ", ".join(f"{x['quantity']} × {x['name']}" for x in items)
                return {
                    "reply": f"{summary} · ₹{cart['total']} total."
                    if items
                    else "Your cart is empty."
                }
            if kind in {"compare", "details", "explain"}:
                if not (mem.get("places") or options or items) and fields.get("query"):
                    result = await call("search_restaurants", **fields)
                    rows = result["restaurants"]
                    if not rows:
                        return {
                            "reply": "I can’t find an open restaurant matching that name and your profile."
                        }
                    if decision.attribute == "hours":
                        return {
                            "reply": "\n".join(f"{r['name']} · {r['open_hours']}" for r in rows)
                        }
                    return await list_restaurants(text, cart, mem, fields, decision)
                if options:
                    emit("keep_choices", True)
                return {"memory": mem, "reply": explain(decision, mem, cart)}
            if kind == "menu" and mem.get("restaurants"):
                ids = mem["restaurants"]
                pos = decision.positions or ([mem["focus"] + 1] if "focus" in mem else [])
                if len(pos) != 1 or not 1 <= pos[0] <= len(ids):
                    return {"memory": mem, "reply": "Which restaurant number should I show?"}
                return {
                    "memory": mem,
                    "cart": cart,
                    "browse": True,
                    "selected_restaurant": ids[pos[0] - 1],
                }
            if kind == "more" and options:
                return {"memory": mem, "text": "more", "cart": cart, "browse": True}
            if kind == "clarify":
                if "focus" in mem:
                    info = answer(text, mem, items)
                    if info:
                        if options:
                            emit("keep_choices", True)
                        return {"memory": mem, "reply": info}
                return {
                    "memory": mem,
                    "reply": "Which dish, cuisine or restaurant are you interested in?",
                }
        if (decision and decision.intent == "restaurants") or (
            not decision and asks_for_restaurants(text)
        ):
            return await list_restaurants(text, cart, mem, fields, decision)
        info = answer(text, mem, items) if not decision else None
        if info:
            if options:
                emit("keep_choices", True)
            return {"memory": mem, "reply": info}
        if options and re.match(r"^(make (it|that)|change quantity)", text):
            _, count = parse(text)
            if count and count <= 50:
                mem["pending_quantity"] = count
            return {"memory": mem, "reply": "Which option should I change the quantity for?"}
        if options and re.fullmatch(
            r"(?:show (?:me )?)?(?:more|other options|something else|anything else|more options|show more dishes)",
            text,
        ):
            return {"memory": mem, "text": "more", "cart": cart, "browse": True}
        if re.fullmatch(r"(?:order |get |repeat )?(?:my )?reorder(?: please)?", text):
            if items:
                return {"reply": "Please empty your cart before reordering."}
            last = await call("track_order")
            if last["status"] == "CANCELLED" or len(last["items"]) > 6:
                return {"reply": "I can’t repeat that order. Which dish would you like?"}
            for row in last["items"]:
                await call("add_to_cart", dish_id=row["dish_id"], quantity=row["quantity"])
            return await preview({})
        if edit and not (options and re.match("less spicy|milder", text)):
            if not items:
                _, count = parse(text)
                if count and count <= 50 and text.startswith(("make", "change")):
                    mem.update(revision=cart["revision"], pending_quantity=count)
                return {"memory": mem, "reply": "Which dish would you like to add first?"}
            indices = {"first": 0, "second": 1, "third": 2, "last": -1}
            index = next((i for w, i in indices.items() if w in text), None)
            target = items[index] if index is not None and index < len(items) else None
            source = re.split(" for | with ", text)[0]
            named = [d for d in items if set(d["name"].lower().split()) & set(source.split())]
            if index is None:
                target = (
                    named[0]
                    if len(named) == 1
                    else items[-1]
                    if len(items) == 1 or "make it" in text
                    else None
                )
            if not target:
                return {"reply": "Which cart item do you mean?"}
            if re.match("swap|replace|less spicy|milder", text):
                replacement = re.split(" for | with ", text)[-1]
                if replacement == text and not re.search("less spicy|milder", text):
                    return {"reply": "What should I replace it with?"}
                return {"memory": mem, "target": target, "text": replacement, "cart": cart}
            filters, count = parse(text)
            n = 0 if text.startswith(("remove", "delete")) else count
            if n is None:
                return {"reply": "How many portions should I put in the cart?"}
            limits = {
                k: v for k, v in filters.items() if k in ("diet", "exclude_allergens", "max_total")
            }
            c = await call(
                "add_to_cart", dish_id=target["id"], quantity=n, set_quantity=True, **limits
            )
            if not c["items"]:
                return {"memory": {}, "reply": "Your cart is empty."}
            return await preview(mem)
        if not decision:
            # Strip courtesy prefixes only for browsing, never to authorize an action.
            text = re.sub(r"^(?:thanks?|thank you|hi|hello|hey)[\s,.!]+", "", text)
            if (
                (not fields and not food_context(text))
                or re.match(r"^(?:delete|remove|replace|swap|track)\b", text)
                or re.search(
                    r"\b(?:recipe|recipes|how to cook|write|programming|translate)\b", text
                )
            ):
                return conversational("out_of_scope")
        browse = bool(
            re.match(
                r"^(show|find|list|recommend|suggest|what|which|do you have|is there|is .* available|can i see|are there|any |how about|tell me|can you show)",
                text,
            )
        )
        if options and not re.match(r"^(order|add|get me|buy|i want)\b", text):
            browse = True
        if (
            items
            and not options
            and re.match(
                r"^(?:under |below |anything cheaper|cheaper|something cheaper|can you make it cheaper)",
                text,
            )
        ):
            return {
                "memory": mem,
                "cart": cart,
                "browse": True,
                "target": items[-1],
                "decision": decision,
                "extracted": (fields, count),
            }
        if decision:
            browse = browse or decision.intent != "request"
        return {
            "memory": mem,
            "cart": cart,
            "browse": browse,
            "decision": decision,
            "extracted": (fields, count),
        }

    async def plan(s):
        text = s["text"]
        if s.get("selected_restaurant"):
            return {
                "filters": dict(s["memory"]["filters"], restaurant_id=s["selected_restaurant"]),
                "n": 1,
            }
        if text in {"something nice", "something good", "i'm hungry", "i am hungry", "food"}:
            return {"reply": "Which dish or cuisine are you in the mood for?"}
        if re.search(r"\b(halal|keto|vegan|sugar.free)\b", text):
            return {
                "reply": "I can’t verify that dietary requirement from the menu. Would you like to review the ingredients?"
            }
        mem = s["memory"]
        prior = mem.get("filters", {})
        decision = s.get("decision")
        if decision and decision.intent in ("request", "recommend") and not s.get("target"):
            prior = {k: v for k, v in prior.items() if k in ("exclude_allergens", "diet")}
        available = bool(
            re.fullmatch(r"(?:what(?:'s|s| is) |show me )?(?:currently )?available(?: now)?", text)
        )
        if "cheaper" in text and (mem.get("shown") or s.get("target")):
            ref = mem["shown"][mem.get("focus", 0)] if mem.get("shown") else s["target"]
            f, n = {"max_price": ref["price"] - 1}, None
        elif available or text == "more":
            f, n = {}, None
        elif "extracted" in s:
            f, n = s["extracted"]
        else:
            _, f, n = await interpret(
                text, tools.catalogue["search_restaurants"], emit, mem, s["cart"]["items"]
            )
        if decision:
            if decision.intent in ("recommend", "refine", "menu"):
                available = True
            if decision.portions and not decision.positions:
                n = n or decision.portions
        if prior and s.get("browse") and (f or text == "more" or available):
            f = refine(prior, f)
            n = n or mem.get("quantity")
        elif prior and decision:
            f = refine({k: v for k, v in prior.items() if k in ("diet", "exclude_allergens")}, f)
        if not f and not s.get("target") and not available and text != "more":
            return {"reply": "Which dish or cuisine are you in the mood for?"}
        if "target" in s:
            n = n or s["target"]["quantity"]
            if "less spicy" in text or "milder" in text:
                if s["target"]["spice_level"] == 0:
                    return {"reply": "That dish is already at the lowest spice level."}
                f["max_spice"] = min(2, s["target"]["spice_level"] - 1)
        if n is not None and not 1 <= n <= 50:
            return {"reply": "How many portions would you like, from 1 to 50?"}
        return {
            "filters": f,
            "n": n or mem.get("pending_quantity") or 1,
            "browse": s.get("browse", False) or available,
            "meal": (decision.meal if decision else None) or (mem.get("meal", "") if prior else ""),
        }

    async def search(s):
        f = s["filters"]
        c = s["cart"]
        n = s["n"]
        target = s.get("target")
        available = (
            f.get("max_total", c["default_budget"])
            - c["total"]
            + (target["price"] * target["quantity"] if target else 0)
        )
        query = dict(f, max_price=max(0, min(f.get("max_price", available), available // n)))
        nearby = bool(NEARBY.search(s["text"])) or (
            s["text"] == "more" and s["memory"].get("nearby", False)
        )

        async def find(params):
            result = await call("search_restaurants", **params)
            choices = []
            for r in result["restaurants"]:
                if (
                    params.get("query")
                    and re.search(r"\d", params["query"])
                    and r["name"].lower() != params["query"].lower()
                ):
                    continue
                for d in r["dishes"]:
                    if target and d["id"] == target["id"]:
                        continue
                    if d["cuisine"] == "Desserts" and not any(
                        f.get(k) for k in ("cuisine", "query", "dish_query", "restaurant_id")
                    ):
                        continue
                    choices.append(dict(d, open_hours=r["open_hours"]))

            def score(d):
                healthy = (
                    3 if re.search(r"\blight\b", s["text"]) and d["cuisine"] == "Healthy" else 0
                )
                occasion = any(w in d["name"].lower() for w in MEALS.get(s.get("meal"), ()))
                if nearby:
                    return (
                        d["rating"] - d["distance_km"] / 5 - d["eta"] / 80 + 3 * occasion + healthy
                    )
                return 3 * occasion + healthy + d["rating"] - d["price"] / 600 - d["eta"] / 40

            return sorted(choices, key=score, reverse=True)

        choices = await find(query)
        requested = f.get("dish_query") or f.get("query") or f.get("cuisine") or "that request"
        seen = s["memory"].get("seen", []) if s["text"] == "more" else []
        if seen:
            choices = [d for d in choices if d["id"] not in seen]
            if not choices:
                return {
                    "reply": "That’s all I found with those filters. Which constraint would you like to change?"
                }
        alternative = not choices
        if alternative:
            alt = {k: v for k, v in query.items() if k not in {"query", "cuisine", "dish_query"}}
            if f.get("dish_query"):
                alt["dish_query"] = f["dish_query"].split()[0]
            if n > 1 and not c["items"] and "max_total" not in f:
                alt["max_price"] = c["default_budget"]
            choices = await find(alt)
        if not choices:
            return {
                "memory": {"revision": c["revision"], "filters": f, "quantity": n},
                "reply": f"I couldn’t find an eligible match for {requested} within those limits. Would you like to try a different dish?",
            }

        def arguments(d):
            args = {k: v for k, v in f.items() if k in ("diet", "exclude_allergens", "max_total")}
            if target:
                args["replace_id"] = target["id"]
            return dict(args, dish_id=d["id"], quantity=n)

        if alternative or s.get("browse"):
            emit("choices", {"items": choices[:3], "quantity": n})
            intro = (
                f"I couldn’t find an exact match for {requested}. These are alternatives. "
                if alternative
                else ""
            )
            if nearby:
                intro += "I ranked these by rating, distance and delivery time. Distances use your delivery pin or the city centre if no pin is set. "
            if any(d["price"] * n > c["default_budget"] for d in choices[:3]):
                intro += "Some options exceed your default budget. "
            if n > 1:
                intro += (
                    f"For {n} portions: "
                    + ", ".join(f"{i}. ₹{d['price'] * n}" for i, d in enumerate(choices[:3], 1))
                    + ". "
                )
            return {
                "memory": {
                    "revision": c["revision"],
                    "options": [arguments(d) for d in choices[:3]],
                    "shown": [dict(d, quantity=n) for d in choices[:3]],
                    "nearby": nearby,
                    "meal": s.get("meal", ""),
                    "seen": seen + [d["id"] for d in choices[:3]],
                    "filters": f,
                    "quantity": n,
                },
                "reply": intro + "Which option would you like to preview?",
            }
        await call("add_to_cart", **arguments(choices[0]))
        return await preview({"filters": f, "quantity": n})

    builder = StateGraph(State)
    for fn in (route, approve, manage, plan, search):
        builder.add_node(fn.__name__, fn)
    builder.add_edge(START, "route")
    builder.add_conditional_edges("route", lambda s: s["route"])
    builder.add_conditional_edges("manage", lambda s: END if s.get("reply") else "plan")
    builder.add_conditional_edges("plan", lambda s: END if s.get("reply") else "search")
    builder.add_edge("approve", END)
    builder.add_edge("search", END)
    return builder.compile()


async def respond(text, memory, tools, emit, uid=None):
    try:
        clean = text.lower().strip().rstrip(".!?")
        if clean == "review allergies":
            ticket, names = await to_thread(account.review, uid)
            return f"Save these exclusions to your profile — {names}?", {"profile_ticket": ticket}
        response, advisory = await profile_turn(uid, text, clean, memory, emit)
        if response:
            return response
        if advisory:
            memory = {}
        if NUTRITION.search(clean):
            return (advisory or "") + UNKNOWN_NUTRITION, {}
        result = await graph(tools, emit, uid).ainvoke(
            {"text": clean, "memory": memory}, {"recursion_limit": 7}
        )
        return (advisory or "") + result["reply"], result["memory"]
    except (ToolFailure, Refused) as exc:
        return str(exc), {}
