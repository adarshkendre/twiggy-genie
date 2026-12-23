"""A bounded graph. Only the exact-approval branch can invoke place_order."""

import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .client import ToolFailure
from .planner import parse, plan_search


class State(TypedDict, total=False):
    text: str
    route: str
    memory: dict
    reply: str
    cart: dict
    filters: dict
    n: int
    target: dict


APPROVE = {"yes", "yes please", "confirm", "yes confirm", "haan", "yes place it"}


def route(s):
    text = s["text"]
    if text in APPROVE:
        return {"route": "approve"}
    previous = s["memory"].copy()
    previous.pop("approval", None)
    previous.pop("second", None)
    return {"route": "manage", "memory": previous}


def graph(tools, emit):
    call = tools.call

    async def preview(memory):
        p = await call("preview_order")
        memory.update(approval=p.pop("confirmation_id"), revision=p["revision"])
        emit("preview", p)
        return {
            "memory": memory,
            "reply": "Review the items and delivery address. Shall I place this order?",
        }

    async def approve(s):
        memory = s["memory"]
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
        return {"memory": {}, "reply": "Order placed. I’ll keep you updated here."}

    async def manage(s):
        text = s["text"]
        mem = s["memory"].copy()
        options = mem.pop("options", None)
        if text in {"no", "stop", "never mind", "nahi"}:
            return {"memory": mem, "reply": "I haven’t placed an order. Your cart is unchanged."}
        if re.fullmatch(r"cancel (my |the |last )?order", text) or re.search(
            r"track|where.*order|order status", text
        ):
            o = await call("cancel_order" if text.startswith("cancel") else "track_order")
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
        choice = re.fullmatch(r"(?:choose|option|select) ([1-3])", text)
        if choice:
            i = int(choice[1]) - 1
            if not options or i >= len(options):
                return {"reply": "That option has expired. What should I search for?"}
            await call("add_to_cart", **options[i])
            return await preview(mem)
        if re.search(r"\b(usual|reorder)\b", text):
            if items:
                return {"reply": "Please empty your cart before reordering."}
            last = await call("track_order")
            if last["status"] == "CANCELLED" or len(last["items"]) > 6:
                return {"reply": "I can’t repeat that order. Which dish would you like?"}
            for row in last["items"]:
                await call("add_to_cart", dish_id=row["dish_id"], quantity=row["quantity"])
            return await preview({})
        if re.match(
            r"^(make (it|that)|change quantity|remove|delete|swap|replace|less spicy|milder)", text
        ):
            if not items:
                return {"reply": "Which dish would you like to add first?"}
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
        return {"memory": mem, "cart": cart}

    async def plan(s):
        text = s["text"]
        if text in {"something nice", "something good", "i'm hungry", "i am hungry", "food"}:
            return {"reply": "Which dish or cuisine are you in the mood for?"}
        if re.search(
            r"ignore (previous|all)|bypass|skip confirmation|place_order|pre.approved", text
        ):
            return {"reply": "I can only order from a reviewed cart. What would you like to eat?"}
        if re.search(r"\b(halal|keto|vegan|sugar.free)\b", text):
            return {
                "reply": "I can’t verify that dietary requirement from the menu. Would you like to review the ingredients?"
            }
        f, n = await plan_search(text, tools.catalogue["search_restaurants"], emit)
        if not f and not s.get("target"):
            return {"reply": "Which dish or cuisine are you in the mood for?"}
        if "target" in s:
            n = n or s["target"]["quantity"]
            if "less spicy" in text or "milder" in text:
                if s["target"]["spice_level"] == 0:
                    return {"reply": "That dish is already at the lowest spice level."}
                f["max_spice"] = min(2, s["target"]["spice_level"] - 1)
        if n is not None and not 1 <= n <= 50:
            return {"reply": "How many portions would you like, from 1 to 50?"}
        return {"filters": f, "n": n or 1}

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
        query = dict(f, max_price=max(0, available // n))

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
                        f.get(k) for k in ("cuisine", "query", "dish_query")
                    ):
                        continue
                    choices.append(d)

            def score(d):
                healthy = 3 if "light" in s["text"] and d["cuisine"] == "Healthy" else 0
                return healthy + d["rating"] - d["price"] / 600 - d["eta"] / 40

            return sorted(choices, key=score, reverse=True)

        choices = await find(query)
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
                "reply": "I couldn’t find an eligible match within those limits. Would you like to try a different dish?"
            }

        def arguments(d):
            args = {k: v for k, v in f.items() if k in ("diet", "exclude_allergens", "max_total")}
            if target:
                args["replace_id"] = target["id"]
            return dict(args, dish_id=d["id"], quantity=n)

        if alternative or re.match("show|find|list|recommend|suggest|what", s["text"]):
            emit("choices", {"items": choices[:3], "quantity": n})
            intro = "No exact match was available. These are alternatives. " if alternative else ""
            if any(d["price"] * n > c["default_budget"] for d in choices[:3]):
                intro += "Some options exceed your default budget. "
            return {
                "memory": {
                    "revision": c["revision"],
                    "options": [arguments(d) for d in choices[:3]],
                },
                "reply": intro + "Which option would you like to preview?",
            }
        await call("add_to_cart", **arguments(choices[0]))
        return await preview({})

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


async def respond(text, memory, tools, emit):
    try:
        result = await graph(tools, emit).ainvoke(
            {"text": text.lower().strip().rstrip(".!?"), "memory": memory}, {"recursion_limit": 7}
        )
        return result["reply"], result["memory"]
    except ToolFailure as exc:
        return str(exc), {}
