"""Answer semantic questions with verified fields from this user's MCP results."""

from .conversation import describe

MEALS = {
    "breakfast": ("idli", "dosa", "upma", "paratha", "vada"),
    "snack": ("chaat", "puri", "dabeli", "vada pav", "roll"),
    "lunch": ("rice", "biryani", "thali", "bowl", "khichdi"),
    "dinner": ("curry", "paneer", "dal", "biryani", "thali"),
}


def explain(plan, memory, cart):
    places = memory.get("places", [])
    rows = places or memory.get("shown") or cart["items"]
    if not rows:
        return "Which dish or restaurant would you like me to look up?"
    indices = list(dict.fromkeys(i - 1 for i in plan.positions))
    if any(i < 0 or i >= len(rows) for i in indices):
        return "Which number on the current list do you mean?"
    attr = plan.attribute
    if attr == "nutrition":
        return "The menus don’t include measured nutrition per serving. Would you like ingredient-based suggestions?"
    if not indices and plan.intent != "compare" and "focus" in memory:
        indices = [memory["focus"]]
    if not indices:
        indices = list(range(len(rows)))
    keys = {"price": "price", "distance": "distance_km", "rating": "rating", "eta": "eta"}
    key = keys.get(attr)
    if key and len(indices) > 1:
        indices.sort(key=lambda i: rows[i][key], reverse=attr == "rating")
        memory["focus"] = indices[0]
        if plan.intent != "compare":
            indices = indices[:1]
    elif len(indices) > 1:
        memory.pop("focus", None)
    if len(indices) == 1:
        memory["focus"] = indices[0]
    lines = []
    if plan.intent == "explain":
        lines.append(
            "I filtered for open restaurants and eligible dishes, then weighed rating, price and delivery time."
            if not places
            else "These places are open and have dishes matching your search and profile."
        )
    if attr == "protein":
        lines.append("Menus don’t report protein grams per serving.")
    if attr == "allergens" and places:
        return "Allergens vary by dish. Which restaurant’s menu should I show?"
    for i in indices[:5]:
        row = rows[i]
        if places:
            info = (
                f"{row['name']} · {row['cuisine']} · ★ {row['rating']} · "
                f"{row['distance_km']} km · hours {row['open_hours']} · "
                f"shown dishes from ₹{row['price']}, fastest ETA {row['eta']} min"
            )
        elif attr == "hours":
            info = f"{row['restaurant']} · hours {row.get('open_hours', 'unavailable')}"
        elif attr == "distance":
            info = f"{row['restaurant']} is {row['distance_km']} km away."
        else:
            info = describe(
                row,
                {
                    "allergens": "allergens",
                    "eta": "eta",
                    "price": "price",
                    "spice": "how spicy",
                }.get(attr, ""),
            )
        lines.append(f"{i + 1}. {info}")
    return "\n".join(lines)
