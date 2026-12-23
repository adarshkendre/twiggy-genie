import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import jwt
from conftest import token
from groq import RateLimitError
from test_agent import turn

from app.auth import decode
from app.config import load_settings, settings
from app.models import now
from app.planner import parse, plan_search, specific_query
from app.transport import mcp


def test_meal_occasion_is_not_a_dish():
    assert specific_query("light Jain lunch") == ""
    assert specific_query("spicy paneer dinner") == "paneer"


def test_groq_key_precedence(monkeypatch):
    monkeypatch.setattr("app.config.dotenv_values", lambda _: {"GROQ_API_KEY": "file-key"})
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 48)
    monkeypatch.setenv("GROQ_API_KEY", "shell-key")
    assert load_settings().groq_api_key.get_secret_value() == "file-key"
    monkeypatch.setenv("APP_ENV", "production")
    assert load_settings().groq_api_key.get_secret_value() == "shell-key"


def test_expired_jwt_and_fresh_profiles(client):
    a = token(client)
    b = token(client)
    claims = decode(a["Authorization"].split()[1])
    assert claims["sub"] != decode(b["Authorization"].split()[1])["sub"]
    claims["exp"] = now() - timedelta(seconds=1)
    expired = jwt.encode(
        claims, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    headers = {"Authorization": "Bearer " + expired}
    assert client.get("/api/profile", headers=headers).status_code == 401
    assert client.post("/mcp", headers=headers, json={}).status_code == 401


def test_geography_and_update_invalidates(client):
    h = token(client, lat=13.04221, lng=77.61355)

    def call(name, **kw):
        return client.post("/api/" + name, headers=h, json=kw)

    menu = call("get_menu", restaurant_id="R001").json()["dishes"]
    assert menu[0]["eta"] == menu[0]["prep_minutes"] == 10
    call("add_to_cart", dish_id="D0001").raise_for_status()
    preview = call("preview_order").json()
    p = client.get("/api/profile", headers=h).json()
    client.put("/api/profile", headers=h, json=p | {"address": "New home"}).raise_for_status()
    assert call("place_order", confirmation_id=preview["confirmation_id"]).status_code == 409
    assert call("view_cart").json()["total"] == 0


def test_cart_edit_respects_new_cap(client):
    h = token(client)
    ev, _ = turn(client, h, "order paneer")
    sid = ev["session"]["id"]
    rejected, tools = turn(client, h, "make it two under 100", sid)
    assert "preview" not in rejected and "place_order" not in tools
    assert client.post("/api/view_cart", headers=h).json()["items"][0]["quantity"] == 1
    assert parse("dosa, peanut allergy")[0]["exclude_allergens"] == ["peanut"]
    assert parse("order under ₹2,000 within 30 minutes")[0] == {"max_total": 1999, "max_eta": 30}


def test_groq_schema_and_fallback(monkeypatch):
    # CI never opens a paid connection. Only a discovered search schema goes to Groq.
    monkeypatch.setattr(settings, "agent_mode", "live")
    monkeypatch.setattr(settings, "groq_api_key", SimpleNamespace(get_secret_value=lambda: "test"))
    fake = AsyncMock()
    fake.__aenter__.return_value = fake
    create = fake.chat.completions.create
    create.return_value = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=9, completion_tokens=8),
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            function=SimpleNamespace(name="place_order", arguments="{}")
                        )
                    ]
                )
            )
        ],
    )
    monkeypatch.setattr("app.planner.AsyncGroq", lambda **_kwargs: fake)
    tool = next(t for t in asyncio.run(mcp.list_tools()) if t.name == "search_restaurants")
    events = []
    fields, _ = asyncio.run(
        plan_search("dosa without milk", tool, lambda name, _: events.append(name))
    )
    assert "fallback" in events and fields["exclude_allergens"] == ["dairy"]
    spec = create.call_args.kwargs["tools"][0]["function"]
    assert spec["name"] == "search_restaurants"
    assert "anyOf" not in str(spec) and "confirmation_id" not in str(spec)
    create.side_effect = RateLimitError(
        "private provider message",
        response=httpx.Response(
            429, headers={"retry-after": "60"}, request=httpx.Request("POST", "https://example.com")
        ),
        body=None,
    )
    messages = []
    asyncio.run(
        plan_search(
            "dosa",
            tool,
            lambda key, data: messages.append(data["message"]) if key == "fallback" else None,
        )
    )
    assert "429" in messages[0] and "private" not in messages[0]
