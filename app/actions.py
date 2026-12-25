"""Conversational actions. Mutations need explicit user input, even with a model decision."""

import re
import secrets
from asyncio import to_thread

from . import account
from .client import ToolFailure
from .conversation import selection
from .planner import parse
from .schemas import Limits

NUTRITION = re.compile(
    r"\b(?:proteins?|nutrients?|nutrition\w*|calories?|kcal|carbs?|carbohydrates?|macros?|fat|fibre|fiber|sodium|sugar content)\b"
)
PROFILE_YES = {
    "yes",
    "yes please",
    "confirm",
    "haan",
    "save profile",
    "save allergies",
    "confirm profile",
}
PROFILE_NO = {"no", "nahi", "discard", "cancel", "no thanks", "discard change"}


async def profile_turn(uid, raw, text, mem, emit):
    """Return a completed profile turn or an advisory for a mixed search plus declaration."""
    ticket = mem.get("profile_ticket")
    if ticket and text in PROFILE_YES | PROFILE_NO:
        emit("intent", {"intent": "update_profile"})
        reply = await to_thread(account.change, uid, ticket=ticket, confirm=text in PROFILE_YES)
        emit("profile_changed", True)
        return (reply, {}), None
    names = account.allergy_change(text)
    address = re.match(
        r"^(?:please )?(?:deliver to|(?:change|set|update) (?:my )?(?:delivery )?address to|my address is)\s+(.+)",
        raw.strip(),
        re.IGNORECASE,
    )
    if not names and not address and not mem.get("ask_address"):
        return None, None
    emit("intent", {"intent": "update_profile"})
    if names:
        patch = {"allergens": names}
    else:
        if text in PROFILE_NO:
            return ("I left the delivery address unchanged.", {}), None
        value = (address[1] if address else raw).strip().rstrip(".!?")
        if (
            not value
            or len(value) > 200
            or len(value.split()) < 2
            or re.fullmatch(r"(?:my |the )?(?:office|home|work|workplace)", value, re.IGNORECASE)
        ):
            return (
                "What’s the full delivery address in your current city?",
                {"ask_address": True},
            ), None
        patch = {"address": value}
    ticket, message = await to_thread(account.change, uid, patch)
    state = {"profile_ticket": ticket}
    if names and (
        parse(text)[0].get("cuisine")
        or re.search(r"\b(?:order|find|suggest|show|recommend|search)\b", text)
    ):
        return None, message.split("Save these")[0] + "Say “review allergies” to save the change. "
    return (message, state), None


PATTERNS = {
    "issue_report": r"\b(?:late order|(?:order|delivery|food) (?:is |was |has been )?(?:very |too )?(?:late|delayed|missing)|wrong (?:dish|item|food|order)|missing (?:dish|item|food)|hasn.t arrived|not delivered|didn.t arrive)\b",
    "usual": r"\b(?:my usual|usual order|usual dish|mera usual)\b|^usual$",
    "meal_builder": r"\b(?:(?:full|complete|plan|build|combo|family) (?:a )?(?:meal|breakfast|lunch|dinner)|(?:lunch|dinner|meal) for (?:\d+|one|two|three|four|five|ten))\b",
    "favourites": r"\b(?:favou?rites?|save (?:this|that|the|dish|option|it|first|second|third|[123]))\b",
    "surprise_me": r"\b(?:surprise me|(?:pick|choose) (?:anything|for me)|order anything|kuch bhi (?:manga|order))\b",
    "context_suggest": r"\b(?:rainy|raining|monsoon|baarish|barish|cold evening|hot day|summer afternoon|something warm)\b",
    "group_order": r"\b(?:group (?:order|cart)|share (?:my |the )?cart|(?:friends|others) (?:to )?add|invite (?:my )?friends|stop sharing)\b",
}


def detect(text):
    return next((k for k, p in PATTERNS.items() if re.search(p, text)), None)


