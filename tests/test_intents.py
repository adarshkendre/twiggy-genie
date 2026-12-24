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
    h = token(client)
    data, _ = turn(client, h, "order dosa")
    placed, _ = turn(client, h, "yes", data["session"]["id"])
    decisions(monkeypatch, {"intent": "history"})
    history, tools = turn(client, h, "Remind me what I bought last time")
    assert placed["order"]["items"][0]["name"] in history["reply"]
    assert tools == ["view_cart", "track_order"]
