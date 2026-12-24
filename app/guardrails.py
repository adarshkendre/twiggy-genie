import math
import re

from .schemas import CENTERS, Limits, Meal

# V1 has one reviewed sentence template. Never copy arbitrary vendor text
# into tool results, even if it does not contain known injection keywords.
PUBLIC_DESCRIPTIONS = {
    (city, cuisine): f"{cuisine} favourites in {city}, cooked fresh."
    for city in CENTERS
    for cuisine in (
        "Biryani",
        "Chinese",
        "Desserts",
        "Healthy",
        "North Indian",
        "Seafood",
        "South Indian",
        "Street Food",
    )
}


def public_description(restaurant):
    approved = PUBLIC_DESCRIPTIONS.get((restaurant.city, restaurant.cuisine))
    if approved and (restaurant.raw_description or "").startswith(approved):
        return approved
    return None


class Refused(ValueError):
    pass


def require(valid, message):
    if not valid:
        raise Refused(message)


ALIASES = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongphali": "peanut",
    "milk": "dairy",
    "lactose": "dairy",
    "soya": "soy",
    "soy_sauce": "soy",
    "soya_sauce": "soy",
    "eggs": "egg",
    "tree_nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "wheat": "gluten",
    "shrimp": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "crab": "shellfish",
}


def normalize(names):
    result = set()
    for a in names:
        key = re.sub(r"[ -]+", "_", a.strip().lower())
        if key in ("nut", "nuts"):
            result.update(["tree_nut", "peanut"])
        else:
            result.add(ALIASES.get(key, key))
    return result


TRACKED_ALLERGENS = {"dairy", "egg", "peanut", "tree_nut", "gluten", "soy", "shellfish"}


def allowed(d, p, limits):
    if d.allergens is None or set(d.allergens) & {"unknown", "uncertain"}:
        return False
    for diet in [p.diet, limits.diet]:
        if diet == "jain" and not d.jain_friendly:
            return False
        if diet in ("veg", "jain") and d.veg_type != "veg":
            return False
        if diet == "eggetarian" and d.veg_type == "nonveg":
            return False
    prohibited = normalize(p.allergens + limits.exclude_allergens)
    # Only v1's seven labels have a defined absence signal.
    if prohibited - TRACKED_ALLERGENS:
        return False
    return not prohibited.intersection(normalize(d.allergens))


def combine(existing, new):
    old = Limits.model_validate(existing)
    diets = [d for d in ["jain", "veg", "eggetarian", "nonveg"] if d in (old.diet, new.diet)]
    budgets = [v for v in [old.max_total, new.max_total] if v is not None]
    return Limits(
        diet=diets[0] if diets else None,
        exclude_allergens=sorted(normalize(old.exclude_allergens + new.exclude_allergens)),
        max_total=min(budgets, default=None),
    )


def quote(r, d, p):
    lat, lng = CENTERS[p.city] if p.lat is None else (p.lat, p.lng)
    a, b, c, e = map(math.radians, (lat, lng, r.lat, r.lng))
    km = 12742 * math.asin(
        math.sqrt(
            min(
                1,
                math.sin((a - c) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((b - e) / 2) ** 2,
            )
        )
    )
    return Meal(
        **{col.name: getattr(d, col.name) for col in d.__table__.columns},
        restaurant=r.name,
        cuisine=r.cuisine,
        distance_km=round(km, 2),
        eta=d.prep_minutes + math.ceil(km * 3),
    )
