import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn


@pytest.fixture(scope="session")
def server():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    os.environ.update(MCP_SERVER_URL=url + "/mcp", AGENT_MODE="offline")
    from app.config import settings

    settings.mcp_server_url = url + "/mcp"
    settings.agent_mode = "offline"
    worker = uvicorn.Server(
        uvicorn.Config("app.main:app", host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    for _ in range(200):
        if worker.started:
            break
        if not thread.is_alive():
            raise RuntimeError("Server startup failed")
        time.sleep(0.1)
    assert worker.started
    yield url
    worker.should_exit = True
    thread.join(10)


@pytest.fixture
def client(server):
    with httpx.Client(base_url=server, timeout=20, trust_env=False) as c:
        yield c


def token(client, *, registered=False, **overrides):
    p = {"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500}
    if registered:
        from uuid import uuid4

        result = (
            client.post(
                "/api/signup",
                json={
                    "email": f"{uuid4()}@example.com",
                    "password": str(uuid4()),
                    "profile": p | overrides,
                },
            )
            .raise_for_status()
            .json()
        )
    else:
        result = client.post("/api/eval/token", json=p | overrides).raise_for_status().json()
    assert list(result) == ["token"]
    return {"Authorization": "Bearer " + result["token"]}
