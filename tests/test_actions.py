"""Real multi-turn chat, MCP, authenticated REST and persistence checks."""

import pytest
from conftest import token
from test_agent import turn


def post(client, h, op, **kwargs):
    return client.post("/api/" + op, headers=h, json=kwargs).raise_for_status().json()


def profile(client, h):
    return client.get("/api/profile", headers=h).raise_for_status().json()


def purchase(client, h, did):
    post(client, h, "add_to_cart", dish_id=did)
    p = post(client, h, "preview_order")
    return post(client, h, "place_order", confirmation_id=p["confirmation_id"])["order"]


def test_new_allergy_immediate_all_surfaces(client):
    h = token(client, registered=True, diet="nonveg", allergens=["soy"])
    rows = post(client, h, "search_restaurants")["restaurants"]
    conflict = next(
        d
        for r in rows
        for d in post(client, h, "get_menu", restaurant_id=r["id"])["dishes"]
        if "peanut" in d["allergens"]
    )
    post(client, h, "add_to_cart", dish_id=conflict["id"])
    post(client, h, "add_to_cart", dish_id="D0001")
    p = post(client, h, "preview_order")
    event, _ = turn(client, h, "I'm allergic to peanuts now")
    sid = event["session"]["id"]
    assert "Removed" in event["reply"] and profile(client, h)["allergens"] == ["soy"]
    assert [d["id"] for d in post(client, h, "view_cart")["items"]] == ["D0001"]
    for r in post(client, h, "search_restaurants")["restaurants"]:
        assert all("peanut" not in d["allergens"] for d in r["dishes"])
    assert all(
        "peanut" not in d["allergens"]
        for d in post(client, h, "get_menu", restaurant_id=conflict["restaurant_id"])["dishes"]
    )
    assert (
        client.post("/api/add_to_cart", headers=h, json={"dish_id": conflict["id"]}).status_code
        == 409
    )
    assert (
        client.post(
            "/api/place_order", headers=h, json={"confirmation_id": p["confirmation_id"]}
        ).status_code
        == 409
    )
    _, calls = turn(client, h, "yes", sid)
    assert "place_order" not in calls
    assert profile(client, h)["allergens"] == ["peanut", "soy"]


def test_superseded_profile_and_unknown_allergy(client):
    h = token(client)
    first, _ = turn(client, h, "Mujhe moongphali se allergy hai")
    assert post(client, h, "view_cart")["pending_allergens"] == ["peanut"]
    second, _ = turn(client, h, "I'm allergic to sesame and milk")
    assert not post(client, h, "search_restaurants")["restaurants"]
    stale, _ = turn(client, h, "yes", first["session"]["id"])
    assert "expired" in stale["reply"]
    turn(client, h, "no", second["session"]["id"])
    assert (
        not profile(client, h)["allergens"] and post(client, h, "search_restaurants")["restaurants"]
    )


def test_address_requires_details(client):
    h = token(client)
    first, _ = turn(client, h, "deliver to my office")
    sid = first["session"]["id"]
    assert "full delivery address" in first["reply"]
    turn(client, h, "32 MG Road, Floor 4", sid)
    assert profile(client, h)["address"] == "City centre"
    _, tools = turn(client, h, "haan", sid)
    assert profile(client, h)["address"] == "32 MG Road, Floor 4" and not tools


def test_usual_differs_from_latest(client):
    h = token(client, registered=True)
    purchase(client, h, "D0001")
    event, _ = turn(client, h, "Get my usual")
    assert "at least two" in event["reply"]
    purchase(client, h, "D0001")
    other = next(
        d["id"]
        for r in post(client, h, "search_restaurants")["restaurants"]
        for d in r["dishes"]
        if d["id"] != "D0001"
    )
    purchase(client, h, other)
    info, tools = turn(client, h, "What is my usual?")
    assert "add_to_cart" not in tools and info["choices"]["items"][0]["id"] == "D0001"
    event, tools = turn(client, h, "Get my usual")
    assert event["preview"]["items"][0]["id"] == "D0001" and "place_order" not in tools


def test_meal_and_rollback(client):
    h = token(client)
    r = client.post(
        "/api/add_to_cart",
        headers=h,
        json={"dish_id": "D0001", "additional": [{"dish_id": "D9999", "quantity": 1}]},
    )
    assert r.status_code == 409 and post(client, h, "view_cart")["items"] == []
    event, tools = turn(client, h, "Full dinner for 3 under ₹800")
    assert "preview" in event, event["reply"]
    assert event["preview"]["total"] < 800 and sorted(
        i["quantity"] for i in event["preview"]["items"]
    ) == [1, 3]
    assert tools.count("add_to_cart") == 1 and "place_order" not in tools


