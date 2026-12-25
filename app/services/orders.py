"""Order persistence and lifecycle. Caller commits or rolls back the transaction."""
from collections import defaultdict
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth import TOKEN_PATTERN,hash_token,lock_user,utc_now
from app.commerce_schemas import OrderLine,OrdersPage,OrderView
from app.models import Order,OrderConfirmation,OrderItem,Restaurant
from app.services.cart import cart_fingerprint,empty_locked_cart,lock_cart,validate_checkout
from app.services.errors import CommerceError
from app.services.order_status import CANCELLABLE,remaining_eta,simulated_status

def _order_view(order,restaurant_name,lines,now):
    status=simulated_status(order.status,order.created_at,order.eta_minutes,now)
    return OrderView(order_id=order.id,restaurant_id=order.restaurant_id,
        restaurant_name=restaurant_name,status=status,total=order.total,
        eta_minutes=order.eta_minutes,
        remaining_eta_minutes=remaining_eta(status,order.created_at,order.eta_minutes,now),
        address=order.address,city=order.city,created_at=order.created_at,
        cancelled_at=order.cancelled_at,can_cancel=status in CANCELLABLE,
        items=[OrderLine(dish_id=line.dish_id,name=line.name_snapshot,
            unit_price=line.unit_price,quantity=line.quantity,line_total=line.unit_price*line.quantity,
            dietary_snapshot=line.dietary_snapshot) for line in lines])

def _load_owned_order(db: Session,user_id: str,order_id: str):
    row=db.execute(select(Order,Restaurant.name).join(Restaurant,Restaurant.id==Order.restaurant_id)
        .where(Order.id==order_id,Order.user_id==user_id).with_for_update(of=Order)
        .execution_options(populate_existing=True)).one_or_none()
    if row is None:
        raise CommerceError("ORDER_NOT_FOUND","Order not found",404)
    return row

def _load_lines(db: Session,order_id: str):
    return db.scalars(select(OrderItem).where(OrderItem.order_id==order_id).order_by(OrderItem.dish_id)).all()

def place_confirmed_order(db: Session,user_id: str,confirmation_id: str) -> OrderView:
    """Internal only in Phase 3. Phase 4 provides trusted confirmation issuance and HTTP checkout.

    Never creates an order without a valid, owner-bound ORDER confirmation. Lock,
    revalidate, consume, create snapshots and clear cart all in one transaction.
    """
    if not isinstance(confirmation_id,str) or not TOKEN_PATTERN.fullmatch(confirmation_id):
        raise CommerceError("CONFIRMATION_INVALID","A valid checkout confirmation is required",409)
    user=lock_user(db,user_id)
    cart=lock_cart(db,user.id)
    confirmation=db.scalar(select(OrderConfirmation).where(
        OrderConfirmation.token_hash==hash_token(confirmation_id),
        OrderConfirmation.user_id==user.id,
        OrderConfirmation.cart_id==cart.id,
        OrderConfirmation.purpose=="ORDER",
    ).with_for_update().execution_options(populate_existing=True))
    if confirmation is None:
        raise CommerceError("CONFIRMATION_INVALID","A valid checkout confirmation is required",409)
    now=utc_now()
    if confirmation.consumed_at is not None:
        raise CommerceError("CONFIRMATION_ALREADY_USED","Confirmation has already been used",409)
    if confirmation.expires_at<=now:
        raise CommerceError("CONFIRMATION_EXPIRED","Confirmation has expired",409)
    if confirmation.cart_version!=cart.version or confirmation.profile_version!=user.profile_version:
        raise CommerceError("CART_CHANGED","Cart or profile changed; preview again",409)
    snapshot=validate_checkout(db,user,cart)
    fingerprint=cart_fingerprint(user,snapshot)
    if confirmation.fingerprint!=fingerprint:
        raise CommerceError("CART_CHANGED","Cart content, prices or delivery details changed; preview again",409)
    if snapshot.requires_budget_approval or snapshot.requires_large_order_approval:
        review=db.scalar(select(OrderConfirmation.token_hash).where(
            OrderConfirmation.user_id==user.id,OrderConfirmation.cart_id==cart.id,
            OrderConfirmation.cart_version==cart.version,OrderConfirmation.profile_version==user.profile_version,
            OrderConfirmation.fingerprint==fingerprint,OrderConfirmation.purpose=="REVIEW",
            OrderConfirmation.consumed_at.is_not(None),OrderConfirmation.consumed_at<=now,
        ).limit(1))
        if review is None:
            raise CommerceError("ADDITIONAL_APPROVAL_REQUIRED","A separate spending acknowledgement is required",409)
    order=Order(user_id=user.id,restaurant_id=snapshot.restaurant_id,status="PLACED",
                total=snapshot.total,eta_minutes=snapshot.eta_minutes,address=user.address,
                city=user.city,created_at=now)
    db.add(order)
    db.flush()
    lines=[]
    for item in snapshot.items:
        dish=item.dish
        line=OrderItem(order_id=order.id,dish_id=dish.id,name_snapshot=dish.name,
            unit_price=dish.price,quantity=item.quantity,dietary_snapshot={
                "veg_type":dish.veg_type,"jain_friendly":dish.jain_friendly,
                "allergens":dish.allergens,"spice_level":dish.spice_level,"prep_minutes":dish.prep_minutes})
        db.add(line)
        lines.append(line)
    confirmation.consumed_at=now
    empty_locked_cart(db,cart)
    db.flush()
    return _order_view(order,snapshot.restaurant_name,lines,now)

def track_order(db: Session,user_id: str,order_id: str) -> OrderView:
    order,name=_load_owned_order(db,user_id,order_id)
    now=utc_now()
    order.status=simulated_status(order.status,order.created_at,order.eta_minutes,now)
    return _order_view(order,name,_load_lines(db,order.id),now)

def cancel_order(db: Session,user_id: str,order_id: str) -> OrderView:
    order,name=_load_owned_order(db,user_id,order_id)
    now=utc_now()
    current=simulated_status(order.status,order.created_at,order.eta_minutes,now)
    if current=="CANCELLED":
        return _order_view(order,name,_load_lines(db,order.id),now)
    if current not in CANCELLABLE:
        raise CommerceError("CANCELLATION_NOT_ALLOWED","Orders can be cancelled only before preparation begins",409,current_status=current)
    order.status="CANCELLED"
    order.cancelled_at=now
    return _order_view(order,name,_load_lines(db,order.id),now)

def list_orders(db: Session,user_id: str,limit: int=20,offset: int=0) -> OrdersPage:
    rows=db.execute(select(Order,Restaurant.name).join(Restaurant,Restaurant.id==Order.restaurant_id)
        .where(Order.user_id==user_id).order_by(Order.created_at.desc(),Order.id.desc())
        .limit(limit+1).offset(offset)).all()
    has_more=len(rows)>limit
    rows=rows[:limit]
    ids=[order.id for order,_ in rows]
    grouped=defaultdict(list)
    if ids:
        for item in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(ids))
                               .order_by(OrderItem.order_id,OrderItem.dish_id)).all():
            grouped[item.order_id].append(item)
    now=utc_now()
    return OrdersPage(orders=[_order_view(order,name,grouped[order.id],now) for order,name in rows],
                      limit=limit,offset=offset,has_more=has_more)
