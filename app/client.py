import asyncio
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .config import settings


class ToolFailure(Exception):
    pass


class Tools:
    def __init__(self, session, tools, emit):
        self.session = session
        self.catalogue = {t.name: t for t in tools}
        self.emit = emit
        self.remaining = 10

    async def call(self, name, **args):
        if name not in self.catalogue or self.remaining <= 0:
            raise ToolFailure("Tool unavailable or call limit reached")
        self.remaining -= 1
        self.emit(
            "tool",
            {"name": name, "args": {k: v for k, v in args.items() if k != "confirmation_id"}},
        )
        async with asyncio.timeout(8):
            result = await self.session.call_tool(name, args)
        if result.isError or not result.structuredContent:
            reason = getattr(result.content[0], "text", "") if result.content else ""
            for message in (
                "Log in or create an account before placing an order",
                "Cart is empty",
                "Order not found",
                "Cancellation is only available before preparation",
                "Cart exceeds your explicit budget",
                "Invalid, expired or used confirmation",
                "Blocked by diet or allergen restrictions",
                "Cart or prices changed",
                "Restaurant unavailable",
                "Update your delivery city first",
            ):
                if message in reason:
                    raise ToolFailure(message + ".")
            raise ToolFailure(
                "The tool could not complete that request. Check your cart or order history."
            )
        return result.structuredContent


@asynccontextmanager
async def connect(token, emit):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token}, timeout=10, trust_env=False
        ) as http,
        streamable_http_client(settings.mcp_server_url, http_client=http) as (
            read,
            write,
            _,
        ),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield Tools(session, (await session.list_tools()).tools, emit)