def test_issue_reports_only_real_actions(client):
    h = token(client, registered=True)
    e, _ = turn(client, h, "My order is late")
    assert "couldn’t find" in e["reply"]
    receipt = purchase(client, h, "D0001")
    event, tools = turn(client, h, "wrong item")
    assert event["order"]["order_id"] == receipt["order_id"]
    assert "can’t file a claim" in event["reply"] and "cancel_order" not in tools


def test_favourite_context_and_surprise(client):
    h = token(client)
    e, _ = turn(client, h, "Something warm for a rainy evening")
    sid = e["session"]["id"]
    did = e["choices"]["items"][0]["id"]
    turn(client, h, "Save option 1", sid)
    saved, _ = turn(client, h, "Show favourites")
    assert saved["choices"]["items"][0]["id"] == did
    other, _ = turn(client, token(client), "Show favourites")
    assert "choices" not in other
    turn(client, h, "Remove option 1 from favourites", saved["session"]["id"])
    assert "choices" not in turn(client, h, "Show favourites")[0]
    e, tools = turn(client, h, "Order anything under ₹300")
    assert e["preview"]["total"] < 300 and "place_order" not in tools


def test_group_invite_revocation_and_privacy(client):
    h = token(client, registered=True)
    friend = token(client, allergens=["dairy"])
    event, _ = turn(client, h, "Let my friends add items")
    code = event["group_invite"]["code"]
    menu = post(client, friend, "group/menu", code=code)
    assert all("dairy" not in d["allergens"] and "distance_km" not in d for d in menu["items"])
    post(client, h, "add_to_cart", dish_id="D0001")
    approval = post(client, h, "preview_order")
    result = post(client, friend, "group/add", code=code, dish_id=menu["items"][0]["id"])
    assert list(result) == ["added"]
    assert not post(client, friend, "view_cart")["items"]
    assert post(client, h, "view_cart")["total"] > 343
    assert (
        client.post(
            "/api/place_order", headers=h, json={"confirmation_id": approval["confirmation_id"]}
        ).status_code
        == 409
    )
    turn(client, h, "stop sharing")
    assert client.post("/api/group/menu", headers=friend, json={"code": code}).status_code == 409


@pytest.mark.parametrize(
    "message",
    ["Calories in this?", "Which has more protein?", "Kitna protein hai?", "low carb nutrition"],
)
def test_no_nutrition_guesses(client, message):
    e, tools = turn(client, token(client), message)
    assert "don’t know" in e["reply"] and not tools and "choices" not in e


def test_mixed_allergy_search_and_review(client):
    h = token(client)
    e, _ = turn(client, h, "Show me lunch, I have an allergy to peanuts and milk")
    assert "review allergies" in e["reply"]
    assert post(client, h, "view_cart")["pending_allergens"] == ["dairy", "peanut"]
    assert client.put("/api/profile", headers=h, json=profile(client, h)).status_code == 409
    review, _ = turn(client, h, "review allergies")
    turn(client, h, "confirm", review["session"]["id"])
    assert profile(client, h)["allergens"] == ["dairy", "peanut"]


def test_negated_action(client):
    h = token(client)
    for text in ["Don't order anything", "Do not share my cart", "Don't get my usual"]:
        event, calls = turn(client, h, text)
        assert "group_invite" not in event and "add_to_cart" not in calls


def test_provider_cooldown_explains_skipped_attempts():
    import asyncio

    import httpx
    from openai import RateLimitError

    from app.pacing import QueueTimeout, XKiroSchedule

    schedule = XKiroSchedule()
    calls = []

    async def exhausted():
        calls.append(1)
        res = httpx.Response(
            429,
            headers={"Retry-After": "3600"},
            request=httpx.Request("POST", "https://example.invalid"),
        )
        raise RateLimitError("limit", response=res, body=None)

    async def run():
        with pytest.raises(RateLimitError):
            await schedule.complete(exhausted, lambda *_: None)
        for _ in range(16):
            with pytest.raises(QueueTimeout):
                await schedule.complete(exhausted, lambda *_: None)

    asyncio.run(run())
    assert len(calls) == 1
