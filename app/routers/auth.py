"""Account, profile, and required evaluator-token HTTP endpoints."""
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.auth import (
    AuthPrincipal, city_coordinates, create_user_and_cart, get_current_principal,
    get_current_user, hash_password, issue_token, lock_user, utc_now,
    verify_password,
)
from app.auth_schemas import (
    AuthResponse, EvalTokenRequest, EvalTokenResponse, LoginRequest,
    ProfilePatch, ProfileResponse, SignupRequest,
)
from app.db import get_db
from app.models import User

router = APIRouter(prefix="/api")

def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"

def account_response(user: User, token: str, expires_at) -> AuthResponse:
    return AuthResponse(
        token=token, expires_at=expires_at,
        profile=ProfileResponse.model_validate(user),
    )

@router.post("/auth/signup", response_model=AuthResponse, status_code=201, tags=["auth"])
def signup(payload: SignupRequest, response: Response, db: Session = Depends(get_db)):
    no_store(response)
    if db.scalar(select(User.id).where(User.email == payload.email)) is not None:
        raise HTTPException(409, "An account with this email already exists")
    lat, lng = (
        (payload.lat, payload.lng) if payload.lat is not None
        else city_coordinates(db, payload.city)
    )
    password_hash = hash_password(payload.password.get_secret_value())
    try:
        user = create_user_and_cart(
            db, email=payload.email, password_hash=password_hash,
            address=payload.address, city=payload.city, lat=lat, lng=lng,
            diet=payload.diet, allergens=payload.allergens, budget=payload.budget,
            is_eval=False, profile_version=0,
        )
        token, expires_at = issue_token(db, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # PostgreSQL 23505 is unique_violation; check that email is the actual conflict.
        if getattr(exc.orig, "sqlstate", None) == "23505" and db.scalar(
            select(User.id).where(User.email == payload.email)
        ) is not None:
            raise HTTPException(409, "An account with this email already exists") from None
        raise
    return account_response(user, token, expires_at)

@router.post("/auth/login", response_model=AuthResponse, tags=["auth"])
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    no_store(response)
    user = db.scalar(select(User).where(User.email == payload.email))
    # Evaluator accounts cannot be logged into with a password.
    valid = verify_password(
        payload.password.get_secret_value(),
        user.password_hash if user is not None and not user.is_eval else None,
    )
    if user is None or user.is_eval or not valid:
        raise HTTPException(401, "Invalid email or password")
    token, expires_at = issue_token(db, user)
    db.commit()
    return account_response(user, token, expires_at)

@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["auth"])
def logout(
    principal: AuthPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    principal.token.revoked_at = utc_now()
    db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})

@router.get("/profile", response_model=ProfileResponse, tags=["profile"])
def get_profile(response: Response, user: User = Depends(get_current_user)):
    no_store(response)
    return ProfileResponse.model_validate(user)

@router.patch("/profile", response_model=ProfileResponse, tags=["profile"])
def update_profile(
    payload: ProfilePatch, response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    no_store(response)
    user = lock_user(db, current_user.id)
    changes = payload.model_dump(exclude_unset=True)
    # If the address or city changes, don't silently retain coordinates for the old address.
    city_changed = "city" in changes and changes["city"] != user.city
    if city_changed and "address" not in changes:
        label = "Evaluation address" if user.is_eval else "City-centre address (update for precise delivery)"
        changes["address"] = f"{label}, {changes['city']}"
    location_changed = any(
        key in changes and changes[key] != getattr(user, key)
        for key in ("city", "address")
    )
    if location_changed and "lat" not in changes:
        changes["lat"], changes["lng"] = city_coordinates(db, changes.get("city", user.city))
    changed = any(getattr(user, key) != value for key, value in changes.items())
    if changed:
        for key, value in changes.items():
            setattr(user, key, value)
        user.profile_version += 1
        # Later preview/place checks MUST compare profile_version and revalidate all items.
        # We keep a pending cart, rather than deleting food invisibly during a profile edit.
    db.commit()
    return ProfileResponse.model_validate(user)

@router.post("/eval/token", response_model=EvalTokenResponse, tags=["evaluation"])
def evaluation_token(payload: EvalTokenRequest, response: Response, db: Session = Depends(get_db)):
    no_store(response)
    lat, lng = city_coordinates(db, payload.city)
    user = create_user_and_cart(
        db,
        email=f"eval-{uuid4().hex}@eval.twiggy.invalid",
        password_hash=None,
        address=f"Evaluation address, {payload.city}",
        city=payload.city, lat=lat, lng=lng,
        diet=payload.diet, allergens=payload.allergens, budget=payload.budget,
        is_eval=True, profile_version=0,
    )
    token, _ = issue_token(db, user)
    db.commit()
    # Preserve the exact evaluator contract. No additional fields.
    return EvalTokenResponse(token=token)
