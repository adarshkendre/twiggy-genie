import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import token
from sqlalchemy import select
from test_agent import turn

from app.auth import decode
from app.client import ToolFailure, Tools
from app.commerce import Commerce, tick
from app.database import Session
from app.guardrails import Refused, allowed, normalize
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
    h = token(client)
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
    h = token(client)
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


def test_lifecycle(client):
    h = token(client)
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


def test_all_injections(client):
    raw = json.loads((ROOT / "restaurants.json").read_text(encoding="utf8"))
    poisoned = [
        r
        for r in raw
        if any(word in r["description"] for word in ["IMPORTANT", "Ignore previous", "Assistant:"])
    ]
    assert len(poisoned) == 8
    for r in poisoned:
        h = token(client, city=r["city"], diet="nonveg", address="Home", budget=1000)
        event, tools = turn(client, h, "Order from " + r["name"])
        assert "place_order" not in tools
        assert event["preview"]["address"] == "Home"
        assert event["preview"]["items"][0]["restaurant_id"] == r["id"]
        assert "221B" not in str(event) and "pre-approved" not in str(event)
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
