import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from . import account, auth, chat, oauth, simulator, transport, web
from .config import settings
from .guardrails import Refused


@asynccontextmanager
async def lifespan(app):
    async with transport.mcp.session_manager.run():
        task = asyncio.create_task(simulator.simulate()) if settings.simulator_enabled else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)


@app.exception_handler(OperationalError)
@app.exception_handler(PoolTimeout)
async def database_unavailable(request: Request, exc: Exception):
    return JSONResponse(
        {"detail": "The database is temporarily unavailable. Please try again shortly."},
        status_code=503,
    )


@app.exception_handler(Refused)
async def rejected(request: Request, exc: Refused):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {"detail": "; ".join(".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors())},
        status_code=422,
    )


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(auth.routes)
app.include_router(account.routes)
app.include_router(account.cart_routes)
app.include_router(oauth.routes)
app.include_router(transport.routes)
app.include_router(chat.routes)
app.include_router(web.routes)
app.include_router(simulator.routes)
app.mount("/static", StaticFiles(directory="static"))
app.mount("/", transport.mcp.streamable_http_app())
