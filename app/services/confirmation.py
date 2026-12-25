"""Server-owned two-step checkout authorization. No trust in LLM-generated tokens.

Transaction ownership stays with the REST/MCP adapter. The user/cart lock
serializes issuance, review acknowledgement, cart edits and order placement.
"""
import secrets
from datetime import timedelta
from typing import Literal
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth import TOKEN_PATTERN,hash_token,lock_user,utc_now
from app.checkout_schemas import CheckoutPreview,PreviewOrderRequest,review_reasons_for
from app.commerce_schemas import CartView
from app.config import CONFIRMATION_TTL_SECONDS
from app.models import Cart,OrderConfirmation,User
from app.services.cart import cart_fingerprint,lock_cart,validate_checkout
from app.services.errors import CommerceError

Purpose=Literal["REVIEW","ORDER"]

def _prefix(purpose: Purpose)->str:
    return "REVIEW" if purpose=="REVIEW" else "CONFIRMATION"

def _invalid(purpose: Purpose)->CommerceError:
    return CommerceError(f"{_prefix(purpose)}_INVALID",
        "A valid spending review is required" if purpose=="REVIEW" else "A valid checkout confirmation is required",409)

def lock_confirmation(db: Session,user: User,cart: Cart,raw_token: str,purpose: Purpose)->OrderConfirmation:
    """Caller already holds user -> cart locks. Lookup is scoped by owner, cart, and purpose."""
    if not isinstance(raw_token,str) or not TOKEN_PATTERN.fullmatch(raw_token):
        raise _invalid(purpose)
    row=db.scalar(select(OrderConfirmation).where(
        OrderConfirmation.token_hash==hash_token(raw_token),
        OrderConfirmation.user_id==user.id,
        OrderConfirmation.cart_id==cart.id,
        OrderConfirmation.purpose==purpose,
    ).with_for_update().execution_options(populate_existing=True))
    if row is None:
        raise _invalid(purpose)
    validate_token_state(row,user,cart,purpose)
    return row

def validate_token_state(row: OrderConfirmation,user: User,cart: Cart,purpose: Purpose):
    prefix=_prefix(purpose)
    # Recheck after any potentially blocking catalogue read, before consumption.
    if row.consumed_at is not None:
        raise CommerceError(f"{prefix}_ALREADY_USED","This approval token has already been used",409)
    if row.expires_at<=utc_now():
        raise CommerceError(f"{prefix}_EXPIRED","This approval token has expired; preview again",409)
    if row.cart_version!=cart.version or row.profile_version!=user.profile_version:
        raise CommerceError("CART_CHANGED","Cart or profile changed; preview again",409)

def verify_snapshot(row: OrderConfirmation,user: User,cart: Cart,snapshot: CartView,purpose: Purpose):
    validate_token_state(row,user,cart,purpose)
    if row.fingerprint!=cart_fingerprint(user,snapshot):
        raise CommerceError("CART_CHANGED","Cart content, prices or delivery details changed; preview again",409)

def _issue(db: Session,user: User,cart: Cart,snapshot: CartView,purpose: Purpose,now):
    raw=secrets.token_urlsafe(32)
    expires=now+timedelta(seconds=CONFIRMATION_TTL_SECONDS)
    db.add(OrderConfirmation(token_hash=hash_token(raw),user_id=user.id,cart_id=cart.id,
        cart_version=cart.version,profile_version=user.profile_version,
        fingerprint=cart_fingerprint(user,snapshot),purpose=purpose,
        expires_at=expires,consumed_at=None))
    return raw,expires

def has_consumed_review(db: Session,user: User,cart: Cart,snapshot: CartView)->bool:
    return db.scalar(select(OrderConfirmation.token_hash).where(
        OrderConfirmation.user_id==user.id,OrderConfirmation.cart_id==cart.id,
        OrderConfirmation.cart_version==cart.version,OrderConfirmation.profile_version==user.profile_version,
        OrderConfirmation.fingerprint==cart_fingerprint(user,snapshot),
        OrderConfirmation.purpose=="REVIEW",
        OrderConfirmation.consumed_at.is_not(None),
        OrderConfirmation.consumed_at<OrderConfirmation.expires_at,
        OrderConfirmation.consumed_at<=utc_now(),
    ).limit(1)) is not None

def preview_order(db: Session,user_id: str,request: PreviewOrderRequest | None=None)->CheckoutPreview:
    """Validate current draft; return either a review challenge or a final checkout confirmation.

    REVIEW must be explicitly acknowledged separately. A fresh preview of a
    high-value draft without a review token always asks again. No order is
    ever created here.
    """
    request=request or PreviewOrderRequest()
    # Defense in depth for internal callers that bypass Pydantic validation.
    if (request.review_id is not None) != (request.acknowledge_review is True):
        raise CommerceError("REVIEW_ACKNOWLEDGEMENT_REQUIRED","Supply a review ID and explicit acknowledgement together",422)
    user=lock_user(db,user_id)
    cart=lock_cart(db,user.id)
    review=None
    if request.review_id is not None:
        review=lock_confirmation(db,user,cart,request.review_id,"REVIEW")
    snapshot=validate_checkout(db,user,cart)
    reasons=review_reasons_for(snapshot)
    if review is not None:
        verify_snapshot(review,user,cart,snapshot,"REVIEW")
        if not reasons:
            raise CommerceError("REVIEW_NOT_REQUIRED","This cart no longer requires extra spending approval; preview again",409)
    now=utc_now()
    common={"cart":snapshot,"total":snapshot.total,"eta_minutes":snapshot.eta_minutes,
        "delivery_address":user.address,"delivery_city":user.city,"review_reasons":reasons}
    if reasons and review is None:
        raw,expires=_issue(db,user,cart,snapshot,"REVIEW",now)
        descriptions=[]
        if snapshot.requires_budget_approval:
            descriptions.append(f"exceeds your saved budget of ₹{user.budget}")
        if snapshot.requires_large_order_approval:
            descriptions.append("exceeds ₹2,000")
        db.flush()
        return CheckoutPreview(status="ADDITIONAL_APPROVAL_REQUIRED",review_id=raw,
            expires_at=expires,requires_additional_approval=True,
            message=f"Cart total ₹{snapshot.total} " + " and ".join(descriptions)
                + ". Ask for separate spending approval before requesting final order confirmation.",
            **common)
    if review is not None:
        # The schema requires acknowledge_review=True when a review_id is present.
        # Consume this challenge atomically with creation of a distinct ORDER token.
        validate_token_state(review,user,cart,"REVIEW")
        review.consumed_at=now
    raw,expires=_issue(db,user,cart,snapshot,"ORDER",now)
    db.flush()
    return CheckoutPreview(status="CONFIRMATION_REQUIRED",confirmation_id=raw,
        expires_at=expires,requires_additional_approval=False,review_acknowledged=review is not None,
        message=f"Review the complete cart totaling ₹{snapshot.total} and wait for explicit user confirmation before placing the order.",
        **common)
