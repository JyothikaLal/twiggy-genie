"""Transport-independent typed dispatcher. The caller supplies a trusted principal ID.

Never expose user_id as part of a tool's input schema. Each invocation gets a
fresh database session and commits only after output validation.
"""
from pydantic import ValidationError
from sqlalchemy.orm import Session
from app.commerce_schemas import MenuFilters
from app.db import SessionLocal
from app.models import User
from app.services.cart import mutate_cart, read_cart
from app.services.catalogue import get_menu, search_restaurants
from app.services.confirmation import preview_order
from app.services.errors import CommerceError
from app.services.orders import cancel_order, place_confirmed_order, track_order
from app.tool_contracts import TOOLS_BY_NAME

def _validate_arguments(name: str, arguments: dict):
    spec = TOOLS_BY_NAME.get(name)
    if spec is None:
        raise CommerceError("UNKNOWN_TOOL", "Unknown Twiggy tool", 404)
    if not isinstance(arguments, dict):
        raise CommerceError("INVALID_ARGUMENTS", "Tool arguments must be a JSON object", 422)
    try:
        return spec.input_model.model_validate(arguments, strict=True)
    except ValidationError:
        # Never include raw caller input or secret values in errors or logs.
        raise CommerceError("INVALID_ARGUMENTS",
            "Arguments do not match the tool schema or operation requirements", 422) from None

def _invoke(db: Session, user: User, name: str, body):
    if name == "search_restaurants":
        return search_restaurants(db, user, body)
    if name == "get_menu":
        filters = MenuFilters.model_validate(body.model_dump(exclude={"restaurant_id"}))
        return get_menu(db, user, body.restaurant_id, filters)
    if name == "add_to_cart":
        return mutate_cart(db, user.id, body)
    if name == "view_cart":
        return read_cart(db, user.id)
    if name == "preview_order":
        return preview_order(db, user.id, body)
    if name == "place_order":
        return place_confirmed_order(db, user.id, body.confirmation_id)
    if name == "track_order":
        return track_order(db, user.id, body.order_id)
    if name == "cancel_order":
        return cancel_order(db, user.id, body.order_id)
    raise CommerceError("UNKNOWN_TOOL", "Unknown Twiggy tool", 404)

def execute_tool(user_id: str, name: str, arguments: dict) -> dict:
    """Execute one approved tool with server-resolved identity; rollback on any error."""
    body = _validate_arguments(name, arguments)
    with SessionLocal.begin() as db:
        user = db.get(User, user_id)
        if user is None:
            raise CommerceError("AUTH_REQUIRED", "Authenticated user is unavailable", 401)
        result = _invoke(db, user, name, body)
        typed = TOOLS_BY_NAME[name].output_model.model_validate(result.model_dump(mode="python"))
        # Preserve required nullable fields elsewhere (important for MCP outputSchema),
        # but don't expose a null review/confirmation ID when that token was not issued.
        ignored = set()
        if name == "preview_order":
            if typed.review_id is None:
                ignored.add("review_id")
            if typed.confirmation_id is None:
                ignored.add("confirmation_id")
        return typed.model_dump(mode="json", exclude=ignored)
