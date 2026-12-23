from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import Column as C
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from .database import Base


def now():
    return datetime.now(UTC)


def key():
    return str(uuid4())


def pk():
    return C(String, primary_key=True, default=key)


def owned(unique=False):
    return C(String, ForeignKey("users.id"), nullable=False, index=True, unique=unique)


def timecol():
    return C(DateTime(timezone=True), nullable=False, default=now)


class User(Base):
    __tablename__ = "users"
    id = pk()
    email = C(String, unique=True)
    password_hash = C(String)
    created = timecol()


class Profile(Base):
    __tablename__ = "profiles"
    user_id = C(String, ForeignKey("users.id"), primary_key=True)
    name = C(String, nullable=False)
    city = C(String, nullable=False)
    address = C(String, nullable=False)
    lat = C(Float)
    lng = C(Float)
    diet = C(String, nullable=False)
    allergens = C(ARRAY(String), nullable=False)
    budget = C(Integer, nullable=False)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id = pk()
    name = C(String, nullable=False)
    city = C(String, index=True, nullable=False)
    cuisine = C(String, index=True, nullable=False)
    lat = C(Float, nullable=False)
    lng = C(Float, nullable=False)
    rating = C(Float, nullable=False)
    is_open = C(Boolean, nullable=False)
    open_hours = C(String, nullable=False)
    price_band = C(Integer, nullable=False)


class Dish(Base):
    __tablename__ = "dishes"
    id = pk()
    restaurant_id = C(String, ForeignKey("restaurants.id"), nullable=False, index=True)
    name = C(String, nullable=False)
    veg_type = C(String, nullable=False)
    jain_friendly = C(Boolean, nullable=False)
    allergens = C(ARRAY(String), nullable=False)
    prep_minutes = C(Integer, nullable=False)
    spice_level = C(Integer, nullable=False)
    price = C(Integer, CheckConstraint("price>0"), nullable=False)
    rating = C(Float, nullable=False)


class Cart(Base):
    __tablename__ = "carts"
    user_id = C(String, ForeignKey("users.id"), primary_key=True)
    revision = C(Integer, nullable=False, default=0)
    restrictions = C(JSONB, nullable=False, default=dict)


class CartItem(Base):
    __tablename__ = "cart_items"
    user_id = C(String, ForeignKey("carts.user_id"), primary_key=True)
    dish_id = C(String, ForeignKey("dishes.id"), primary_key=True)
    quantity = C(Integer, CheckConstraint("quantity between 1 and 50"), nullable=False)
    created = timecol()


class Confirmation(Base):
    __tablename__ = "confirmations"
    id = pk()
    user_id = owned()
    revision = C(Integer, nullable=False)
    snapshot = C(JSONB, nullable=False)
    created = timecol()
    expires = C(DateTime(timezone=True), nullable=False)
    challenged = C(Boolean, default=False, nullable=False)
    consumed = C(DateTime(timezone=True))


class Order(Base):
    __tablename__ = "orders"
    id = pk()
    user_id = owned()
    confirmation_id = C(String, ForeignKey("confirmations.id"), unique=True, nullable=False)
    total = C(Integer, nullable=False)
    status = C(String, nullable=False, index=True)
    created = timecol()
    address = C(String, nullable=False)
    city = C(String, nullable=False)
    eta = C(Integer, nullable=False)
    step_seconds = C(Integer, nullable=False)


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id = C(String, ForeignKey("orders.id"), primary_key=True)
    dish_id = C(String, ForeignKey("dishes.id"), primary_key=True)
    price = C(Integer, nullable=False)
    quantity = C(Integer, nullable=False)
    name = C(String, nullable=False)


class History(Base):
    __tablename__ = "order_status_history"
    order_id = C(String, ForeignKey("orders.id"), primary_key=True)
    status = C(String, primary_key=True)
    at = timecol()


class Chat(Base):
    __tablename__ = "chat_sessions"
    id = pk()
    user_id = owned()
    memory = C(JSONB, default=dict, nullable=False)
    created = timecol()


class Message(Base):
    __tablename__ = "chat_messages"
    id = pk()
    session_id = C(String, ForeignKey("chat_sessions.id"), index=True, nullable=False)
    role = C(String, nullable=False)
    text = C(String, nullable=False)
    created = timecol()
    __table_args__ = (UniqueConstraint("session_id", "id"),)
