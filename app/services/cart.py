"""Per-user cart mutations and validation. Transaction owner is the caller."""
import hashlib
import json
from sqlalchemy import delete,select
from sqlalchemy.orm import Session
from app.auth import lock_user
from app.commerce_schemas import CartConstraints,CartLine,CartMutation,CartView,CommerceIssue
from app.models import Cart,CartItem,Dish,Restaurant,User
from app.services.catalogue import dish_view,travel_for
from app.services.errors import CommerceError
from app.services.guardrails import effective_constraints,merge_constraints

def lock_cart(db: Session,user_id: str) -> Cart:
    """Call only after lock_user. Keep lock order user -> cart -> confirmation."""
    cart=db.scalar(select(Cart).where(Cart.user_id==user_id).with_for_update()
                   .execution_options(populate_existing=True))
    if cart is None:
        raise CommerceError("CART_NOT_FOUND","User cart is missing",409)
    return cart

def read_quantities(db: Session,cart: Cart) -> dict[str,int]:
    return dict(db.execute(select(CartItem.dish_id,CartItem.quantity)
                           .where(CartItem.cart_id==cart.id)).all())

def build_cart_view(db: Session,user: User,cart: Cart,quantities: dict[str,int] | None=None,
                    constraints: CartConstraints | None=None, *, lock_catalogue: bool=False) -> CartView:
    if quantities is None: quantities=read_quantities(db,cart)
    if constraints is None: constraints=CartConstraints.model_validate(cart.constraints or {})
    effective=effective_constraints(user,constraints)
    rows=[]
    if quantities:
        statement=select(Dish,Restaurant).join(Restaurant,Restaurant.id==Dish.restaurant_id).where(
            Dish.id.in_(list(quantities))).order_by(Dish.id)
        if lock_catalogue:
            # PostgreSQL FOR SHARE prevents catalogue price/availability changes before checkout commits.
            statement=statement.with_for_update(read=True,of=(Dish,Restaurant))
        rows=db.execute(statement.execution_options(populate_existing=True)).all()
    missing=set(quantities)-{dish.id for dish,_ in rows}
    if missing:
        raise CommerceError("DISH_NOT_FOUND","Dish not found",404,dish_ids=sorted(missing))
    items=[]
    issues=[]
    restaurants={}
    travels={}
    for dish,restaurant in rows:
        if restaurant.id not in travels:
            travels[restaurant.id]=travel_for(user,restaurant)
            restaurants[restaurant.id]=restaurant
        quantity=quantities[dish.id]
        view=dish_view(user,dish,restaurant,travels[restaurant.id],effective)
        issues.extend(view.issues)
        items.append(CartLine(dish=view,quantity=quantity,line_total=dish.price*quantity))
    if len(restaurants)>1:
        issues.append(CommerceIssue(code="MULTIPLE_RESTAURANTS",message="One active cart can contain dishes from only one restaurant"))
    restaurant=next(iter(restaurants.values())) if len(restaurants)==1 else None
    total=sum(item.line_total for item in items)
    eta=max((item.dish.eta_minutes for item in items),default=None) if restaurant else None
    if effective.max_total is not None and total>effective.max_total:
        issues.append(CommerceIssue(code="BUDGET_EXCEEDED",message=f"Cart total ₹{total} exceeds explicit budget ₹{effective.max_total}"))
    return CartView(cart_id=cart.id,version=cart.version,profile_version=user.profile_version,
        restaurant_id=restaurant.id if restaurant else None,restaurant_name=restaurant.name if restaurant else None,
        items=items,item_count=sum(quantities.values()),total=total,eta_minutes=eta,
        constraints=constraints,effective_constraints=effective,profile_budget=user.budget,
        requires_budget_approval=total>user.budget,requires_large_order_approval=total>2000,
        ready_for_preview=bool(items) and not issues,issues=issues)

def read_cart(db: Session,user_id: str) -> CartView:
    user=lock_user(db,user_id)
    cart=lock_cart(db,user.id)
    return build_cart_view(db,user,cart)

