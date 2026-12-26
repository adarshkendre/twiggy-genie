"""Exercise semantic routing over real MCP, with deterministic intent proposals."""

from conftest import token
from test_agent import turn

from app.planner import Intent, context, parse


def decisions(monkeypatch, *planned):
    queue = iter(planned)

    async def interpret(text, tool, emit, memory, items):
        assert tool.name == "search_restaurants"
        state = context(memory, items)
        assert all(
            isinstance(state[k], int) for k in ("choices", "restaurants", "cart_items", "focus")
        )
        if state["focus"]:
            assert str(state["focus"]) in state["active_reference"]
        return Intent(**next(queue)), *parse(text)

    monkeypatch.setattr("app.agent.interpret", interpret)


def test_nearby_dish_discovery(client, monkeypatch):
    async def unavailable(text, tool, emit, memory, items):
        emit("fallback", {"message": "Invalid response"})
        return None, *parse(text)

    monkeypatch.setattr("app.agent.interpret", unavailable)
    h = token(client, allergens=["peanut"], budget=350)
    for query in ("best food near me", "show nearby dishes", "recommend good meals around me"):
        event, calls = turn(client, h, query)
        assert "fallback" not in event and calls == ["view_cart", "search_restaurants"]
        items = event["choices"]["items"]
        assert len(items) == 3 and "distance" in event["reply"]
        assert all(
            d["price"] <= 350 and d["veg_type"] == "veg" and "peanut" not in d["allergens"]
            for d in items
        )
    more, _ = turn(client, h, "more", event["session"]["id"])
    assert "distance" in more["reply"]
    filtered, calls = turn(client, h, "best dosa near me under ₹350")
    assert "fallback" in filtered and "add_to_cart" not in calls
    assert all(
        "dosa" in d["name"].lower() and d["price"] < 350 for d in filtered["choices"]["items"]
    )


def test_small_talk_and_unrelated_topics(client):
    h = token(client)
    for text, expected in [
        ("thank", "You’re welcome"),
        ("🙏", "You’re welcome"),
        ("THANK YOU SO MUCH! 🙏", "You’re welcome"),
        ("shukriya", "You’re welcome"),
        ("good morning", "Hi!"),
        ("what can you do?", "I can find"),
        ("goodbye", "Goodbye"),
        ("okay", "Got it"),
        ("Who won the cricket match?", "Sorry"),
        ("track my package", "Sorry"),
    ]:
        reply, tools = turn(client, h, text)
        assert reply["reply"].startswith(expected)
        assert not set(tools) - {"view_cart"}
        assert "choices" not in reply and "preview" not in reply
    vague, _ = turn(client, h, "something nice")
    assert vague["reply"].count("?") == 1


def test_conversation_during_unavailable_model(client, monkeypatch):
    async def fallback(text, tool, emit, memory, items):
        emit("fallback", {"message": "Model unavailable"})
        return None, *parse(text)

    monkeypatch.setattr("app.agent.interpret", fallback)
    h = token(client)
    result, tools = turn(client, h, "Thanks, suggest a dosa under ₹350")
    assert result["choices"] and "add_to_cart" not in tools
    sid = result["session"]["id"]
    for text in ["Write a poem about dosa", "What is the weather?", "Track my flight"]:
        data, tools = turn(client, h, text, sid)
        assert "fallback" in data and data["reply"].startswith("Sorry")
        assert data["keep_choices"] and tools == ["view_cart"]
    data, tools = turn(client, h, "thank", sid)
    assert "fallback" not in data and data["reply"].startswith("You’re welcome")
    assert tools == ["view_cart"]


