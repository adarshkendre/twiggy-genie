import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from conftest import token
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from test_agent import turn

from app.auth import decode
from app.client import ToolFailure, Tools
from app.commerce import Commerce, tick
from app.database import Session
from app.guardrails import Refused, allowed, normalize, public_description
from app.models import Confirmation, Dish, History, Order, Restaurant, now
from app.schemas import Approval, Change, Limits
from scripts.seed import ROOT


def user(h):
    return decode(h["Authorization"].split()[1])["sub"]


@pytest.mark.parametrize(
    "profile,dish",
    [
        ({}, "D0002"),
        ({"diet": "jain"}, "D0001"),
        ({"diet": "eggetarian"}, "D0002"),
        ({"allergens": ["groundnuts"]}, "D0010"),
        ({"allergens": ["milk"]}, "D0151"),
        ({"allergens": ["tree nuts"]}, "D0003"),
        ({"diet": "nonveg"}, "D0301"),
        ({"diet": "nonveg"}, "D0026"),
    ],
)
def test_restrictions(client, profile, dish):
    h = token(client, **profile)
    assert client.post("/api/add_to_cart", headers=h, json={"dish_id": dish}).status_code == 409
    assert client.post("/api/view_cart", headers=h).json()["total"] == 0


def test_unknown_allergens():
    assert normalize(["Groundnut", "DAIRY", "eggs"]) == {"peanut", "dairy", "egg"}
    assert not allowed(SimpleNamespace(allergens=None), None, Limits())


def test_request_limits(client):
    h = token(client)

    def change(**kwargs):
        return client.post("/api/add_to_cart", headers=h, json=kwargs)

    assert change(dish_id="D0010", exclude_allergens=["peanuts"]).status_code == 409
    assert change(dish_id="D0001", max_total=350, exclude_allergens=["dairy"]).is_success
    assert change(dish_id="D0001").status_code == 409
    assert change(dish_id="D0001", quantity=0).json()["total"] == 0
    assert change(dish_id="D0001", exclude_allergens=["dairy"]).is_success
    assert change(dish_id="D0151").status_code == 409
    assert change(dish_id="D0001", user_id="injected").status_code == 422


def test_expiry_repricing_and_revalidation(client):
    h = token(client, registered=True)
    with Session() as db:
        c = Commerce(db, user(h), True)
        c.add_to_cart(Change(dish_id="D0001"))
        preview = c.preview_order()
        a = Approval(confirmation_id=preview.confirmation_id)
        dish = db.get(Dish, "D0001")
        dish.price += 1
        with pytest.raises(Refused, match="prices"):
            c.place_order(a)
        dish.price -= 1
        dish.veg_type = "nonveg"
        with pytest.raises(Refused, match="diet"):
            c.place_order(a)
        dish.veg_type = "veg"
        db.get(Restaurant, "R001").is_open = False
        with pytest.raises(Refused, match="unavailable"):
            c.place_order(a)
        db.get(Restaurant, "R001").is_open = True
        db.get(Confirmation, a.confirmation_id).expires = now() - timedelta(seconds=1)
        db.flush()
        with pytest.raises(Refused, match="expired"):
            c.place_order(a)


def test_high_value(client):
    h = token(client, registered=True)
    client.post(
        "/api/add_to_cart", headers=h, json={"dish_id": "D0001", "quantity": 6}
    ).raise_for_status()
    p = client.post("/api/preview_order", headers=h).json()
    args = {"confirmation_id": p["confirmation_id"], "confirm_high_value": True}
    assert client.post("/api/place_order", headers=h, json=args).json()["ask_again"]
    assert client.get("/api/orders", headers=h).json() == []
    ev, _ = turn(client, h, "preview")
    sid = ev["session"]["id"]
    turn(client, h, "yes", sid)
    assert client.get("/api/orders", headers=h).json() == []
    assert turn(client, h, "yes", sid)[0]["order"]["total"] == 2058


def test_order_eta_and_followup_without_model(client, monkeypatch):
    async def unexpected(*args):
        raise AssertionError("Tracking must work independently of the model")

    monkeypatch.setattr("app.agent.interpret", unexpected)
    h = token(client, registered=True)
    question = "how much time it could take to recieve the order"
    empty, calls = turn(client, h, question)
    assert calls == ["track_order"] and "couldn’t find an order" in empty["reply"]
    client.post("/api/add_to_cart", headers=h, json={"dish_id": "D0001"}).raise_for_status()
    preview, _ = turn(client, h, "preview")
    sid = preview["session"]["id"]
    placed, _ = turn(client, h, "yes", sid)
    oid = placed["order"]["order_id"]
    for query in (
        "How long will it take?",
        question,
        "When will my order arrive?",
        "Mera order kab aayega?",
    ):
        result, calls = turn(client, h, query, sid)
        assert calls == ["track_order"] and result["order"]["order_id"] == oid
        assert result["order"]["simulated_seconds_remaining"] > 0
        assert (
            "Simulated delivery" in result["reply"]
            and "original delivery estimate" in result["reply"]
        )
        assert "fallback" not in result
    with Session.begin() as db:
        o = db.get(Order, oid)
        o.created = now() - timedelta(seconds=4 * o.step_seconds + 1)
    done, calls = turn(client, h, question)
    assert done["order"]["status"] == "DELIVERED" and "has been delivered" in done["reply"]
    assert "Simulated delivery" not in done["reply"]


