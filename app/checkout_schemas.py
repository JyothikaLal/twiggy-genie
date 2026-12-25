"""Checkout requests and responses for REST, MCP and Genie."""
from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints, model_validator
from app.auth_schemas import InputModel
from app.commerce_schemas import CartView

# Accept bounded opaque inputs. Actual token format, ownership, type and expiry
# are verified by the service so malformed/unknown tokens have consistent errors.
ConfirmationInput = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
ReviewReason = Literal["PROFILE_BUDGET_EXCEEDED","LARGE_ORDER"]
CheckoutStatus = Literal["ADDITIONAL_APPROVAL_REQUIRED","CONFIRMATION_REQUIRED"]

class PreviewOrderRequest(InputModel):
    review_id: ConfirmationInput | None = None
    acknowledge_review: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def review_pair(self):
        if (self.review_id is not None) != self.acknowledge_review:
            raise ValueError("review_id and acknowledge_review=true must be provided together")
        return self

class PlaceOrderRequest(InputModel):
    confirmation_id: ConfirmationInput

class CheckoutPreview(BaseModel):
    status: CheckoutStatus
    message: str
    cart: CartView
    total: int
    currency: Literal["INR"] = "INR"
    delivery_city: str
    delivery_address: str
    eta_minutes: int
    requires_additional_approval: bool
    review_reasons: list[ReviewReason] = Field(default_factory=list)
    review_acknowledged: bool = False
    review_id: str | None = None
    confirmation_id: str | None = None
    expires_at: datetime

    @model_validator(mode="after")
    def exclusive_token(self):
        if self.status=="ADDITIONAL_APPROVAL_REQUIRED":
            if not self.review_id or self.confirmation_id is not None or not self.requires_additional_approval or self.review_acknowledged or not self.review_reasons:
                raise ValueError("review challenge cannot carry a final order confirmation")
        else:
            if not self.confirmation_id or self.review_id is not None or self.requires_additional_approval:
                raise ValueError("final preview must carry only its order confirmation")
            if bool(self.review_reasons) != self.review_acknowledged:
                raise ValueError("required review must be acknowledged before final preview")
        if self.total != self.cart.total or self.eta_minutes != self.cart.eta_minutes:
            raise ValueError("preview summary must match its cart")
        return self

def review_reasons_for(cart: CartView) -> list[ReviewReason]:
    reasons: list[ReviewReason] = []
    if cart.requires_budget_approval:
        reasons.append("PROFILE_BUDGET_EXCEEDED")
    if cart.requires_large_order_approval:
        reasons.append("LARGE_ORDER")
    return reasons
