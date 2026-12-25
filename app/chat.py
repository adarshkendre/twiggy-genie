import asyncio
import json
import logging
import re
from contextlib import suppress

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from .agent import respond
from .auth import credentials, identity
from .client import connect
from .database import Session
from .models import Chat, Message
from .schemas import Schema

routes = APIRouter(prefix="/api")
# Leave connections available for loopback MCP calls while chat rows are locked.
turn_capacity = asyncio.Semaphore(5)


class Prompt(Schema):
    message: str = Field(min_length=1, max_length=800)
    session_id: str | None = None


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@routes.get("/chats/{session_id}")
def history(session_id: str, uid=Depends(identity)):
    with Session() as db:
        chat = db.get(Chat, session_id)
        if not chat or chat.user_id != uid:
            raise HTTPException(404, "Chat not found")
        messages = db.scalars(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created.desc())
            .limit(80)
        )
        return [{"role": m.role, "text": m.text} for m in reversed(list(messages))]


@routes.post("/chat")
async def chat(data: Prompt, auth=Depends(credentials)):
    uid, token = auth
    with Session.begin() as db:
        if data.session_id:
            room = db.get(Chat, data.session_id)
            if not room or room.user_id != uid:
                raise HTTPException(404, "Chat not found")
        else:
            room = Chat(user_id=uid)
            db.add(room)
            db.flush()
        sid = room.id

    async def stream():
        queue = asyncio.Queue()

        def emit(name, value):
            queue.put_nowait(event(name, value))

        async def produce():
            try:
                with Session.begin() as db:
                    # A second turn must never race an outstanding confirmation.
                    room = db.get(Chat, sid, with_for_update={"nowait": True})
                    emit("session", {"id": sid})
                    async with asyncio.timeout(40), connect(token, emit) as tools:
                        reply, memory = await respond(data.message, room.memory, tools, emit, uid)
                    room.memory = memory
                    db.add_all(
                        [
                            Message(session_id=sid, role=role, text=text)
                            for role, text in [("user", data.message), ("assistant", reply)]
                        ]
                    )
                for word in re.findall(r"\S+\s*", reply):
                    emit("text", word)
                    await asyncio.sleep(0.012)
                emit("done", {})
            except OperationalError:
                emit("failure", "Chat is busy. Please retry shortly.")
            except Exception as exc:  # noqa: BLE001 - redact nested MCP errors at the SSE boundary
                logging.getLogger(__name__).warning("Chat turn failed (%s)", type(exc).__name__)
                emit(
                    "failure",
                    "Couldn’t finish this turn. Check your cart and orders before retrying.",
                )

        async def run():
            try:
                async with turn_capacity:
                    await produce()
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(run())
        try:
            while (chunk := await queue.get()) is not None:
                yield chunk
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
