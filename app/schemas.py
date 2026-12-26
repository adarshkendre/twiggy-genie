from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
City = Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Money = Annotated[int, Field(ge=0, le=10000000)]
Rating = Annotated[float, Field(ge=0, le=5)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, from_attributes=True)


class Personal(Schema):
    name: Name = "Guest"
    address: Name = "City centre"
    city: City
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: Diet
    allergens: list[Name] = Field(max_length=40)
    budget: Money = 500

    @model_validator(mode="after")
    def pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both coordinates")
        return self


class Login(Schema):
    model_config = ConfigDict(str_strip_whitespace=False)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Signup(Login):
    profile: Personal


class RestaurantData(Schema):
    id: str = Field(pattern="^R[0-9]{3}$")
    name: Name
    city: City
    cuisine: Name
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: Rating
    is_open: bool
    open_hours: Name
    price_band: int = Field(ge=1, le=4)


class DishData(Schema):
    id: str = Field(pattern="^D[0-9]{4}$")
    restaurant_id: Name
    name: Name
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[Name]
    prep_minutes: int = Field(gt=0)
    spice_level: int = Field(ge=0, le=5)
    price: int = Field(gt=0)
    rating: Rating


class Meal(DishData):
    restaurant: Name
    cuisine: Name
    distance_km: float
    eta: int


class Match(RestaurantData):
    dishes: list[Meal]
    description: str | None = None


class Results(Schema):
    restaurants: list[Match]
    unsupported_allergens: list[str] = Field(default_factory=list)


class Menu(Schema):
    dishes: list[Meal]
    description: str | None = None


class Limits(Schema):
    diet: Diet | None = None
    exclude_allergens: list[Name] = Field(default_factory=list, max_length=40)
    max_total: Money | None = None


class Search(Limits):
    dish_query: Name | None = None
    query: Name | None = None
    cuisine: Name | None = None
    city: City | None = None
    restaurant_id: Name | None = None
    veg: bool = False
    jain: bool = False
    max_price: Money | None = None
    min_rating: Rating = 0
    max_eta: Money | None = None
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)


class MenuRequest(Schema):
    restaurant_id: Name


class Portion(Schema):
    dish_id: Name
    quantity: int = Field(ge=1, le=50)


class Change(Limits):
    additional: list[Portion] = Field(default_factory=list, max_length=5)
    dish_id: Name
    quantity: int = Field(1, ge=0, le=50)
    set_quantity: bool = False
    replace_id: Name | None = None


class Line(Meal):
    quantity: int


class Basket(Schema):
    pending_allergens: list[str] = Field(default_factory=list)
    default_budget: int
    items: list[Line]
    total: int
    eta: int
    revision: int


class Preview(Basket):
    login_required: bool
    confirmation_id: str
    expires_at: datetime
    address: str
    city: str
    requires_second_confirmation: bool


class Approval(Schema):
    confirmation_id: Name
    confirm_high_value: bool = False


class OrderRef(Schema):
    order_id: Name | None = None


class Tracking(OrderRef):
    prefer_active: bool = False


class Purchased(Schema):
    dish_id: str
    name: str
    price: int
    quantity: int


class Status(Schema):
    status: str
    at: datetime


class Receipt(Schema):
    simulated_seconds_remaining: int | None = None
    order_id: str
    status: str
    total: int
    eta: int
    created: datetime
    items: list[Purchased]
    history: list[Status]


class Placed(Schema):
    ask_again: bool
    order: Receipt | None = None
