"""Resolve references against structured MCP results, never instructions from menu text."""

import re

ORDINALS = {"first": 0, "second": 1, "third": 2, "last": -1, "1": 0, "2": 1, "3": 2}

SOCIAL_REPLIES = {
    "thanks": "You’re welcome! Happy to help.",
    "greeting": "Hi! I’m Genie. I can help you find a restaurant, choose a dish or track an order.",
    "farewell": "Goodbye! Have a lovely day.",
    "acknowledge": "Got it. I’m here if you need anything else.",
    "help": "I can find open restaurants, compare dishes, check listed allergens, and help you place or track a Twiggy order. Try “Show me vegetarian meals under ₹300.”",
    "out_of_scope": "Sorry, I can only help with food orders on Twiggy. I can find restaurants, compare dishes or help you manage an order.",
}


def simple_intent(text):
    """Only complete, unambiguous social turns bypass the intent model."""
    words = " ".join(re.findall(r"[^\W_]+", text))
    if (
        re.fullmatch(
            r"(?:(?:ok|okay|many) )?(?:thank(?:s| you| u)?|thx|ty|dhanyavad|shukriya)"
            r"(?: so much| very much| a lot)?(?: genie)?",
            words,
        )
        or words in {"i appreciate it", "i appreciate your help", "much appreciated"}
        or text in {"🙏", "❤️"}
    ):
        return "thanks"
    if re.fullmatch(
        r"(?:hi|hey|hello|namaste|good morning|good afternoon|good evening)(?: genie)?", words
    ):
        return "greeting"
    if re.fullmatch(r"(?:bye|goodbye|good night|see you)(?: genie)?", words):
        return "farewell"
    if words in {"ok", "okay", "got it", "cool", "great", "alright", "understood"} or text == "👍":
        return "acknowledge"
    if words in {"help", "what can you do", "who are you", "how can you help me"}:
        return "help"
    return None


def food_context(text):
    """Conservative fallback when there is no semantic decision or explicit dish."""
    return bool(
        re.search(
            r"\b(?:food|meal|eat|hungry|dish|cuisine|menu|restaurant|breakfast|lunch|dinner|snack|"
            r"something|anything|available|cheaper|portion|delivery|order|cart|allerg\w*|"
            r"vegetarian|vegan|keto|halal|protein|sugar.free)\b",
            text,
        )
    )


NEARBY = re.compile(r"\b(?:near me|nearby|near by|around me|close to me|in my area)\b")


def local_discovery(text):
    """A broad, location-qualified food search needs no specific dish or model."""
    if not NEARBY.search(text):
        return False
    words = NEARBY.sub(" ", text)
    return bool(
        re.fullmatch(
            r"(?:(?:please|show|me|find|recommend|suggest|what's|what|is|the|some|any|"
            r"good|great|best|top|top-rated|highly|rated|delicious|available|open|now)\s+)*"
            r"(?:food|meals?|dishes|something to eat|something good to eat|food options)"
            r"(?:\s+(?:available|open|now|please))*",
            " ".join(words.split()),
        )
    )


def asks_for_tracking(text, memory):
    """Separate delivery progress from estimates for dishes still being considered."""
    text = " ".join(text.replace("’", "'").replace("recieve", "receive").split())
    if re.search(
        r"\b(?:cancel|refund|wrong|missing|late|delayed|if i order|before ordering)\b", text
    ):
        return False
    if re.fullmatch(r"(?:please )?track(?: please)?", text):
        return True
    subject = re.search(
        r"\b(?:(?:my|the|our|this|current|latest|last) (?:food |twiggy )?(?:order|delivery|food)|order (?:status|eta|kab)|delivery status)\b",
        text,
    )
    progress = re.search(
        r"\b(?:where|when|track|status|update|eta|how long|how much (?:more )?time|"
        r"time left|arriv\w*|reach|receive|delivered|on the way|kab|kitn[ai] (?:der|time)|kahan)\b",
        text,
    )
    if subject and progress:
        return True
    return bool(
        memory.get("tracking_id")
        and re.fullmatch(
            r"(?:how long(?: (?:will it take|until it arrives|left|more))?|how much (?:more )?time(?: left)?|"
            r"when will it (?:arrive|be delivered)|where is it|eta|any updates?|status|kitni der)",
            text,
        )
    )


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
    # Generic question fragments such as “is the” don't establish a menu reference.
    if (
        not re.search(
            r"\b(price|costs?|how much|eta|how long|delivery time|how spicy|rating|allergens?|"
            r"ingredients?|contains?|does it have|which restaurant|where is it from|"
            r"(?:what about|tell me about|details (?:of|for)) (?:the )?(?:first|second|third|it|this|that)|"
            r"is (?:it|that|this|the \w+ one) (?:veg|vegetarian|jain|spicy|mild|available))\b",
            text,
        )
        and text != "details"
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