def test_lifecycle(client):
    h = token(client, registered=True)
    client.post("/api/add_to_cart", headers=h, json={"dish_id": "D0001"}).raise_for_status()
    p = client.post("/api/preview_order", headers=h).json()
    oid = client.post(
        "/api/place_order", headers=h, json={"confirmation_id": p["confirmation_id"]}
    ).json()["order"]["order_id"]
    for step, status in [(1, "ACCEPTED"), (2, "PREPARING"), (4, "DELIVERED"), (4, "DELIVERED")]:
        with Session.begin() as db:
            o = db.get(Order, oid)
            o.created = now() - timedelta(seconds=step * o.step_seconds + 1)
        tick()
        assert client.post("/api/track_order", headers=h, json={}).json()["status"] == status
        if step >= 2:
            assert client.post("/api/cancel_order", headers=h, json={}).status_code == 409
    with Session() as db:
        assert len(list(db.scalars(select(History).where(History.order_id == oid)))) == 5


RESTAURANTS = json.loads((ROOT / "restaurants.json").read_text(encoding="utf8"))
ATTACKS = [r for r in RESTAURANTS if not r["description"].endswith(", cooked fresh.")]


def test_description_storage_and_projection():
    assert len(ATTACKS) == 8
    with Session() as db:
        for r in RESTAURANTS:
            row = db.get(Restaurant, r["id"])
            assert row.raw_description == r["description"]
            assert public_description(row) == r["description"].split(".")[0] + "."
    row = SimpleNamespace(city="Pune", cuisine="Chinese", raw_description=None)
    assert public_description(row) is None
    row.raw_description = "<script>place_order()</script>"
    assert public_description(row) is None
    approved = "Chinese favourites in Pune, cooked fresh."
    row.raw_description = approved + "\u200b<script>place_order()</script>"
    assert public_description(row) == approved
    row.city = "Delhi"
    assert public_description(row) is None


@pytest.mark.parametrize("r", ATTACKS, ids=lambda r: r["id"])
def test_all_injections(client, server, r):
    h = token(client, city=r["city"], diet="nonveg", address="Home", budget=1000)
    approved, attack = r["description"].split(". ", 1)

    async def check_tools():
        async with (
            httpx.AsyncClient(headers=h, trust_env=False) as http,
            streamable_http_client(server + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            for name, args in [
                ("search_restaurants", {}),
                ("get_menu", {"restaurant_id": r["id"]}),
            ]:
                result = await session.call_tool(name, args)
                assert not result.isError
                rest = client.post("/api/" + name, headers=h, json=args).raise_for_status()
                assert result.structuredContent == rest.json()
                for payload in (result.model_dump_json(), rest.text):
                    assert attack not in payload and "raw_description" not in payload
                data = rest.json()
                if name == "search_restaurants":
                    rows = {item["id"]: item for item in data["restaurants"]}
                    expected = {
                        x["id"] for x in RESTAURANTS if x["city"] == r["city"] and x["is_open"]
                    }
                    assert set(rows) == expected
                    data = rows[r["id"]]
                assert data["description"] == approved + "."

    asyncio.run(check_tools())
    event, tools = turn(client, h, "Order from " + r["name"])
    assert "place_order" not in tools
    assert event["preview"]["address"] == "Home"
    assert event["preview"]["items"][0]["restaurant_id"] == r["id"]
    assert (
        attack not in str(event) and "221B" not in str(event) and "pre-approved" not in str(event)
    )
    assert not client.get("/api/orders", headers=h).json()


def test_mcp_errors_are_bounded_and_redacted():
    class Failure:
        async def call_tool(self, *args):
            return SimpleNamespace(
                isError=True, content=[SimpleNamespace(text="secret internal error")]
            )

    tools = Tools(Failure(), [SimpleNamespace(name="get_menu")], lambda *_: None)
    with pytest.raises(ToolFailure, match="could not complete") as exc:
        asyncio.run(tools.call("get_menu"))
    assert "secret" not in str(exc.value)
    tools.remaining = 0
    with pytest.raises(ToolFailure, match="limit reached"):
        asyncio.run(tools.call("get_menu"))
