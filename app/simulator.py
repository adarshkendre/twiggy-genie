import asyncio
import logging
import time

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from .auth import credentials, decode
from .chat import event
from .commerce import execute, tick
from .database import Session
from .guardrails import Refused
from .models import Cart, Order

routes = APIRouter()


async def simulate():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            logging.getLogger(__name__).exception("Could not advance orders")
        await asyncio.sleep(2)


def snapshot(uid):
    with Session() as db:
        revision = db.scalar(select(Cart.revision).where(Cart.user_id == uid))
        orders = db.execute(
            select(Order.id, Order.status)
            .where(Order.user_id == uid)
            .order_by(Order.created.desc())
            .limit(30)
        ).all()
        return revision, dict(orders)


@routes.get("/api/events")
async def events(auth=Depends(credentials)):
    uid, token = auth
    expires = decode(token)["exp"]

    async def stream():
        last = None
        seen = {}
        while time.time() < expires:
            revision, orders = await asyncio.to_thread(snapshot, uid)
            if revision != last:
                last = revision
                try:
                    cart = await asyncio.to_thread(execute, uid, "view_cart")
                except Refused as exc:
                    yield event("failure", str(exc))
                else:
                    yield event("cart", cart.model_dump())
            for oid, status in orders.items():
                if seen.get(oid) != status and (seen or status not in ("CANCELLED", "DELIVERED")):
                    yield event("order", {"order_id": oid, "status": status})
            seen = orders
            yield ": keepalive\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
