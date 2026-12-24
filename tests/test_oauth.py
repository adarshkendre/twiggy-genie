import asyncio
import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from conftest import token
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

CHATGPT = "https://chatgpt.com/connector_platform_oauth_redirect"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
GOOGLE = "https://oauth-redirect.googleusercontent.com/r/example"


def account(client):
    response = client.post(
        "/api/signup",
        json={
            "email": f"{uuid4()}@example.com",
            "password": secrets.token_urlsafe(24),
            "profile": {"city": "Pune", "diet": "veg", "allergens": ["peanut"]},
        },
    )
    return {"Authorization": "Bearer " + response.raise_for_status().json()["token"]}


def approve(client, server, headers, html, allow=True):
    handle = re.search('data-handle="([^"]+)"', html)[1]
    return client.post(
        "/oauth/consent",
        headers={**headers, "Origin": server},
        json={"handle": handle, "allow": allow},
    )


class Store:
    tokens = info = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, value):
        self.tokens = value

    async def get_client_info(self):
        return self.info

    async def set_client_info(self, value):
        self.info = value


def test_sdk_oauth(client, server):
    h = account(client)
    store = Store()

    async def run():
        result = {}

        async def redirect(url):
            assert url.startswith(server + "/authorize?")
            html = client.get(url).raise_for_status().text
            target = approve(client, server, h, html).raise_for_status().json()["redirect"]
            assert target.startswith(CLAUDE + "?")
            result.update(parse_qs(urlsplit(target).query))

        async def callback():
            assert result["iss"] == [server]
            return result["code"][0], result["state"][0]

        oauth = OAuthClientProvider(
            server + "/mcp",
            OAuthClientMetadata(
                redirect_uris=[CLAUDE], client_name="Test", token_endpoint_auth_method="none"
            ),
            store,
            redirect,
            callback,
        )
        async with (
            httpx.AsyncClient(auth=oauth, timeout=20, trust_env=False) as http,
            streamable_http_client(server + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert len(tools) == 8
            assert {t.name for t in tools if t.annotations.readOnlyHint} == {
                "search_restaurants",
                "get_menu",
                "view_cart",
                "track_order",
            }
            result = await session.call_tool("search_restaurants", {})
            rows = result.structuredContent["restaurants"]
            assert rows and all(r["city"] == "Pune" for r in rows)

    asyncio.run(run())
    auth = {"Authorization": "Bearer " + store.tokens.access_token}
    assert client.get("/api/profile", headers=auth).status_code == 401
    row = client.get("/api/connections", headers=h).json()[0]
    path = "/api/connections/" + row["id"]
    client.delete(path, headers=token(client))
    assert client.get("/api/connections", headers=h).json() == [row]
    client.delete(path, headers=h)
    assert client.post("/mcp", headers=auth, json={}).status_code == 401
    assert not client.get("/api/connections", headers=h).json()


@pytest.mark.parametrize(
    ("redirect", "method"),
    [(CHATGPT, "none"), (CLAUDE, "client_secret_post"), (GOOGLE, "client_secret_basic")],
)
def test_oauth_lifecycle(client, server, redirect, method):
    h = account(client)
    reg = (
        client.post(
            "/register", json={"redirect_uris": [redirect], "token_endpoint_auth_method": method}
        )
        .raise_for_status()
        .json()
    )
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = {
        "client_id": reg["client_id"],
        "redirect_uri": redirect,
        "resource": server + "/mcp",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "response_type": "code",
        "state": "test+state",
    }
    for change in [
        {"resource": "https://wrong.example/mcp"},
        {"redirect_uri": "https://example.org/"},
        {"code_challenge_method": "plain"},
        {"scope": "admin"},
    ]:
        assert client.get("/authorize", params=params | change).status_code == 400
    html = client.get("/authorize", params=params).raise_for_status().text
    denial = approve(client, server, {}, html, False).json()
    assert "error=access_denied" in denial["redirect"] and "code=" not in denial["redirect"]
    html = client.get("/authorize", params=params).raise_for_status().text
    assert approve(client, server, token(client), html).status_code == 403
    assert approve(client, "https://untrusted.example", h, html).status_code == 403
    response = approve(client, server, h, html).raise_for_status().json()
    assert approve(client, server, h, html).status_code == 400
    returned = parse_qs(urlsplit(response["redirect"]).query)
    assert returned["state"] == [params["state"]] and returned["iss"] == [server]
    credentials = {"client_id": reg["client_id"]}
    auth = None
    if method == "client_secret_basic":
        credentials = {}
        auth = (reg["client_id"], reg["client_secret"])
    if method == "client_secret_post":
        credentials["client_secret"] = reg["client_secret"]

    def post(fields, path="/token"):
        return client.post(path, data=credentials | fields, auth=auth)

    request = {
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
        "code": returned["code"][0],
        "code_verifier": verifier,
    }
    for change in [
        {"code_verifier": "x" * 48},
        {"resource": server + "/other"},
        {"redirect_uri": "https://example.org"},
    ]:
        assert post(request | change).status_code == 400
    tokens = post(request).raise_for_status().json()
    assert post(request).status_code == 400
    refresh = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
    rotated = post(refresh).raise_for_status().json()
    assert rotated["refresh_token"] != tokens["refresh_token"]
    assert (
        client.post(
            "/mcp", json={}, headers={"Authorization": "Bearer " + tokens["access_token"]}
        ).status_code
        == 401
    )
    if method == "none":
        assert post(refresh).status_code == 400
    else:
        assert post({"token": rotated["access_token"]}, "/revoke").is_success
    assert post(dict(refresh, refresh_token=rotated["refresh_token"])).status_code == 400


def test_oauth_discovery(client, server):
    assert server + "/mcp" in client.get("/connect").text
    challenge = client.post("/mcp", json={})
    assert challenge.status_code == 401
    assert (
        server + "/.well-known/oauth-protected-resource/mcp"
        in challenge.headers["www-authenticate"]
    )
    assert client.get("/.well-known/oauth-protected-resource/mcp").json()[
        "authorization_servers"
    ] == [server]
    meta = client.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"] == server and meta["code_challenge_methods_supported"] == ["S256"]
    for uri in [
        CHATGPT + "#fragment",
        CLAUDE + "?other=1",
        "https://chatgpt.com.evil.example/oauth",
        "javascript:alert(1)",
    ]:
        assert client.post("/register", json={"redirect_uris": [uri]}).status_code == 400
