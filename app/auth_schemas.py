"""Typed request and public response contracts. No database secrets leave these schemas."""
import re
from datetime import datetime
from typing import Annotated, Literal
from pydantic import (
    BaseModel, ConfigDict, Field, SecretStr, StringConstraints,
    field_validator, model_validator,
)
from app.preferences import normalize_allergens, normalize_city, normalize_diet

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
Budget = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
Latitude = Annotated[float, Field(strict=True, ge=-90, le=90, allow_inf_nan=False)]
Longitude = Annotated[float, Field(strict=True, ge=-180, le=180, allow_inf_nan=False)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]

class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

def normalized_email(value):
    if not isinstance(value, str):
        raise ValueError("invalid email address")
    value = value.strip().casefold()
    if len(value) > 254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+", value):
        raise ValueError("invalid email address")
    local, domain = value.rsplit("@", 1)
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in local:
        raise ValueError("invalid email address")
    if any(label.startswith("-") or label.endswith("-") or len(label)>63 for label in domain.split(".")):
        raise ValueError("invalid email address")
    return value

class ProfileInput(InputModel):
    city: str
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: Budget = 500

    @field_validator("city", mode="before")
    @classmethod
    def city_is_supported(cls, value):
        return normalize_city(value)

    @field_validator("diet", mode="before")
    @classmethod
    def diet_is_supported(cls, value):
        return normalize_diet(value)

    @field_validator("allergens", mode="before")
    @classmethod
    def allergens_are_supported(cls, value):
        return normalize_allergens(value)

class SignupRequest(ProfileInput):
    email: Email
    password: SecretStr = Field(min_length=8, max_length=128)
    address: Address
    lat: Latitude | None = None
    lng: Longitude | None = None

    @field_validator("email", mode="before")
    @classmethod
    def email_is_valid(cls, value):
        value = normalized_email(value)
        if value.endswith("@eval.twiggy.invalid"):
            raise ValueError("reserved email domain")
        return value

    @model_validator(mode="after")
    def complete_coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        return self

class LoginRequest(InputModel):
    email: Email
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def email_is_valid(cls, value):
        return normalized_email(value)

class EvalTokenRequest(ProfileInput):
    # Keep exact evaluation profile contract; require diet, allergies and budget.
    diet: Diet
    allergens: list[str]
    budget: Budget

class ProfilePatch(InputModel):
    city: str | None = None
    diet: Diet | None = None
    allergens: list[str] | None = None
    budget: Budget | None = None
    address: Address | None = None
    lat: Latitude | None = None
    lng: Longitude | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_fields(cls, values):
        if isinstance(values, dict) and any(v is None for v in values.values()):
            raise ValueError("omit fields you do not want to change; null is not accepted")
        return values

    @field_validator("city", mode="before")
    @classmethod
    def city_is_supported(cls, value):
        return normalize_city(value)

    @field_validator("diet", mode="before")
    @classmethod
    def diet_is_supported(cls, value):
        return normalize_diet(value)

    @field_validator("allergens", mode="before")
    @classmethod
    def allergens_are_supported(cls, value):
        return normalize_allergens(value)

    @model_validator(mode="after")
    def complete_coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        return self

class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    address: str
    city: str
    lat: float
    lng: float
    diet: Diet
    allergens: list[str]
    budget: int
    profile_version: int
    is_eval: bool
    created_at: datetime

class AuthResponse(BaseModel):
    token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    profile: ProfileResponse

class EvalTokenResponse(BaseModel):
    token: str