def test_politeness_preserves_choices_and_focus(client, monkeypatch):
    decisions(
        monkeypatch,
        {"intent": "recommend"},
        {"intent": "compare", "attribute": "price"},
        {"intent": "thanks"},
        {"intent": "out_of_scope"},
        {"intent": "details", "attribute": "eta"},
    )
    h = token(client)
    data, _ = turn(client, h, "Thanks, show me dosa under 350")
    sid = data["session"]["id"]
    chosen = min(data["choices"]["items"], key=lambda item: item["price"])
    turn(client, h, "Which is the cheapest?", sid)
    for msg, expected in [
        ("That was incredibly helpful", "You’re welcome"),
        ("Write a poem about dosa", "Sorry"),
        ("thank", "You’re welcome"),
    ]:
        data, tools = turn(client, h, msg, sid)
        assert data["keep_choices"] and data["reply"].startswith(expected)
        assert not set(tools) - {"view_cart"}
    info, _ = turn(client, h, "When would that arrive?", sid)
    assert chosen["name"] in info["reply"] and str(chosen["eta"]) + " min" in info["reply"]


def test_social_turn_never_confirms_or_changes_order(client):
    h = token(client)
    data, _ = turn(client, h, "order dosa")
    sid = data["session"]["id"]
    before = client.post("/api/view_cart", headers=h, json={}).json()
    for msg in (
        "thank",
        "yes",
        "delete my browser history",
        "delete first file",
        "remove dosa recipe",
        "track my flight",
        "no thanks",
    ):
        _, tools = turn(client, h, msg, sid)
        assert not set(tools) - {"view_cart"}
    assert client.post("/api/view_cart", headers=h, json={}).json() == before
    assert client.get("/api/orders", headers=h).json() == []


def test_semantic_places(client, monkeypatch):
    decisions(
        monkeypatch,
        {"intent": "restaurants"},
        {"intent": "compare", "positions": [1, 2]},
        {"intent": "details", "positions": [2], "attribute": "hours"},
        {"intent": "menu"},
    )
    h = token(client)
    data, _ = turn(client, h, "Where could I eat around here?")
    sid = data["session"]["id"]
    names = [line.split(". ", 1)[1].split(" · ")[0] for line in data["reply"].splitlines()[1:3]]
    comparison, _ = turn(client, h, "Put the leading pair side by side", sid)
    assert all(name in comparison["reply"] for name in names)
    hours, _ = turn(client, h, "When does number two shut?", sid)
    assert names[1] in hours["reply"] and "hours" in hours["reply"]
    menu, tools = turn(client, h, "What could I eat there?", sid)
    assert "add_to_cart" not in tools
    assert all(d["restaurant"] == names[1] for d in menu["choices"]["items"])


def test_semantic_group_and_followups(client, monkeypatch):
    decisions(
        monkeypatch,
        {"intent": "recommend", "portions": 4, "meal": "breakfast"},
        {"intent": "refine"},
        {"intent": "compare", "attribute": "price"},
        {"intent": "explain"},
        {"intent": "details", "attribute": "eta"},
    )
    h = token(client, allergens=["peanut"])
    data, _ = turn(client, h, "Feed four people within 1000")
    sid = data["session"]["id"]
    data, _ = turn(client, h, "Can we keep that under 800?", sid)
    assert data["choices"]["quantity"] == 4
    rows = data["choices"]["items"]
    assert all(d["price"] * 4 < 800 and "peanut" not in d["allergens"] for d in rows)
    first = min(rows, key=lambda d: d["price"])
    for question in ["Which is easier on my wallet?", "Why that pick?", "When would it get here?"]:
        info, tools = turn(client, h, question, sid)
        assert first["name"] in info["reply"] and "add_to_cart" not in tools
    preview, _ = turn(client, h, "add that one", sid)
    assert preview["preview"]["items"][0]["id"] == first["id"]
    assert not client.get("/api/orders", headers=h).json()


def test_history_does_not_reorder(client, monkeypatch):
    h = token(client, registered=True)
    data, _ = turn(client, h, "order dosa")
    placed, _ = turn(client, h, "yes", data["session"]["id"])
    decisions(monkeypatch, {"intent": "history"})
    history, tools = turn(client, h, "Remind me what I bought last time")
    assert placed["order"]["items"][0]["name"] in history["reply"]
    assert tools == ["view_cart", "track_order"]
