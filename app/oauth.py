"""MCP authorization code flow. Opaque credentials are scoped to this resource only."""

import base64
import hashlib
import re
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from mcp.server.auth.handlers.authorize import AuthorizationRequest
from mcp.server.auth.handlers.token import TokenRequest
from mcp.server.auth.provider import AccessToken
from mcp.shared.auth import OAuthClientMetadata, OAuthToken
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select
from starlette.concurrency import run_in_threadpool

from .auth import decode, identity, throttle
from .config import settings
from .database import Session
from .models import OAuthClient, OAuthGrant, OAuthRefresh, User, now
from .web import templates

routes = APIRouter()
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
PAGE = {
    **PRIVATE,
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}
METHODS = ["none", "client_secret_post", "client_secret_basic"]
GRANTS = ["authorization_code", "refresh_token"]


def issuer():
    return (
        "https://" + settings.public_host
        if settings.public_host
        else settings.mcp_server_url.removesuffix("/mcp")
    )


def resource():
    return issuer() + "/mcp"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def error(name="invalid_request", status=400):
    return JSONResponse({"error": name}, status_code=status, headers=PRIVATE)


def platform(uri):
    # Exact provider callbacks only. Never fetch DCR metadata or use a claimed client name.
    if re.fullmatch(
        r"https://chatgpt\.com/(?:connector_platform_oauth_redirect|connector/oauth/[A-Za-z0-9_-]+)",
        uri,
    ):
        return "ChatGPT"
    if uri in {
        "https://claude.ai/api/mcp/auth_callback",
        "https://claude.com/api/mcp/auth_callback",
    }:
        return "Claude"
    if re.fullmatch(
        r"https://oauth-redirect(?:-sandbox|-test)?\.googleusercontent\.com/[ar]/[a-zA-Z0-9_-]+",
        uri,
    ):
        return "Google"
    if settings.app_env != "production" and re.fullmatch(
        r"http://(?:127\.0\.0\.1|localhost):[0-9]{1,5}/[a-zA-Z0-9/_-]*", uri
    ):
        return "Local development client"
    return None


@routes.get("/.well-known/oauth-protected-resource")
@routes.get("/.well-known/oauth-protected-resource/mcp")
def protected():
    return {
        "resource": resource(),
        "authorization_servers": [issuer()],
        "scopes_supported": ["commerce"],
        "bearer_methods_supported": ["header"],
        "resource_name": "Twiggy",
    }


@routes.get("/.well-known/oauth-authorization-server")
def metadata():
    base = issuer()
    return {
        "issuer": base,
        "authorization_endpoint": base + "/authorize",
        "token_endpoint": base + "/token",
        "registration_endpoint": base + "/register",
        "revocation_endpoint": base + "/revoke",
        "token_endpoint_auth_methods_supported": METHODS,
        "revocation_endpoint_auth_methods_supported": METHODS,
        "response_types_supported": ["code"],
        "grant_types_supported": GRANTS,
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": ["commerce"],
        "authorization_response_iss_parameter_supported": True,
        "service_documentation": base + "/connect",
    }


@routes.post("/register", dependencies=[Depends(throttle)])
def register(data: dict):
    try:
        meta = OAuthClientMetadata.model_validate(data)
    except ValidationError:
        return error("invalid_client_metadata")
    redirects = data.get("redirect_uris")
    if (
        not redirects
        or len(redirects) > 8
        or any(not isinstance(u, str) or not platform(u) for u in redirects)
    ):
        return error("invalid_redirect_uri")
    method = meta.token_endpoint_auth_method or "client_secret_basic"
    if (
        method not in METHODS
        or meta.scope not in (None, "", "commerce")
        or meta.response_types != ["code"]
        or "authorization_code" not in meta.grant_types
        or set(meta.grant_types) - set(GRANTS)
    ):
        return error("invalid_client_metadata")
    secret = secrets.token_urlsafe(32) if method != "none" else None
    client = OAuthClient(
        redirects=redirects,
        method=method,
        secret_hash=digest(secret) if secret else None,
        refresh="refresh_token" in meta.grant_types,
    )
    with Session.begin() as db:
        db.add(client)
    result = {
        "client_id": client.id,
        "client_id_issued_at": int(client.created.timestamp()),
        "token_endpoint_auth_method": method,
        "scope": "commerce",
        "grant_types": meta.grant_types,
        "response_types": ["code"],
        "redirect_uris": redirects,
    }
    if secret:
        result.update(client_secret=secret, client_secret_expires_at=0)
    return JSONResponse(result, status_code=201, headers=PRIVATE)