def _require_valid_candidate(view: CartView):
    if view.issues:
        first=view.issues[0]
        raise CommerceError(first.code,first.message,409,issues=[i.model_dump() for i in view.issues],
                            proposed_total=view.total)

def mutate_cart(db: Session,user_id: str,request: CartMutation) -> CartView:
    user=lock_user(db,user_id)
    cart=lock_cart(db,user.id)
    old=read_quantities(db,cart)
    current_constraints=CartConstraints.model_validate(cart.constraints or {})
    candidate=dict(old)
    constraints=merge_constraints(current_constraints,request.constraints)
    operation=request.operation
    dish_id=request.dish_id
    if operation=="clear":
        candidate={}
        constraints=CartConstraints()
    elif operation=="restrict":
        # Record new conversational restrictions even when an existing draft must be repaired.
        pass
    elif operation=="add":
        candidate[dish_id]=candidate.get(dish_id,0)+(request.quantity or 1)
    elif operation=="set":
        if dish_id not in candidate:
            raise CommerceError("CART_ITEM_NOT_FOUND","Cannot set quantity for a dish not in the cart",404)
        candidate[dish_id]=request.quantity
    elif operation=="remove":
        if dish_id not in candidate:
            raise CommerceError("CART_ITEM_NOT_FOUND","Dish is not in the cart",404)
        del candidate[dish_id]
    elif operation=="replace":
        replaced=request.replace_dish_id
        if replaced not in candidate:
            raise CommerceError("CART_ITEM_NOT_FOUND","Dish to replace is not in the cart",404)
        quantity=candidate.pop(replaced)
        candidate[dish_id]=candidate.get(dish_id,0)+(request.quantity or quantity)
    if any(not isinstance(v,int) or not 1<=v<=99 for v in candidate.values()):
        raise CommerceError("QUANTITY_LIMIT","Each dish quantity must be between 1 and 99",422)
    proposed=build_cart_view(db,user,cart,candidate,constraints)
    # Removing items, reducing quantity, clearing or tightening restrictions remain possible to repair
    # a cart invalidated by a new profile. Such changes never introduce new items.
    repair=operation in {"remove","clear","restrict"} or (
        operation=="set" and dish_id in old and candidate[dish_id]<old[dish_id])
    if not repair:
        _require_valid_candidate(proposed)
    # Do not clear conversational restrictions simply because the last item was removed.
    # A dedicated clear operation starts a new draft.
    if old==candidate and constraints==current_constraints:
        return proposed
    existing={row.dish_id:row for row in db.scalars(select(CartItem).where(CartItem.cart_id==cart.id)).all()}
    for did,row in existing.items():
        if did not in candidate: db.delete(row)
        elif candidate[did]!=row.quantity: row.quantity=candidate[did]
    for did,qty in candidate.items():
        if did not in existing: db.add(CartItem(cart_id=cart.id,dish_id=did,quantity=qty))
    cart.constraints=constraints.model_dump(mode="json")
    cart.version+=1
    db.flush()
    return proposed.model_copy(update={"version":cart.version})

def validate_checkout(db: Session,user: User,cart: Cart) -> CartView:
    snapshot=build_cart_view(db,user,cart,lock_catalogue=True)
    if not snapshot.items:
        raise CommerceError("EMPTY_CART","Add an eligible dish to your cart first",409)
    _require_valid_candidate(snapshot)
    return snapshot

def preview_cart(db: Session,user_id: str) -> CartView:
    """Read-only cart preview. Use preview_order for checkout confirmation issuance."""
    user=lock_user(db,user_id)
    cart=lock_cart(db,user.id)
    return validate_checkout(db,user,cart)

def cart_fingerprint(user: User,snapshot: CartView) -> str:
    """Repeatable digest of the actual priced content, location and restrictions."""
    payload={"user_id":user.id,"address":user.address,"city":user.city,
        "lat":user.lat,"lng":user.lng,"cart":snapshot.model_dump(mode="json")}
    encoded=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

def empty_locked_cart(db: Session,cart: Cart):
    """Called only as part of the same transaction that creates the order."""
    db.execute(delete(CartItem).where(CartItem.cart_id==cart.id))
    cart.constraints={}
    cart.version+=1
    db.flush()
