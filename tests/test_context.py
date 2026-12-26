import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from conftest import token
from openai import RateLimitError
from test_agent import turn

from app.config import settings
from app.pacing import XKiroSchedule, retry_delay


def test_restaurant_list_and_selection(client):
    h = token(client, diet="nonveg", city="Pune", allergens=["soya sauce"])
    rows = client.post("/api/search_restaurants", headers=h, json={}).json()["restaurants"]
    data, tools = turn(client, h, "list of restaurent which is opened in my city")
    assert tools == ["view_cart", "search_restaurants"]
    assert "Pune" in data["reply"] and "Which dish" not in data["reply"]
    assert all(f"\n{i}. {r['name']} ·" in data["reply"] for i, r in enumerate(rows, 1))
    assert "choices" not in data and "preview" not in data
    sid = data["session"]["id"]
    bad, _ = turn(client, h, "99", sid)
    assert "Please pick" in bad["reply"]
    dishes, tools = turn(client, h, "show me the second restaurant's menu", sid)
    assert "add_to_cart" not in tools
    assert {d["restaurant_id"] for d in dishes["choices"]["items"]} == {rows[1]["id"]}
    assert not client.post("/api/view_cart", headers=h, json={}).json()["items"]


def test_restaurant_questions(client):
    from app.conversation import asks_for_restaurants

    for question in (
        "what's open now",
        "restaurants near me",
        "list open resturants",
        "show nearby restaurants",
        "which restaurants are open in my city",
    ):
        assert asks_for_restaurants(question)
    for text in ("which restaurant is it from", "order dosa from the restaurant", "show me dosa"):
        assert not asks_for_restaurants(text)
    h = token(client)
    data, _ = turn(client, h, "show me dosa")
    sid = data["session"]["id"]
    data, _ = turn(client, h, "list open South Indian restaurants", sid)
    assert "South Indian" in data["reply"] and "Chinese" not in data["reply"]
    data, tools = turn(client, h, "1", sid)
    assert "add_to_cart" not in tools and "choices" in data
    data, tools = turn(client, h, "list open restaurants in Pune", sid)
    assert "delivery city" in data["reply"] and "add_to_cart" not in tools


def test_rate_limit_retry_and_pacing(monkeypatch):
    clock = [500.0]
    waits = []

    async def advance(seconds):
        clock[0] += seconds
        waits.append(seconds)

    monkeypatch.setattr("app.pacing.time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr("app.pacing.asyncio", SimpleNamespace(sleep=advance))
    monkeypatch.setattr(settings, "xkiro_min_interval_seconds", 8)
    scheduler = XKiroSchedule()
    limit = RateLimitError(
        "limit",
        response=httpx.Response(
            429, headers={"retry-after": "10"}, request=httpx.Request("POST", "https://example.com")
        ),
        body=None,
    )
    create = AsyncMock(side_effect=[limit, "ok", "next"])
    events = []

    async def run():
        def emit(name, value):
            events.append(name)

        assert await scheduler.complete(create, emit) == "ok"
        assert await scheduler.complete(create, emit) == "next"

    asyncio.run(run())
    assert waits == [10.25, 8]
    assert events.count("rate_limit") == 1
    assert create.await_count == 3
    assert retry_delay({}, 1) == 4


def test_options_survive_questions(client):
    h = token(client)
    first, _ = turn(client, h, "show me dosa under 350 without peanuts")
    sid = first["session"]["id"]
    options = first["choices"]["items"]
    assert len(options) == 3
    second = options[1]
    for message in [
        "hi",
        "how much is the second one?",
        "which is cheapest?",
        "does the second one contain peanuts?",
    ]:
        data, tools = turn(client, h, message, sid)
        assert tools == ["view_cart"]
        if "how much" in message:
            assert second["name"] in data["reply"] and str(second["price"]) in data["reply"]
        if "peanuts" in message:
            assert second["name"] in data["reply"] and "allergens" in data["reply"]
        if "cheapest" in message:
            assert str(min(d["price"] for d in options)) in data["reply"]
    chosen, _ = turn(client, h, "the second one", sid)
    assert chosen["preview"]["items"][0]["id"] == second["id"]
    data, tools = turn(client, h, "how long will it take?", sid)
    assert str(second["eta"]) + " min" in data["reply"]
    assert "place_order" not in turn(client, h, "yes", sid)[1]


def test_follow_up_filters_and_more(client):
    h = token(client)
    first, _ = turn(client, h, "show me dosa without peanuts")
    sid = first["session"]["id"]
    cheaper, tools = turn(client, h, "under 300", sid)
    assert "add_to_cart" not in tools
    dishes = cheaper["choices"]["items"]
    assert all(
        "dosa" in d["name"].lower() and d["price"] < 300 and "peanut" not in d["allergens"]
        for d in dishes
    )
    more, _ = turn(client, h, "show more", sid)
    assert not {d["id"] for d in dishes}.intersection(
        d["id"] for d in more.get("choices", {}).get("items", [])
    )


def test_available_and_unlisted_dish(client):
    h = token(client)
    initial, _ = turn(client, h, "hi")
    sid = initial["session"]["id"]
    assert "Hi!" in initial["reply"]
    data, tools = turn(client, h, "whats currently available?", sid)
    assert data["choices"]["items"] and "add_to_cart" not in tools
    data, tools = turn(client, h, "do you have poha?", sid)
    assert "poha" in data["reply"].lower()
    assert "add_to_cart" not in tools


def test_focused_option_and_quantity(client):
    h = token(client, budget=1000)
    initial, _ = turn(client, h, "show me dosa")
    sid = initial["session"]["id"]
    least = min(initial["choices"]["items"], key=lambda d: d["price"])
    turn(client, h, "which is cheapest?", sid)
    info, tools = turn(client, h, "how long will it take?", sid)
    assert least["name"] in info["reply"] and "add_to_cart" not in tools
    chosen, _ = turn(client, h, "add that one", sid)
    assert chosen["preview"]["items"][0]["id"] == least["id"]
    h = token(client, budget=1000)
    question, _ = turn(client, h, "make it two")
    result, _ = turn(client, h, "dosa", question["session"]["id"])
    assert result["preview"]["items"][0]["quantity"] == 2
