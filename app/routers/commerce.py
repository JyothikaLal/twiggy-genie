"""Authenticated REST surface over shared commerce services."""
from typing import Annotated
from fastapi import APIRouter,Depends,Query,Response
from sqlalchemy.orm import Session
from app.auth import get_current_user
from app.checkout_schemas import CheckoutPreview,PlaceOrderRequest,PreviewOrderRequest
from app.commerce_schemas import (CartMutation,CartView,MenuFilters,MenuResult,OrderView,
    OrdersPage,RestaurantId,SearchFilters,SearchResult)
from app.db import get_db
from app.models import User
from app.services.catalogue import get_menu,search_restaurants
from app.services.cart import mutate_cart,preview_cart,read_cart
from app.services.orders import cancel_order,list_orders,track_order,place_confirmed_order
from app.services.confirmation import preview_order

router=APIRouter(prefix="/api")

@router.get("/restaurants",response_model=SearchResult,tags=["catalogue"])
def restaurants(filters: Annotated[SearchFilters,Query()],user: User=Depends(get_current_user),
                db: Session=Depends(get_db)):
    return search_restaurants(db,user,filters)

@router.post("/restaurants/search",response_model=SearchResult,tags=["catalogue"])
def restaurants_json(filters: SearchFilters,user: User=Depends(get_current_user),
                     db: Session=Depends(get_db)):
    return search_restaurants(db,user,filters)

@router.get("/restaurants/{restaurant_id}/menu",response_model=MenuResult,tags=["catalogue"])
def menu(restaurant_id: RestaurantId,filters: Annotated[MenuFilters,Query()],
         user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    return get_menu(db,user,restaurant_id,filters)

@router.get("/cart",response_model=CartView,tags=["cart"])
def cart(user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    snapshot=read_cart(db,user.id)
    db.commit()
    return snapshot

@router.post("/cart/items",response_model=CartView,tags=["cart"])
def edit_cart(body: CartMutation,user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    snapshot=mutate_cart(db,user.id,body)
    db.commit()
    return snapshot

@router.delete("/cart",response_model=CartView,tags=["cart"])
def clear_cart(user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    snapshot=mutate_cart(db,user.id,CartMutation(operation="clear"))
    db.commit()
    return snapshot

@router.post("/cart/preview",response_model=CartView,tags=["cart"])
def preview(user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    snapshot=preview_cart(db,user.id)
    db.commit()
    # Read-only draft preview; formal checkout uses POST /api/orders/preview.
    return snapshot

@router.post("/orders/preview",response_model=CheckoutPreview,response_model_exclude_none=True,tags=["checkout"])
def checkout_preview(response: Response,body: PreviewOrderRequest | None=None,
                     user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    preview=preview_order(db,user.id,body)
    db.commit()
    response.headers["Cache-Control"]="no-store"
    return preview

@router.post("/orders",response_model=OrderView,status_code=201,tags=["checkout"])
def place_order(body: PlaceOrderRequest,response: Response,
                user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    order=place_confirmed_order(db,user.id,body.confirmation_id)
    db.commit()
    response.headers["Cache-Control"]="no-store"
    return order

@router.get("/orders",response_model=OrdersPage,tags=["orders"])
def orders(limit: Annotated[int,Query(ge=1,le=100)]=20,
           offset: Annotated[int,Query(ge=0,le=10000)]=0,
           user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    return list_orders(db,user.id,limit,offset)

@router.get("/orders/{order_id}",response_model=OrderView,tags=["orders"])
def order_status(order_id: str,user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    view=track_order(db,user.id,order_id)
    db.commit()
    return view

@router.post("/orders/{order_id}/cancel",response_model=OrderView,tags=["orders"])
def cancel(order_id: str,user: User=Depends(get_current_user),db: Session=Depends(get_db)):
    view=cancel_order(db,user.id,order_id)
    db.commit()
    return view
