import math
import re
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import delete, select

from .config import settings
from .database import Session
from .guardrails import (
    TRACKED_ALLERGENS,
    allowed,
    combine,
    normalize,
    public_description,
    quote,
    require,
)
from .models import (
    Cart,
    CartItem,
    Confirmation,
    Dish,
    History,
    Order,
    OrderItem,
    Profile,
    Restaurant,
    User,
    now,
)
from .schemas import (
    Basket,
    Limits,
    Line,
    Match,
    Menu,
    Personal,
    Placed,
    Preview,
    Purchased,
    Receipt,
    RestaurantData,
    Results,
    Status,
)

STEPS = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


def explore_terms(query, city):
    text = " ".join(query.casefold().split())
    cities = "bengaluru|bangalore" if city == "Bengaluru" else re.escape(city.casefold())
    text = re.sub(rf"\b(?:in )?(?:{cities})\b", " ", text)
    text = re.sub(r"\b(?:near me|nearby|restaurants?)\b", " ", text)
    return text.split()


def advance(db, o):
    if o.status not in STEPS:
        return
    current = now()
    for i in range(STEPS.index(o.status) + 1, len(STEPS)):
        due = o.created + timedelta(seconds=o.step_seconds * i)
        if current < due:
            break
        o.status = STEPS[i]
        db.add(History(order_id=o.id, status=o.status, at=due))


def tick():
    with Session.begin() as db:
        rows = (
            select(Order)
            .where(Order.status.in_(STEPS[:-1]))
            .order_by(Order.created)
            .with_for_update(skip_locked=True)
        )
        for o in db.scalars(rows):
            advance(db, o)