def valid_target(params):
    return params.get("resource", resource()) == resource()


@routes.get("/authorize", dependencies=[Depends(throttle)])
def authorize(request: Request):
    params = request.query_params
    if len(params.multi_items()) != len(params) or params.get("code_challenge_method") != "S256":
        return error()
    try:
        req = AuthorizationRequest.model_validate(dict(params))
    except ValidationError:
        return error()
    uri = params.get("redirect_uri", "")
    if not valid_target(params):
        return error("invalid_target")
    if req.scope not in (None, "", "commerce"):
        return error("invalid_scope")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", req.code_challenge) or len(req.state or "") > 4096:
        return error()
    handle = secrets.token_urlsafe(32)
    with Session.begin() as db:
        client = db.get(OAuthClient, req.client_id)
        if not client or uri not in client.redirects or not platform(uri):
            return error()
        db.execute(delete(OAuthGrant).where(OAuthGrant.expires <= now()))
        db.add(
            OAuthGrant(
                client_id=client.id,
                resource=resource(),
                redirect=uri,
                challenge=req.code_challenge,
                pending_hash=digest(handle),
                state=req.state,
                expires=now() + timedelta(minutes=10),
            )
        )
    return templates.TemplateResponse(
        request=request,
        name="connect.html",
        headers=PAGE,
        context={
            "handle": handle,
            "platform": platform(uri),
            "redirect": uri,
            "endpoint": resource(),
        },
    )


class Consent(BaseModel):
    handle: str = Field(min_length=43, max_length=43)
    allow: bool


@routes.post("/oauth/consent", dependencies=[Depends(throttle)])
def consent(request: Request, data: Consent):
    # No ambient cookie authentication. A fresh, one-use page handle and a Twiggy login
    # are required for approval. Denial does not require a login.
    if request.headers.get("origin") != issuer():
        raise HTTPException(403, "Open this page at the Twiggy sign-in URL.")
    uid = None
    if data.allow:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        try:
            if scheme.lower() != "bearer":
                raise HTTPException(401, "Sign in to continue.")
            uid = decode(token)["sub"]
        except jwt.InvalidTokenError as exc:
            raise HTTPException(401, "Sign in to continue.") from exc
    with Session.begin() as db:
        row = db.scalar(
            select(OAuthGrant)
            .where(OAuthGrant.pending_hash == digest(data.handle))
            .with_for_update()
        )
        if not row or row.expires <= now() or row.resource != resource():
            raise HTTPException(400, "Connection request expired. Restart from your assistant.")
        params = {"iss": issuer()}
        if row.state is not None:
            params["state"] = row.state
        if data.allow:
            user = db.get(User, uid)
            if not user or not user.email:
                raise HTTPException(403, "Use a registered Twiggy account.")
            params["code"] = secrets.token_urlsafe(32)
            row.user_id = uid
            row.pending_hash = row.state = None
            row.code_hash = digest(params["code"])
            row.expires = now() + timedelta(seconds=90)
        else:
            db.delete(row)
            params["error"] = "access_denied"
        return JSONResponse({"redirect": row.redirect + "?" + urlencode(params)}, headers=PRIVATE)


def authenticate(db, params, header):
    secret = params.get("client_secret")
    method = "client_secret_post" if secret is not None else "none"
    if header:
        if secret is not None or not header.lower().startswith("basic "):
            return None
        try:
            cid, secret = base64.b64decode(header[6:], validate=True).decode().split(":", 1)
        except ValueError:
            return None
        if params.setdefault("client_id", cid) != cid:
            return None
        method = "client_secret_basic"
    client = db.get(OAuthClient, params.get("client_id", ""))
    if not client or client.method != method:
        return None
    if client.secret_hash and not secrets.compare_digest(client.secret_hash, digest(secret or "")):
        return None
    return client


