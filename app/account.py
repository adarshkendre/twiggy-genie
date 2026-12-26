"""First-party account actions. The caller supplies the authenticated owner, never the LLM."""

import hashlib
import re
import secrets
from datetime import timedelta

import jwt
from fastapi import APIRouter, Depends
from pydantic import Field, SecretStr
from sqlalchemy import func, select

from .auth import decode, identity
from .commerce import Commerce
from .database import Session
from .guardrails import TRACKED_ALLERGENS, Refused, allowed, combine, normalize, quote, require
from .models import Cart, CartItem, Dish, Favourite, Order, OrderItem, Restaurant, key, now
from .schemas import Change, Limits, Schema, Search

routes = APIRouter(prefix="/api/group")
cart_routes = APIRouter(prefix="/api/cart")


class GuestCart(Schema):
    guest_token: SecretStr
    revision: int


@cart_routes.post("/claim")
def claim_guest_cart(data: GuestCart, uid=Depends(identity)):
    """Transfer items only. Never copy the guest's profile, approval or invitation."""
    try:
        source = decode(data.guest_token.get_secret_value())["sub"]
    except jwt.InvalidTokenError as exc:
        raise Refused("Guest session expired. Please rebuild your cart.") from exc
    with Session.begin() as db:
        list(
            db.scalars(
                select(Cart)
                .where(Cart.user_id.in_([uid, source]))
                .order_by(Cart.user_id)
                .with_for_update()
            )
        )
        guest, account = Commerce(db, source, True), Commerce(db, uid, True)
        require(account.registered() and not guest.registered(), "Invalid cart transfer")
        basket = guest.view_cart()
        require(
            basket.items and basket.revision == data.revision,
            "Guest cart changed. Please review your items.",
        )
        require(
            not account.view_cart().items,
            "Your account already has a cart. Guest items were not added.",
        )
        limits = combine(
            guest.cart.restrictions,
            Limits(
                diet=guest.p.diet, exclude_allergens=sorted(normalize(guest.effective.allergens))
            ),
        )
        for item in basket.items:
            account.add_to_cart(
                Change(dish_id=item.id, quantity=item.quantity, **limits.model_dump())
            )
        guest.clear()
        return account.view_cart()


def allergy_change(text):
    """Capture declarations independently of provider availability or proposed filters."""
    text = text.replace("’", "'")
    if re.search(
        r"\b(?:not|no longer|remove|delete|am i|are you) (?:allergic|allergies|allergy)\b",
        text,
    ):
        return []
    pattern = (
        r"\b(?:allergic to|allerg(?:y|ies) to|intolerant to|my allergies are|add (?:an? )?allergy(?: to)?|allerg(?:y|ies):)\s+(.+)"
        r"|\b(tree[ _-]nuts?|[\w-]+) (?:allergy|intolerance|se allergy)(?! to\b)\b"
    )
    names = []
    for match in re.finditer(pattern, text):
        value = match[1] or match[2]
        for part in re.split(r"\s*(?:[,;/&+]|\band\b|\bor\b|\baur\b)\s*", value):
            part = re.sub(r"^(?:i(?:'m| am) )?(?:allergic to |also |to |now |both )*", "", part)
            if re.match(
                r"(?:please|now|today|so|can|show|order|suggest|find|get|i|my|don't|deliver|under|make)\b",
                part,
            ):
                continue
            name = re.match(
                r"(?:tree[ _-]nuts?|soy[a]? sauce|[\w-]+)", re.sub(r"^(?:avoid|no) ", "", part)
            )
            if name:
                names.append(name[0][:100])
    return sorted(normalize(names))


def change(uid, patch=None, ticket=None, confirm=False):
    with Session.begin() as db:
        c = Commerce(db, uid, True)
        pending = c.cart.pending_profile or {}
        if patch is None:
            require(
                ticket and pending.get("ticket") == ticket,
                "That profile change has expired. Please repeat it.",
            )
            c.cart.pending_profile = None
            c.cart.revision += 1
            if not confirm:
                return "Change discarded. Your saved profile is unchanged. Removed dishes weren’t restored."
            if "address" in pending:
                c.p.address = pending["address"]
                c.p.lat = c.p.lng = None
                c.clear()
                return "Delivery address saved. I cleared the cart and reset the coordinates."
            c.p.allergens = sorted(normalize(c.p.allergens + pending["allergens"]))
            return "Allergies saved to your profile. Please preview again before ordering."
        ticket = key()
        if "address" in patch:
            require(
                not c.pending,
                "Please confirm the pending allergy change before updating your address.",
            )
            c.cart.pending_profile = dict(patch, ticket=ticket)
            message = f"Deliver to {patch['address']} in {c.p.city}? Saving will clear the cart and reset delivery coordinates."
        else:
            names = sorted(normalize(c.pending + patch["allergens"]))
            if len(normalize(c.p.allergens + names)) > 40:
                # Fail closed even when the submitted list cannot fit a profile.
                names = ["unverified_allergy_list"]
            c.cart.pending_profile = {"ticket": ticket, "allergens": names}
            rules = Limits(exclude_allergens=names)
            removed = []
            for line in db.scalars(select(CartItem).where(CartItem.user_id == uid)):
                d = db.get(Dish, line.dish_id)
                if not allowed(d, c.p, rules):
                    removed.append(d.name)
                    db.delete(line)
            if removed:
                db.flush()
                if not db.scalar(select(CartItem).where(CartItem.user_id == uid)):
                    c.cart.restrictions = {}
            message = "Excluding " + ", ".join(names) + " immediately. "
            if removed:
                message += "Removed " + ", ".join(removed) + " from the cart. "
            if set(names) - TRACKED_ALLERGENS:
                message += "The menu can’t verify every exclusion, so I’ve blocked dish selection. "
            message += "Save these allergies to your profile?"
        c.cart.revision += 1
        return ticket, message


