"""Typed REST and future MCP commerce contracts; no ownership or price overrides."""
from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator
from app.auth_schemas import Diet, InputModel
from app.preferences import normalize_allergens, normalize_diet

DishId = Annotated[str, StringConstraints(pattern=r"^D[0-9]{4}$")]
RestaurantId = Annotated[str, StringConstraints(pattern=r"^R[0-9]{3}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
PositiveMoney = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=99)]
EtaLimit = Annotated[int, Field(strict=True, ge=1, le=1440)]

class CartConstraints(InputModel):
    """Restrictions only. New restrictions may tighten, never widen a draft."""
    diet: Diet | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_total: PositiveMoney | None = None
    max_eta_minutes: EtaLimit | None = None

    @field_validator("diet", mode="before")
    @classmethod
    def validate_diet(cls, value):
        return None if value is None else normalize_diet(value)

    @field_validator("exclude_allergens", mode="before")
    @classmethod
    def validate_allergens(cls, value):
        return normalize_allergens(value)

class DishFilters(InputModel):
    # Discovery parameters accept integer strings for HTTP query parameters.
    dish_query: ShortText | None = None
    diet: Diet | None = None
    veg_type: Literal["veg","egg","nonveg"] | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_price: int | None = Field(default=None, ge=1, le=1_000_000)
    max_total: int | None = Field(default=None, ge=1, le=1_000_000)
    quantity: int = Field(default=1, ge=1, le=99)
    max_eta_minutes: int | None = Field(default=None, ge=1, le=1440)
    min_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_spice_level: int | None = Field(default=None, ge=0, le=5)

    @field_validator("diet", mode="before")
    @classmethod
    def validate_diet(cls, value):
        return None if value is None else normalize_diet(value)

    @field_validator("exclude_allergens", mode="before")
    @classmethod
    def validate_allergens(cls, value):
        return normalize_allergens(value)

    @model_validator(mode="after")
    def spice_range(self):
        if self.min_spice_level is not None and self.max_spice_level is not None and self.min_spice_level > self.max_spice_level:
            raise ValueError("min_spice_level cannot exceed max_spice_level")
        return self

    def constraints(self) -> CartConstraints:
        return CartConstraints(diet=self.diet, exclude_allergens=self.exclude_allergens,
                               max_total=self.max_total, max_eta_minutes=self.max_eta_minutes)

class SearchFilters(DishFilters):
    query: ShortText | None = None
    restaurant_name: ShortText | None = None
    restaurant_id: RestaurantId | None = None
    cuisine: ShortText | None = None
    min_rating: float | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    sort_by: Literal["recommended","rating","price","eta"] = "recommended"
    limit: int = Field(default=10, ge=1, le=20)
    offset: int = Field(default=0, ge=0, le=120)
    dishes_per_restaurant: int = Field(default=3, ge=1, le=10)

class MenuFilters(DishFilters):
    eligible_only: bool = False

class CartMutation(InputModel):
    operation: Literal["add","set","remove","replace","clear","restrict"] = "add"
    dish_id: DishId | None = None
    quantity: Quantity | None = None
    replace_dish_id: DishId | None = None
    constraints: CartConstraints = Field(default_factory=CartConstraints)

    @model_validator(mode="after")
    def operation_fields(self):
        if self.operation in {"clear","restrict"}:
            if self.dish_id is not None or self.quantity is not None or self.replace_dish_id is not None:
                raise ValueError("clear and restrict accept no dish_id, quantity or replace_dish_id")
            if self.operation == "clear" and self.constraints != CartConstraints():
                raise ValueError("clear cannot set new constraints")
            if self.operation == "restrict" and self.constraints == CartConstraints():
                raise ValueError("restrict requires at least one explicit constraint")
            return self
        if self.dish_id is None:
            raise ValueError("dish_id is required")
        if self.operation == "replace":
            if self.replace_dish_id is None or self.replace_dish_id == self.dish_id:
                raise ValueError("replace needs a different replace_dish_id")
        elif self.replace_dish_id is not None:
            raise ValueError("replace_dish_id is only valid for replace")
        if self.operation == "set" and self.quantity is None:
            raise ValueError("set requires quantity")
        if self.operation == "remove" and self.quantity is not None:
            raise ValueError("remove deletes the entire item; omit quantity")
        return self

class CommerceIssue(BaseModel):
    code: str
    message: str
    dish_id: str | None = None

class RestaurantView(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: float
    road_distance_km: float
    travel_minutes: int

class DishView(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg","egg","nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int
    eligible: bool
    issues: list[CommerceIssue] = Field(default_factory=list)

class RestaurantMatch(BaseModel):
    restaurant: RestaurantView
    matching_dish_count: int
    min_price: int
    min_eta_minutes: int
    dishes: list[DishView]

class SearchResult(BaseModel):
    city: str
    applied_constraints: CartConstraints
    profile_budget: int
    total_matches: int
    offset: int
    limit: int
    restaurants: list[RestaurantMatch]

class MenuResult(BaseModel):
    restaurant: RestaurantView
    applied_constraints: CartConstraints
    profile_budget: int
    dishes: list[DishView]

class CartLine(BaseModel):
    dish: DishView
    quantity: int
    line_total: int

class CartView(BaseModel):
    cart_id: str
    version: int
    profile_version: int
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    item_count: int
    total: int
    currency: Literal["INR"] = "INR"
    eta_minutes: int | None
    constraints: CartConstraints
    effective_constraints: CartConstraints
    profile_budget: int
    requires_budget_approval: bool
    requires_large_order_approval: bool
    ready_for_preview: bool
    issues: list[CommerceIssue]

OrderStatus = Literal["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED","CANCELLED"]

class OrderLine(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    dietary_snapshot: dict

class OrderView(BaseModel):
    order_id: str
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    total: int
    currency: Literal["INR"] = "INR"
    eta_minutes: int
    remaining_eta_minutes: int
    address: str
    city: str
    created_at: datetime
    cancelled_at: datetime | None
    can_cancel: bool
    items: list[OrderLine]

class OrdersPage(BaseModel):
    orders: list[OrderView]
    limit: int
    offset: int
    has_more: bool
