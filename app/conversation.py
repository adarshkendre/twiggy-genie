"""Resolve references against structured MCP results, never instructions from menu text."""

import re

ORDINALS = {"first": 0, "second": 1, "third": 2, "last": -1, "1": 0, "2": 1, "3": 2}


def asks_for_restaurants(text):
    text = re.sub(
        r"\b(?:restaur[ae]nts?|resturants?|restraunts?|restarants?)\b", "restaurant", text
    )
    if re.search(r"\b(?:order|buy|add|checkout|cancel|swap|replace|closed)\b", text):
        return False
    if re.fullmatch(
        r"(?:what['’]?s|what is|which places are) open(?:ed)?(?: now| nearby| near me| in my city)?",
        text,
    ):
        return True
    if not re.search(r"\b(?:restaurant|places to eat|eateries)\b", text):
        return False
    return bool(
        re.search(
            r"\b(?:list|show|find|suggest|recommend|nearby|open|opened|available|near me|in my city|around me)\b",
            text,
        )
        or re.fullmatch(r"(?:any |all )?(?:restaurant|places to eat|eateries)", text)
        or re.match(r"(?:which|what|are there any) restaurant (?:are|serve|have|can|offer)", text)
    )


def restaurant_index(text):
    match = re.fullmatch(
        r"(?:(?:show|see|browse|view|choose|select)(?: me)? )?(?:the )?"
        r"(?:menu (?:of |for |from )?)?(?:the )?(?:restaurant |option )?"
        r"#?(first|second|third|last|\d{1,2})(?:st|nd|rd|th)?"
        r"(?: one| restaurant)?(?:'s)?(?: menu)?(?: please)?",
        text,
    )
    if match:
        value = match[1]
        return int(value) - 1 if value.isdigit() else ORDINALS[value]
    return None


def selection(text):
    m = re.fullmatch(
        r"(?:(?:choose|select|add|order|take|i want|i'll take|go with) )?(?:the )?(?:option )?(first|second|third|last|[123])(?: one| option)?(?: please)?",
        text,
    )
    return ORDINALS[m[1]] if m else None


def describe(d, text):
    qty = d.get("quantity", 1)
    allergens = ", ".join(d["allergens"]) or "none listed"
    name = d["name"]
    if re.search(r"allergen|ingredient|contain|peanut|dairy|gluten|soy|shellfish|tree nut", text):
        return f"{name} lists these allergens: {allergens}. I can’t verify cross-contact."
    if re.search(r"eta\b|how long|fastest|quickest|delivery time", text):
        return f"{name} from {d['restaurant']} should arrive in about {d['eta']} min."
    if re.search(r"spiciest|how spicy|least spicy", text):
        return f"{name} has a spice level of {d['spice_level']}/5."
    if re.search(r"price|cost|how much|cheapest", text):
        return (
            f"{name} costs ₹{d['price'] * qty} for {qty}."
            if qty > 1
            else f"{name} costs ₹{d['price']}."
        )
    return (
        f"{d['name']} from {d['restaurant']} costs ₹{d['price']} each"
        + (f" (₹{qty * d['price']} for {qty})" if qty > 1 else "")
        + f". ETA {d['eta']} min. Rating {d['rating']}/5. Spice {d['spice_level']}/5. "
        + f"{d['veg_type']}{', Jain-friendly' if d['jain_friendly'] else ''}. Allergens: {allergens}."
    )


def answer(text, mem, items):
    options = mem.get("shown", [])
    rows = options or items
    if re.fullmatch(r"(hi|hey|hello|namaste)( genie)?", text):
        if options:
            return "Hi! Would you like to compare these options or see different dishes?"
        if items:
            return f"Hi! You have {items[-1]['name']} in your cart. Would you like to change it?"
        return "Hi! What would you like to eat?"
    if re.match(r"what (?:is (?:the )?mean(?:ing)? (?:of|by)|does .+ mean)", text):
        return "I can help with menu items, prices, allergies and orders. Which food or menu term are you asking about?"
    if not rows:
        return None
    if re.search(
        r"\b(cheapest|fastest|quickest|highest rated|best rated|least spicy|spiciest)\b", text
    ):
        if not text.startswith(("which", "what", "who", "compare", "tell me")):
            return None
        field, sign = ("price", 1)
        if "fastest" in text or "quickest" in text:
            field = "eta"
        if "rated" in text:
            field, sign = "rating", -1
        if "least spicy" in text:
            field = "spice_level"
        if "spiciest" in text:
            field, sign = "spice_level", -1
        i = min(range(len(rows)), key=lambda j: rows[j][field] * sign)
        if options:
            mem["focus"] = i
        return f"{'Option' if options else 'Item'} {i + 1}: " + describe(rows[i], text)
    if not re.search(
        r"\b(price|costs?|how much|eta|how long|delivery time|how spicy|rating|allergens?|ingredients?|contains?|does it have|tell me about|details|which restaurant|is (?:it|that|the|this)|what about (?:the )?(?:first|second|third)|where is it from)\b",
        text,
    ):
        return None
    index = next((v for k, v in ORDINALS.items() if re.search(rf"\b{k}\b", text)), None)
    if index is not None:
        if index >= len(rows):
            return "That number isn’t on the list. Which item do you mean?"
        if options:
            mem["focus"] = index
        rows = [rows[index]]
    elif options and "focus" in mem and re.search(r"\b(it|that|this|its)\b", text):
        rows = [rows[mem["focus"]]]
    elif len(rows) > 1:
        named = [d for d in rows if set(text.split()) & set(d["name"].lower().split())]
        if named:
            rows = named
    result = " ".join(describe(d, text) for d in rows[:3])
    if "ingredient" in text:
        result += " I only have declared allergens, not full ingredients."
    return result


def refine(previous, current):
    filters = previous.copy()
    if "max_spice" in current:
        filters.pop("min_spice", None)
    if "min_spice" in current:
        filters.pop("max_spice", None)
    if "dish_query" in current or "cuisine" in current:
        for key in ("dish_query", "cuisine", "query"):
            filters.pop(key, None)
    if "exclude_allergens" in current:
        current["exclude_allergens"] = sorted(
            set(filters.get("exclude_allergens", []) + current["exclude_allergens"])
        )
    filters.update(current)
    return filters
