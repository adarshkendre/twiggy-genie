import asyncio

import httpx
from conftest import token
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_agent import turn


def test_guest_blocked_even_after_preview(client, server):
    guest = token(client)
    client.post("/api/add_to_cart", headers=guest, json={"dish_id": "D0001"}).raise_for_status()
    event, _ = turn(client, guest, "preview")
    assert event["preview"]["login_required"]
    result, calls = turn(client, guest, "yes", event["session"]["id"])
    assert result["login_required"] and "place_order" not in calls
    preview = client.post("/api/preview_order", headers=guest).json()
    args = {"confirmation_id": preview["confirmation_id"], "confirm_high_value": True}
    response = client.post("/api/place_order", headers=guest, json=args)
    assert response.status_code == 409 and "Log in" in response.json()["detail"]

    async def check_mcp():
        async with (
            httpx.AsyncClient(headers=guest, trust_env=False) as http,
            streamable_http_client(server + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            assert (await session.call_tool("place_order", args)).isError

    asyncio.run(check_mcp())
    assert client.get("/api/orders", headers=guest).json() == []


def test_guest_claim_revalidates_and_requires_new_approval(client):
    guest = token(client)

    def post(user, op, **kw):
        return client.post("/api/" + op, headers=user, json=kw)

    post(guest, "add_to_cart", dish_id="D0001").raise_for_status()
    old = post(guest, "preview_order").json()
    args = {"guest_token": guest["Authorization"].split()[1], "revision": old["revision"]}
    wrong = token(client, registered=True, city="Pune")
    assert post(wrong, "cart/claim", **args).status_code == 409
    owner = token(client, registered=True)
    post(owner, "add_to_cart", dish_id="D0001").raise_for_status()
    assert post(owner, "cart/claim", **args).status_code == 409
    assert post(owner, "view_cart").json()["total"] == 343
    post(owner, "add_to_cart", dish_id="D0001", quantity=0).raise_for_status()
    assert post(owner, "cart/claim", **args).json()["total"] == 343
    assert post(guest, "view_cart").json()["total"] == 0
    assert post(owner, "place_order", confirmation_id=old["confirmation_id"]).status_code == 409
    fresh = post(owner, "preview_order").json()
    assert not fresh["login_required"]
    assert post(owner, "place_order", confirmation_id=fresh["confirmation_id"]).is_success
