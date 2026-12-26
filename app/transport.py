"""Single registry publishes flat MCP arguments and typed REST bodies."""

import inspect

import jwt
from fastapi import APIRouter, Depends
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.concurrency import run_in_threadpool

from . import schemas as s
from .auth import decode, identity
from .commerce import execute
from .config import settings
from .oauth import resource, verify_access


class Verifier:
    async def verify_token(self, token):
        if token.startswith("twg_"):
            return await run_in_threadpool(verify_access, token)
        try:
            claims = decode(token)
            return AccessToken(
                token=token,
                subject=claims["sub"],
                resource=resource(),
                client_id="twiggy",
                expires_at=claims["exp"],
                scopes=["commerce"],
            )
        except jwt.InvalidTokenError:
            return None


host = settings.public_host
base = "https://" + host if host else settings.mcp_server_url.removesuffix("/mcp")
mcp = FastMCP(
    "Twiggy",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    token_verifier=Verifier(),
    auth=AuthSettings(
        issuer_url=base,
        resource_server_url=base + "/mcp",
        required_scopes=["commerce"],
        validate_token_resource=True,
    ),
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"] + ([host] if host else []),
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"] + ([base] if host else []),
    ),
)

routes = APIRouter(prefix="/api")
TOOLS = {
    "search_restaurants": (
        s.Search,
        s.Results,
        "Open restaurants in profile city with up to six matching dishes each. INR rupees, minutes, spice 0–5. Query matches restaurant or dish.",
    ),
    "get_menu": (s.MenuRequest, s.Menu, "Full eligible menu for an open restaurant, e.g. R001."),
    "add_to_cart": (
        s.Change,
        s.Basket,
        "Add portions, optionally with additional dishes atomically. set_quantity for absolute count, 0 removes. replace_id swaps an existing item. Include request diet, exclude_allergens and explicit max_total on every add.",
    ),
    "view_cart": (None, s.Basket, "Show current cart, total INR and ETA."),
    "preview_order": (
        None,
        s.Preview,
        "Return the complete preview. Show it and ask for user approval before placing.",
    ),
    "place_order": (
        s.Approval,
        s.Placed,
        "Requires a registered account. Submit the current confirmation_id after consent. When ask_again is true, obtain a second approval and repeat with confirm_high_value true.",
    ),
    "track_order": (
        s.Tracking,
        s.Receipt,
        "Get status by order ID, defaults to latest. prefer_active looks for an ongoing order first. eta is the original estimate in minutes.",
    ),
    "cancel_order": (
        s.OrderRef,
        s.Receipt,
        "Cancel a placed or accepted order, defaults to latest.",
    ),
}


def publish(name, model, result, description):
    async def invoke(**kwargs):
        token = get_access_token()
        if not token or not token.subject:
            raise ValueError("Unauthorized")
        args = [model(**kwargs)] if model else []
        return await run_in_threadpool(execute, token.subject, name, *args)

    # Preserve top-level tool parameters instead of wrapping input in 'data'.
    parameters = []
    for key, field in (model.model_fields if model else {}).items():
        default = (
            inspect.Parameter.empty
            if field.is_required()
            else field.get_default(call_default_factory=True)
        )
        parameters.append(
            inspect.Parameter(
                key,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=field.rebuild_annotation(),
                default=default,
            )
        )
    invoke.__signature__ = inspect.Signature(parameters, return_annotation=result)
    read_only = name in {"search_restaurants", "get_menu", "view_cart", "track_order"}
    mcp.add_tool(
        invoke,
        name=name,
        description=description,
        structured_output=True,
        annotations=ToolAnnotations(
            readOnlyHint=read_only,
            destructiveHint=name in {"add_to_cart", "place_order", "cancel_order"},
            openWorldHint=False,
        ),
        meta={"securitySchemes": [{"type": "oauth2", "scopes": ["commerce"]}]},
    )
    if model:

        def endpoint(data: model, uid=Depends(identity)):
            return execute(uid, name, data)
    else:

        def endpoint(uid=Depends(identity)):
            return execute(uid, name)

    routes.add_api_route(
        "/" + name,
        endpoint,
        methods=["POST"],
        response_model=result,
        name=name,
        description=description,
    )


for name, spec in TOOLS.items():
    publish(name, *spec)


@routes.put("/profile")
def change_profile(data: s.Personal, uid=Depends(identity)) -> s.Personal:
    return execute(uid, "update_profile", data)


@routes.get("/orders")
def orders(uid=Depends(identity)) -> list[s.Receipt]:
    return execute(uid, "orders")