def eligible(c, dish):
    restaurant = c.db.get(Restaurant, dish.restaurant_id)
    if (
        restaurant.is_open
        and restaurant.city == c.p.city
        and allowed(dish, c.effective, Limits.model_validate(c.cart.restrictions))
    ):
        return quote(restaurant, dish, c.p).model_dump()


def preferences(uid, action, dish_id=None, limits=None):
    with Session.begin() as db:
        c = Commerce(db, uid, True)
        if action == "usual":
            # Count distinct orders, not portions. A recent order breaks a tie.
            count = func.count(func.distinct(Order.id))
            ids = db.scalars(
                select(OrderItem.dish_id)
                .join(Order)
                .where(Order.user_id == uid, Order.status != "CANCELLED")
                .group_by(OrderItem.dish_id)
                .having(count >= 2)
                .order_by(count.desc(), func.max(Order.created).desc(), OrderItem.dish_id)
            )
        elif dish_id:
            dish = db.get(Dish, dish_id)
            require(dish and eligible(c, dish), "That dish is unavailable for your profile.")
            fav = db.get(Favourite, (uid, dish_id))
            if action == "save" and not fav:
                db.add(Favourite(user_id=uid, dish_id=dish_id))
            if action == "remove" and fav:
                db.delete(fav)
            return dish.name
        else:
            ids = db.scalars(
                select(Favourite.dish_id)
                .where(Favourite.user_id == uid)
                .order_by(Favourite.created.desc())
            )
        ranked = list(ids)
        rules = Limits.model_validate(c.cart.restrictions)
        available = {
            d.id: quote(r, d, c.p).model_dump()
            for d, r in db.execute(
                select(Dish, Restaurant)
                .join(Restaurant)
                .where(Dish.id.in_(ranked), Restaurant.city == c.p.city, Restaurant.is_open)
            )
            if allowed(d, c.effective, rules) and (not limits or allowed(d, c.effective, limits))
        }
        return [available[did] for did in ranked if did in available]


def review(uid):
    with Session.begin() as db:
        c = Commerce(db, uid, True)
        require(c.pending, "There are no pending allergies to review.")
        return c.cart.pending_profile["ticket"], ", ".join(c.pending)


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def invite(uid, close=False):
    with Session.begin() as db:
        cart = db.get(Cart, uid, with_for_update=True)
        code = secrets.token_urlsafe(32)
        cart.invite_hash = None if close else digest(code)
        cart.invite_until = None if close else now() + timedelta(minutes=30)
        cart.revision += 1
        return code


class Invitation(Schema):
    code: str = Field(min_length=43, max_length=43)


class Contribution(Invitation):
    dish_id: str = Field(pattern="^D[0-9]{4}$")


def host(db, code, uid):
    # Lock in stable order, including when two hosts contribute to each other.
    owner = db.scalar(select(Cart.user_id).where(Cart.invite_hash == digest(code)))
    require(owner and owner != uid, "Invalid invite or you already own this cart.")
    carts = {
        x.user_id: x
        for x in db.scalars(
            select(Cart)
            .where(Cart.user_id.in_([uid, owner]))
            .order_by(Cart.user_id)
            .with_for_update()
        )
    }
    cart = carts[owner]
    require(
        cart.invite_hash == digest(code) and cart.invite_until > now(),
        "This invite is no longer active.",
    )
    return Commerce(db, owner, True), Commerce(db, uid, True)


@routes.post("/menu")
def shared_menu(a: Invitation, uid=Depends(identity)):
    with Session.begin() as db:
        c, friend = host(db, a.code, uid)
        dishes = [
            d
            for r in c.search_restaurants(Search()).restaurants
            for d in r.dishes
            if allowed(d, friend.effective, Limits())
            and allowed(d, c.effective, Limits.model_validate(c.cart.restrictions))
        ]
        # Do not disclose host address, distance, identity, existing cart or confirmation.
        return {
            "city": c.p.city,
            "items": [d.model_dump(exclude={"distance_km", "eta"}) for d in dishes],
        }


@routes.post("/add")
def contribute(a: Contribution, uid=Depends(identity)):
    with Session.begin() as db:
        c, friend = host(db, a.code, uid)
        dish = db.get(Dish, a.dish_id)
        require(
            dish and allowed(dish, friend.effective, Limits()), "Dish unavailable for your profile."
        )
        c.add_to_cart(Change(dish_id=a.dish_id))
        return {"added": dish.name}
