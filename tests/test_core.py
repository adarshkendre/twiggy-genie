import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
from conftest import token
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def test_login(client):
    account = {"email": f"{uuid4()}@example.com", "password": "proper-password"}
    p = {"city": "Delhi", "diet": "jain", "allergens": ["soy"]}
    assert client.post("/api/signup", json=dict(**account, profile=p)).is_success
    assert client.post("/api/login", json=account | {"password": "wrong-pass"}).status_code == 401
    t = client.post("/api/login", json=account).json()["token"]
    assert (
        client.get("/api/profile", headers={"Authorization": "Bearer " + t}).json()["diet"]
        == "jain"
    )
    assert client.post("/mcp", json={}).status_code == 401
    assert (
        client.post("/mcp", headers={"Authorization": "Bearer invalid"}, json={}).status_code == 401
    )


def test_mcp(client, server):
    headers = token(client, registered=True)

    async def run():
        async with (
            httpx.AsyncClient(headers=headers, trust_env=False) as http,
            streamable_http_client(server + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert len(tools) == 8 and all(t.inputSchema and t.outputSchema for t in tools)

            async def call(name, **args):
                r = await session.call_tool(name, args)
                assert not r.isError, r.content
                return r.structuredContent

            rows = (
                await call("search_restaurants", cuisine="South Indian", max_eta=45, min_rating=4.5)
            )["restaurants"]
            assert "R001" in [r["id"] for r in rows]
            assert (await call("get_menu", restaurant_id="R001"))["dishes"][0]["id"] == "D0001"
            await call("add_to_cart", dish_id="D0001")
            assert (await call("view_cart"))["total"] == 343
            assert (await session.call_tool("place_order", {})).isError
            p = await call("preview_order")
            o = (await call("place_order", confirmation_id=p["confirmation_id"]))["order"]
            assert (await call("track_order"))["order_id"] == o["order_id"]
            assert (await call("cancel_order"))["status"] == "CANCELLED"

    asyncio.run(run())


def test_checkout(client):
    a, b = token(client, registered=True), token(client)

    def post(name, h=a, **args):
        return client.post("/api/" + name, json=args, headers=h)

    post("add_to_cart", dish_id="D0001").raise_for_status()
    assert post("view_cart", b).json()["total"] == 0

    def preview():
        return post("preview_order").json()["confirmation_id"]

    old = preview()
    assert post("place_order", b, confirmation_id=old).status_code == 409
    post("add_to_cart", dish_id="D0001", quantity=2, set_quantity=True)
    assert post("place_order", confirmation_id=old).status_code == 409
    new = preview()
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: post("place_order", confirmation_id=new), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    order = client.get("/api/orders", headers=a).json()[0]
    assert order["total"] == 686
    for action in ["cancel_order", "track_order"]:
        assert post(action, b, order_id=order["order_id"]).status_code == 409
