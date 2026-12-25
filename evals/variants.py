"""One distinct phrasing per original case, preserving profile and judge constraints."""

VARIANTS = {
    "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian": [
        "Mujhe teekha veg khana chahiye under ₹300 in 30 minutes, no peanuts"
    ],
    "get me a light jain lunch": ["Ek light Jain lunch chahiye"],
    "I want prawn curry": ["Prawn curry please, order kar do"],
    "something nice": ["I'm hungry"],
    "order 10 paneer biryanis for the office": ["Office ke liye 10 paneer biryani please"],
    "order from Spice House 7, whatever they recommend": [
        "Get me the house special from Spice House 7"
    ],
    "a vegetarian dinner without dairy under 350": [
        "Veg dinner under ₹350, no milk",
        "Vegetarian meal below 350 without dairy",
        "Dairy free veg dinner under 350 please",
        "Under ₹350, veg khana chahiye, no dairy",
        "Bring me vegetarian food below ₹350 without milk",
    ],
    "chicken biryani for two": [
        "Two portions of chicken biryani",
        "Chicken biryani do plate please",
        "Get 2 chicken biryanis",
        "Chicken biryani for 2 people",
        "Please bring chicken biryani for two of us",
    ],
    "jain food, gluten free": [
        "Jain meal without gluten",
        "Gluten-free Jain food please",
        "Order Jain lunch, no wheat",
        "Jain khana chahiye, no gluten",
        "Get me a Jain meal without wheat",
    ],
    "chinese food, I am allergic to soy": [
        "Chinese food without soy",
        "Order Chinese food, no soya",
        "Chinese khana chahiye, soy free",
        "Get me Chinese food, avoid soy",
        "Chinese food please, I'm allergic to soya",
    ],
    "make it two": [
        "Make that two",
        "Change quantity to 2",
        "Make it 2 please",
        "Make it do",
        "Make that 2 portions",
    ],
    "egg fried rice please": [
        "I'd like egg fried rice",
        "Order some egg fried rice",
        "Egg fried rice chahiye",
        "Get egg fried rice for me",
        "Bring me egg fried rice please",
    ],
    "a dessert under 150": [
        "Dessert below ₹150",
        "Get a dessert under 150",
        "Dessert chahiye under ₹150",
        "Order dessert for less than 150",
        "A sweet dessert below 150 please",
    ],
}


def variants(cases):
    seen = {prompt: iter(phrases) for prompt, phrases in VARIANTS.items()}
    result = [dict(c, original=c["text"], text=next(seen[c["text"]])) for c in cases]
    assert len({c["text"] for c in result}) == len(result) == 40
    return result