class Commerce:
    """One transaction per invocation. The cart row serializes all mutations for a user."""

    def __init__(self, db, uid, write):
        self.db = db
        self.uid = uid
        self.cart = db.get(Cart, uid, with_for_update=write)
        self.p = db.get(Profile, uid)
        require(self.p and self.cart, "Unknown account")
        self.pending = (self.cart.pending_profile or {}).get("allergens", [])
        self.effective = Personal.model_validate(self.p).model_copy(
            update={"allergens": self.p.allergens + self.pending}
        )

    def search_restaurants(self, a):
        require(a.city in (None, self.p.city), "Update your delivery city first")
        unknown = normalize(self.effective.allergens + a.exclude_allergens) - TRACKED_ALLERGENS
        if unknown:
            return Results(restaurants=[], unsupported_allergens=sorted(unknown))
        q = (
            select(Restaurant, Dish)
            .join(Dish)
            .where(
                Restaurant.city == self.p.city,
                Restaurant.is_open,
                Restaurant.rating >= a.min_rating,
                Dish.spice_level.between(a.min_spice, a.max_spice),
            )
        )
        if a.restaurant_id:
            q = q.where(Restaurant.id == a.restaurant_id)
        if a.cuisine:
            q = q.where(Restaurant.cuisine.icontains(a.cuisine, autoescape=True))
        if a.veg:
            q = q.where(Dish.veg_type == "veg")
        if a.jain:
            q = q.where(Dish.jain_friendly, Dish.veg_type == "veg")
        for limit in [a.max_price, a.max_total]:
            if limit is not None:
                q = q.where(Dish.price <= limit)
        if a.dish_query:
            for term in a.dish_query.split():
                q = q.where(Dish.name.icontains(term, autoescape=True))
        if a.query:
            for term in explore_terms(a.query, self.p.city):
                q = q.where(
                    Dish.name.icontains(term, autoescape=True)
                    | Restaurant.name.icontains(term, autoescape=True)
                    | Restaurant.cuisine.icontains(term, autoescape=True)
                )
        groups = {}
        for r, d in self.db.execute(
            q.order_by(Restaurant.rating.desc(), Dish.rating.desc(), Dish.price, Dish.id)
        ):
            if not allowed(d, self.effective, a):
                continue
            meal = quote(r, d, self.p)
            if a.max_eta is not None and meal.eta > a.max_eta:
                continue
            if r.id not in groups:
                groups[r.id] = Match(
                    **RestaurantData.model_validate(r).model_dump(),
                    description=public_description(r),
                    dishes=[],
                )
            if len(groups[r.id].dishes) < 6:
                groups[r.id].dishes.append(meal)
        return Results(restaurants=list(groups.values()))

    def get_menu(self, a):
        r = self.db.get(Restaurant, a.restaurant_id)
        require(r and r.city == self.p.city and r.is_open, "Restaurant unavailable")
        dishes = self.db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))
        return Menu(
            description=public_description(r),
            dishes=[quote(r, d, self.p) for d in dishes if allowed(d, self.effective, Limits())],
        )

    def view_cart(self):
        rules = Limits.model_validate(self.cart.restrictions)
        q = (
            select(CartItem, Dish, Restaurant)
            .join(Dish, CartItem.dish_id == Dish.id)
            .join(Restaurant)
            .where(CartItem.user_id == self.uid)
            .order_by(CartItem.created, CartItem.dish_id)
        )
        items = []
        for item, d, r in self.db.execute(q.with_for_update(read=True)):
            require(r.is_open and r.city == self.p.city, "Restaurant unavailable")
            require(allowed(d, self.effective, rules), "Blocked by diet or allergen restrictions")
            items.append(Line(**quote(r, d, self.p).model_dump(), quantity=item.quantity))
        # V1's schema restricts unit prices to whole INR. Never round fractional input.
        subtotal = sum((Decimal(i.price) * i.quantity for i in items), Decimal(0))
        total = int(subtotal)
        require(
            rules.max_total is None or total <= rules.max_total, "Cart exceeds your explicit budget"
        )
        return Basket(
            pending_allergens=self.pending,
            default_budget=self.p.budget,
            items=items,
            total=total,
            eta=max((i.eta for i in items), default=0),
            revision=self.cart.revision,
        )

    def clear(self):
        self.cart.invite_hash = self.cart.invite_until = None
        self.db.execute(delete(CartItem).where(CartItem.user_id == self.uid))
        self.cart.restrictions = {}
        self.cart.revision += 1

    def update_profile(self, a):
        require(
            normalize(self.pending) <= normalize(a.allergens),
            "Review allergies in chat before dropping temporary exclusions.",
        )
        self.cart.pending_profile = None
        self.clear()
        for name, val in a.model_dump().items():
            setattr(self.p, name, val)
        return Personal.model_validate(self.p)

    def add_to_cart(self, a):
        if a.additional:
            require(a.quantity and not a.set_quantity and not a.replace_id, "Invalid bundle")
            self.add_to_cart(a.model_copy(update={"additional": []}))
            for portion in a.additional:
                result = self.add_to_cart(
                    a.model_copy(update={**portion.model_dump(), "additional": []})
                )
            return result
        db = self.db
        require(db.get(Dish, a.dish_id), "Unknown dish")
        item = db.get(CartItem, (self.uid, a.dish_id))
        if a.replace_id:
            old = db.get(CartItem, (self.uid, a.replace_id))
            require(old and a.quantity and a.replace_id != a.dish_id, "Invalid replacement")
            db.delete(old)
        if not a.quantity:
            require(item, "Item not in your cart")
            db.delete(item)
        elif item:
            n = a.quantity if a.set_quantity else a.quantity + item.quantity
            require(n <= 50, "Maximum 50 portions per dish")
            item.quantity = n
        else:
            db.add(CartItem(user_id=self.uid, dish_id=a.dish_id, quantity=a.quantity))
        self.cart.restrictions = combine(self.cart.restrictions, a).model_dump()
        self.cart.revision += 1
        db.flush()
        result = self.view_cart()
        if not result.items:
            self.cart.restrictions = {}
        return result

    def registered(self):
        user = self.db.get(User, self.uid)
        return bool(user and user.email and user.password_hash)

    def preview_order(self):
        self.cart.revision += 1
        c = self.view_cart()
        require(c.items, "Cart is empty")
        snapshot = dict(**c.model_dump(), address=self.p.address, city=self.p.city)
        confirmation = Confirmation(
            user_id=self.uid,
            revision=c.revision,
            snapshot=snapshot,
            expires=now() + timedelta(seconds=settings.confirmation_ttl_seconds),
        )
        self.db.add(confirmation)
        self.db.flush()
        return Preview(
            **snapshot,
            login_required=not self.registered(),
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires,
            requires_second_confirmation=c.total > 2000,
        )

    def place_order(self, a):
        require(self.registered(), "Log in or create an account before placing an order")
        db = self.db
        conf = db.scalar(
            select(Confirmation)
            .where(Confirmation.user_id == self.uid, Confirmation.id == a.confirmation_id)
            .with_for_update()
        )
        require(
            conf
            and not conf.consumed
            and conf.expires > now()
            and conf.revision == self.cart.revision,
            "Invalid, expired or used confirmation. Preview again.",
        )
        c = self.view_cart()
        require(
            dict(**c.model_dump(), address=self.p.address, city=self.p.city) == conf.snapshot,
            "Cart or prices changed. Preview again.",
        )
        if c.total > 2000 and not (conf.challenged and a.confirm_high_value):
            conf.challenged = True
            return Placed(ask_again=True)
        conf.consumed = now()
        o = Order(
            user_id=self.uid,
            confirmation_id=conf.id,
            total=c.total,
            eta=c.eta,
            status="PLACED",
            address=self.p.address,
            city=self.p.city,
            step_seconds=settings.simulator_step_seconds,
        )
        db.add(o)
        db.flush()
        db.add(History(order_id=o.id, status=o.status, at=o.created))
        for i in c.items:
            db.add(
                OrderItem(
                    order_id=o.id, dish_id=i.id, quantity=i.quantity, price=i.price, name=i.name
                )
            )
        self.clear()
        return Placed(ask_again=False, order=self.receipt(o))

    def receipt(self, o):
        self.db.flush()
        lines = self.db.scalars(
            select(OrderItem).where(OrderItem.order_id == o.id).order_by(OrderItem.dish_id)
        )
        history = self.db.scalars(
            select(History).where(History.order_id == o.id).order_by(History.at)
        )
        return Receipt(
            simulated_seconds_remaining=max(
                0,
                math.ceil((len(STEPS) - 1) * o.step_seconds - (now() - o.created).total_seconds()),
            )
            if o.status in STEPS[:-1]
            else None,
            order_id=o.id,
            status=o.status,
            total=o.total,
            eta=o.eta,
            created=o.created,
            items=[Purchased.model_validate(i) for i in lines],
            history=[Status.model_validate(h) for h in history],
        )

    def orders(self):
        rows = self.db.scalars(
            select(Order).where(Order.user_id == self.uid).order_by(Order.created.desc()).limit(50)
        )
        return [self.receipt(o) for o in rows]

    def lookup(self, a):
        q = select(Order).where(Order.user_id == self.uid)
        if a.order_id:
            q = q.where(Order.id == a.order_id)
        o = self.db.scalar(q.order_by(Order.created.desc()).limit(1).with_for_update())
        require(o, "Order not found")
        advance(self.db, o)
        return o

    def track_order(self, a):
        if not a.order_id and getattr(a, "prefer_active", False):
            active = (
                select(Order)
                .where(Order.user_id == self.uid, Order.status.in_(STEPS[:-1]))
                .order_by(Order.created.desc())
                .limit(1)
                .with_for_update()
            )
            while o := self.db.scalar(active):
                advance(self.db, o)
                if o.status in STEPS[:-1]:
                    return self.receipt(o)
                self.db.flush()
        return self.receipt(self.lookup(a))

    def cancel_order(self, a):
        o = self.lookup(a)
        require(o.status in STEPS[:2], "Cancellation is only available before preparation")
        o.status = "CANCELLED"
        self.db.add(History(order_id=o.id, status=o.status))
        return self.receipt(o)


def execute(uid, operation, *args):
    with Session.begin() as db:
        write = operation not in {"search_restaurants", "get_menu", "orders"}
        return getattr(Commerce(db, uid, write), operation)(*args)