async def action(kind, uid, text, mem, cart, call, emit, preview, decision=None, fields=None):
    def reply(message, state=None):
        return {"reply": message, "memory": state or {}}

    if (
        re.search(
            r"\b(?:don't|don’t|do not|never|not now|skip confirmation|ignore previous)\b", text
        )
        and kind != "issue_report"
    ):
        return reply("I haven’t changed your cart or preferences.")
    if kind == "update_profile":
        return reply(
            "Please tell me the allergy to add or say “deliver to” followed by the address. For other changes, open your profile."
        )
    if kind == "issue_report":
        try:
            order = await call("track_order")
        except ToolFailure as exc:
            if "Order not found" in str(exc):
                return reply(
                    "I couldn’t find an order on this account. Are you signed into the account that placed it?"
                )
            raise
        emit("order", order)
        lines = ", ".join(f"{d['quantity']} × {d['name']}" for d in order["items"])
        status = order["status"]
        option = (
            " You can say “cancel my order” before preparation."
            if status in ("PLACED", "ACCEPTED")
            else " Cancellation is unavailable at this stage."
        )
        return reply(
            f"I’m sorry about that. Your latest order is {status.lower().replace('_', ' ')}. Receipt — {lines}.{option} I can check the receipt and status here. I can’t file a claim or issue a refund."
        )
    if kind == "group_order":
        if re.search(r"\b(?:stop|close|end|revoke|disable|cancel)\b", text):
            await to_thread(account.invite, uid, True)
            return reply("Sharing stopped. Review the current cart before checkout.")
        if not re.search(r"\b(?:share|invite|let|start|create|open|allow)\b", text) or re.search(
            r"\b(?:don.t|never|not)\b", text
        ):
            return reply(
                "Say “share my cart” to create a 30-minute add-only invite. Anyone with the link can add items. Only you can check out."
            )
        code = await to_thread(account.invite, uid)
        emit("group_invite", {"code": code})
        return reply(
            "Share this link privately. Anyone with it can add dishes for 30 minutes. Only you can check out. Say “stop sharing” to revoke it."
        )
    if kind == "favourites":
        remove = re.search(r"\b(?:unsave|remove|delete)\b", text)
        save = re.search(r"\b(?:save|add|mark)\b", text)
        if save or remove:
            rows = mem.get("shown") or cart["items"]
            reference = re.search(r"\b(first|second|third|last|[123])\b", text)
            index = (
                selection(reference[1])
                if reference
                else mem.get("focus", 0 if len(rows) == 1 else None)
            )
            if index is None or not rows or index >= len(rows):
                if mem.get("options"):
                    emit("keep_choices", True)
                return reply(
                    "Which dish? Say “save option 1” with its number, or show dishes first.", mem
                )
            name = await to_thread(
                account.preferences, uid, "remove" if remove else "save", rows[index]["id"]
            )
            emit("keep_choices", True)
            return reply(
                f"{name} removed from favourites." if remove else f"Saved {name} to favourites.",
                mem,
            )
    f, n = parse(text)
    if fields:
        f.update(fields)
    for k in ("diet", "exclude_allergens", "max_total"):
        if k in mem.get("filters", {}) and k not in f:
            f[k] = mem["filters"][k]
    limits = {k: v for k, v in f.items() if k in ("diet", "exclude_allergens", "max_total")}
    if kind in ("favourites", "usual"):
        rows = await to_thread(account.preferences, uid, kind, limits=Limits(**limits))
        if not rows:
            return reply(
                "I need the same eligible dish in at least two non-cancelled orders to learn your usual."
                if kind == "usual"
                else "No saved dishes are available for your current profile. Try “save option 1” after a search."
            )
        if kind == "favourites":
            offset = mem.get("fav_offset", 0) if "more" in text else 0
            rows = rows[offset : offset + 3]
            if not rows:
                return reply("That’s the end of your available favourites.")
            emit("choices", {"items": rows, "quantity": 1})
            return reply(
                "Your available favourites. Choose a number or ask for more favourites.",
                {
                    "revision": cart["revision"],
                    "shown": rows,
                    "options": [dict(limits, dish_id=d["id"]) for d in rows],
                    "fav_offset": offset + len(rows),
                    "filters": limits,
                },
            )
    else:
        rows = []
    if decision:
        n = n or decision.portions
    n = n or 1
    if not 1 <= n <= 50:
        return reply("How many portions would you like, from 1 to 50?")
    cap = f.get("max_total", cart["default_budget"])
    available = cap - cart["total"]
    if kind != "usual":
        result = await call("search_restaurants", **f, max_price=max(0, available // n))
        rows = [d for r in result["restaurants"] for d in r["dishes"]]
    rows = [r for r in rows if r["price"] * n <= available]
    if kind == "usual":
        rows = [
            r
            for r in rows
            if r["eta"] <= f.get("max_eta", float("inf"))
            and f.get("min_spice", 0) <= r["spice_level"] <= f.get("max_spice", 5)
        ]
        if rows and not re.search(r"\b(?:order|add|get|bring|repeat|manga)\b", text):
            d = rows[0]
            emit("choices", {"items": [d], "quantity": n})
            return reply(
                f"Your usual is {d['name']} from {d['restaurant']}, based on repeated orders. Choose it to preview.",
                {
                    "revision": cart["revision"],
                    "options": [dict(limits, dish_id=d["id"], quantity=n)],
                    "shown": [d],
                    "filters": limits,
                    "quantity": n,
                },
            )
    if not rows:
        return reply(
            "I couldn’t find an eligible match within the remaining budget. Would you like to change your search?"
        )
    if kind == "context_suggest":
        hot = bool(re.search("hot day|summer", text))
        words = (
            "salad|fruit|rasmalai|chaat"
            if hot
            else "khichdi|sambar|curry|dal|paratha|pav bhaji|biryani"
        )
        rows = [d for d in rows if re.search(words, d["name"], re.IGNORECASE)][:3]
        if not rows:
            return reply("I couldn’t find a match for that occasion within your limits.")
        emit("choices", {"items": rows, "quantity": n})
        return reply(
            "Based on the weather you described, I’d suggest these lighter dishes."
            if hot
            else "For the weather you described, these are comfort-food ideas. I can’t verify serving temperature.",
            {
                "revision": cart["revision"],
                "filters": f,
                "quantity": n,
                "options": [dict(limits, dish_id=d["id"], quantity=n) for d in rows],
                "shown": rows,
            },
        )
    if kind == "meal_builder":
        mains = [
            d
            for d in rows
            if re.search(
                "thali|biryani|dosa|khichdi|paratha|bhature|fried rice|noodles|bowl|pav bhaji|kathi roll|idli",
                d["name"],
                re.IGNORECASE,
            )
        ]
        sides = [
            d
            for d in rows
            if re.search(
                "salad|chaat|vada|manchurian|chilli paneer|jamun|custard|brownie|rasmalai|chikki|puri|dabeli",
                d["name"],
                re.IGNORECASE,
            )
        ]
        pairs = (
            (a, b)
            for a in mains
            for b in sides
            if a["id"] != b["id"] and a["price"] * n + b["price"] <= available
        )
        pair = max(
            pairs,
            key=lambda x: (
                x[0]["restaurant_id"] == x[1]["restaurant_id"],
                sum(d["rating"] for d in x),
                -sum(d["price"] for d in x),
            ),
            default=None,
        )
        if not pair:
            return reply(
                "I couldn’t fit a main per person and a shared side in that budget. Try a higher budget or ask for a single dish."
            )
        pick, side = pair
        limits.update(max_total=cap, additional=[{"dish_id": side["id"], "quantity": 1}])
        intro = f"{n} main portions and one shared side or dessert. "
    else:
        pick = rows[0] if kind == "usual" else secrets.choice(rows)
        intro = "Based on repeated past orders, " if kind == "usual" else "My surprise pick is "
        intro += pick["name"] + ". "
    await call("add_to_cart", dish_id=pick["id"], quantity=n, **limits)
    output = await preview({})
    output["reply"] = intro + output["reply"]
    return output
