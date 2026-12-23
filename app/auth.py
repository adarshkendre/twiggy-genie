from collections import defaultdict, deque
from datetime import timedelta
from threading import Lock
from time import monotonic

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .config import settings as cfg
from .database import Session
from .models import Cart, Profile, User, now
from .schemas import Login, Personal, Signup

hasher = PasswordHasher()
dummy = hasher.hash("not a login")
routes = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)
buckets = defaultdict(deque)
lock = Lock()


def throttle(request: Request):
    ts = monotonic()
    path = request.url.path
    with lock:
        bucket = buckets[(path, request.client.host)]
        while bucket and ts - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= (240 if path.endswith("/token") else 30):
            raise HTTPException(429, "Try again in a minute")
        bucket.append(ts)


def issue(uid):
    ts = now()
    return {
        "token": jwt.encode(
            {
                "sub": uid,
                "aud": "twiggy",
                "iss": "twiggy",
                "iat": ts,
                "exp": ts + timedelta(minutes=cfg.access_token_expire_minutes),
            },
            cfg.jwt_secret_key.get_secret_value(),
            algorithm=cfg.jwt_algorithm,
        )
    }


def decode(token):
    return jwt.decode(
        token,
        cfg.jwt_secret_key.get_secret_value(),
        algorithms=[cfg.jwt_algorithm],
        audience="twiggy",
        issuer="twiggy",
        options={"require": ["sub", "iat", "exp"]},
    )


def credentials(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    try:
        if auth:
            return decode(auth.credentials)["sub"], auth.credentials
    except jwt.InvalidTokenError:
        pass
    raise HTTPException(
        401, "Invalid or expired bearer token", headers={"WWW-Authenticate": "Bearer"}
    )


def identity(auth=Depends(credentials)):
    return auth[0]


def create(profile, email=None, password=None):
    try:
        with Session.begin() as db:
            user = User(email=email, password_hash=hasher.hash(password) if password else None)
            db.add(user)
            db.flush()
            db.add_all([Profile(user_id=user.id, **profile.model_dump()), Cart(user_id=user.id)])
            return issue(user.id)
    except IntegrityError as exc:
        raise HTTPException(409, "Account already registered") from exc


@routes.post("/eval/token", dependencies=[Depends(throttle)])
def evaluate(data: Personal):
    return create(data)


@routes.post("/signup", dependencies=[Depends(throttle)])
def signup(data: Signup):
    return create(data.profile, data.email.lower(), data.password)


@routes.post("/login", dependencies=[Depends(throttle)])
def login(data: Login):
    with Session() as db:
        user = db.scalar(select(User).where(User.email == data.email.lower()))
        try:
            if hasher.verify(user.password_hash if user else dummy, data.password) and user:
                return issue(user.id)
        except VerificationError:
            pass
        raise HTTPException(401, "Invalid email or password")


@routes.get("/profile")
def profile(uid=Depends(identity)) -> Personal:
    with Session() as db:
        p = db.get(Profile, uid)
        if not p:
            raise HTTPException(401, "Unknown account")
        return Personal.model_validate(p)