def exchange(params, header, revoke):
    with Session.begin() as db:
        client = authenticate(db, params, header)
        if not client:
            return error("invalid_client", 401)
        if revoke:
            value = digest(params.get("token", ""))
            db.execute(
                delete(OAuthGrant).where(
                    OAuthGrant.client_id == client.id,
                    (OAuthGrant.access_hash == value)
                    | OAuthGrant.id.in_(
                        select(OAuthRefresh.grant_id).where(OAuthRefresh.digest == value)
                    ),
                )
            )
            return JSONResponse({}, headers=PRIVATE)
        if not valid_target(params):
            return error("invalid_target")
        if params.get("scope", "commerce") != "commerce":
            return error("invalid_scope")
        try:
            grant = TokenRequest.model_validate(params).root
        except ValidationError:
            return error()
        query = (
            select(OAuthGrant)
            .where(
                OAuthGrant.client_id == client.id,
                OAuthGrant.resource == resource(),
                OAuthGrant.expires > now(),
                OAuthGrant.user_id.is_not(None),
            )
            .with_for_update()
        )
        if grant.grant_type == "authorization_code":
            row = db.scalar(query.where(OAuthGrant.code_hash == digest(grant.code)))
            if (
                not row
                or params.get("redirect_uri") != row.redirect
                or not re.fullmatch(r"[a-zA-Z0-9._~-]{43,128}", grant.code_verifier)
            ):
                return error("invalid_grant")
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(grant.code_verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            if not secrets.compare_digest(challenge, row.challenge):
                return error("invalid_grant")
            row.code_hash = None
            row.expires = now() + timedelta(days=30)
        else:
            key = digest(grant.refresh_token)
            row = db.scalar(
                query.where(
                    OAuthGrant.id
                    == select(OAuthRefresh.grant_id)
                    .where(OAuthRefresh.digest == key)
                    .scalar_subquery()
                )
            )
            if not row or not client.refresh:
                return error("invalid_grant")
            previous = db.get(OAuthRefresh, key)
            if previous.used:
                db.delete(row)
                return error("invalid_grant")
            previous.used = True
        access = "twg_" + secrets.token_urlsafe(32)
        row.access_hash = digest(access)
        ts = now()
        row.access_until = min(ts + timedelta(hours=1), row.expires)
        refresh = None
        if client.refresh:
            refresh = secrets.token_urlsafe(32)
            db.add(OAuthRefresh(digest=digest(refresh), grant_id=row.id))
        token = OAuthToken(
            access_token=access,
            scope="commerce",
            refresh_token=refresh,
            expires_in=int((row.access_until - ts).total_seconds()),
        )
        return JSONResponse(token.model_dump(exclude_none=True), headers=PRIVATE)


@routes.post("/token", dependencies=[Depends(throttle)])
@routes.post("/revoke", dependencies=[Depends(throttle)])
async def token(request: Request):
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/x-www-form-urlencoded"
    ):
        return error()
    try:
        pairs = parse_qsl(
            (await request.body()).decode(), keep_blank_values=True, max_num_fields=20
        )
    except ValueError:
        return error()
    if len(pairs) != len(dict(pairs)):
        return error()
    return await run_in_threadpool(
        exchange, dict(pairs), request.headers.get("authorization"), request.url.path == "/revoke"
    )


def verify_access(value):
    with Session() as db:
        row = db.scalar(
            select(OAuthGrant).where(
                OAuthGrant.access_hash == digest(value),
                OAuthGrant.resource == resource(),
                OAuthGrant.access_until > now(),
                OAuthGrant.expires > now(),
            )
        )
        if row:
            return AccessToken(
                token=value,
                subject=row.user_id,
                client_id=row.client_id,
                resource=row.resource,
                expires_at=int(row.access_until.timestamp()),
                scopes=["commerce"],
            )
    return None


@routes.get("/connect")
def connect(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="connect.html",
        headers=PAGE,
        context={"endpoint": resource(), "handle": None},
    )


@routes.get("/api/connections")
def connections(uid=Depends(identity)):
    with Session() as db:
        rows = db.scalars(
            select(OAuthGrant)
            .where(
                OAuthGrant.user_id == uid,
                OAuthGrant.access_hash.is_not(None),
                OAuthGrant.expires > now(),
            )
            .order_by(OAuthGrant.created.desc())
        )
        return [
            {
                "id": r.id,
                "platform": platform(r.redirect),
                "created": r.created,
                "redirect": r.redirect,
            }
            for r in rows
        ]


@routes.delete("/api/connections/{grant_id}")
def disconnect(grant_id: str, uid=Depends(identity)):
    with Session.begin() as db:
        db.execute(delete(OAuthGrant).where(OAuthGrant.user_id == uid, OAuthGrant.id == grant_id))
    return {"disconnected": True}
