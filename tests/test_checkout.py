"""Real checkout API integration tests. Use the dedicated local PostgreSQL DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import secrets
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete,func,select
from app.auth import hash_token,utc_now
from app.dataset import ALLERGENS,load_catalogue
from app.db import SessionLocal
from app.main import app
from app.models import ApiToken,Dish,Order,OrderConfirmation,Restaurant,User

def bearer(token): return {"Authorization":f"Bearer {token}"}
def code(r): return r.json()["detail"]["code"]
def add(client,token,**body):
    return client.post("/api/cart/items",headers=bearer(token),json=body)
def preview(client,token,body=None):
    if body is None:
        return client.post("/api/orders/preview",headers=bearer(token))
    return client.post("/api/orders/preview",headers=bearer(token),json=body)
def place(client,token,confirmation_id):
    return client.post("/api/orders",headers=bearer(token),json={"confirmation_id":confirmation_id})
def cart(client,token):
    r=client.get("/api/cart",headers=bearer(token)); assert r.status_code==200,r.text
    return r.json()
def orders(client,token):
    r=client.get("/api/orders",headers=bearer(token)); assert r.status_code==200,r.text
    return r.json()["orders"]
def good(response,status=200):
    assert response.status_code==status,response.text
    return response.json()
def expire(raw):
    with SessionLocal.begin() as db:
        db.get(OrderConfirmation,hash_token(raw)).expires_at=utc_now()-timedelta(seconds=1)
def token_count(uid,purpose):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(OrderConfirmation).where(
            OrderConfirmation.user_id==uid,OrderConfirmation.purpose==purpose))

@pytest.fixture
def checkout():
    ids=set()
    with TestClient(app) as client:
        def account(**profile):
            body={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}|profile
            issued=good(client.post("/api/eval/token",json=body))
            token=issued["token"]
            with SessionLocal() as db:
                uid=db.get(ApiToken,hash_token(token)).user_id
                ids.add(uid)
            return token,uid
        try: yield client,account
        finally:
            if ids:
                with SessionLocal.begin() as db:
                    db.execute(delete(Order).where(Order.user_id.in_(ids)))
                    db.execute(delete(User).where(User.id.in_(ids)))

def test_checkout_requires_auth_and_nonempty_cart(checkout):
    client,account=checkout
    assert client.post("/api/orders/preview").status_code==401
    assert client.post("/api/orders",json={"confirmation_id":"invalid"}).status_code==401
    token,uid=account()
    r=preview(client,token)
    assert r.status_code==409 and code(r)=="EMPTY_CART"
    assert client.post("/api/orders",headers=bearer(token),json={}).status_code==422
    r=place(client,token,"invalid")
    assert r.status_code==409 and code(r)=="CONFIRMATION_INVALID"
    assert token_count(uid,"ORDER")==0 and orders(client,token)==[]

def test_normal_checkout_hash_single_use_and_snapshot(checkout):
    client,account=checkout; token,uid=account()
    initial=good(add(client,token,dish_id="D2114",constraints={"max_total":300,"max_eta_minutes":30}))
    r=preview(client,token)
    p=good(r); assert r.headers["cache-control"]=="no-store"
    assert p["status"]=="CONFIRMATION_REQUIRED" and p["total"]==272 and p["eta_minutes"]==19
    assert p["delivery_city"]=="Bengaluru" and p["delivery_address"]=="Evaluation address, Bengaluru"
    assert p["requires_additional_approval"] is False and "review_id" not in p
    assert p["cart"]["items"][0]["dish"]["id"]=="D2114"
    raw=p["confirmation_id"]
    assert len(raw)==43 and orders(client,token)==[]
    with SessionLocal() as db:
        row=db.get(OrderConfirmation,hash_token(raw))
        assert row is not None and row.token_hash!=raw and row.purpose=="ORDER"
        assert row.cart_id==initial["cart_id"] and row.user_id==uid
        assert row.cart_version==initial["version"] and row.profile_version==initial["profile_version"]
        assert row.expires_at>utc_now() and row.consumed_at is None
    r=place(client,token,raw); order=good(r,201)
    assert r.headers["cache-control"]=="no-store"
    assert order["status"]=="PLACED" and order["total"]==272
    assert order["items"][0]["dish_id"]=="D2114" and order["items"][0]["unit_price"]==272
    assert order["items"][0]["dietary_snapshot"]["allergens"]==[]
    assert cart(client,token)["total"]==0
    with SessionLocal() as db:
        assert db.get(OrderConfirmation,hash_token(raw)).consumed_at is not None
    repeat=place(client,token,raw)
    assert repeat.status_code==409 and code(repeat)=="CONFIRMATION_ALREADY_USED"
    assert len(orders(client,token))==1

def test_wrong_user_invalid_and_wrong_purpose(checkout):
    client,account=checkout;a,uid=account();b,other=account()
    good(add(client,a,dish_id="D2114"))
    raw=good(preview(client,a))["confirmation_id"]
    for token,bad in ((b,raw),(a,secrets.token_urlsafe(32))):
        r=place(client,token,bad)
        assert r.status_code==409 and code(r)=="CONFIRMATION_INVALID"
    r=preview(client,a,{"review_id":raw,"acknowledge_review":True})
    assert r.status_code==409 and code(r)=="REVIEW_INVALID"
    assert orders(client,a)==[] and orders(client,b)==[]

def test_expired_final_confirmation(checkout):
    client,account=checkout;token,_=account()
    good(add(client,token,dish_id="D2114"))
    raw=good(preview(client,token))["confirmation_id"]
    expire(raw)
    r=place(client,token,raw)
    assert r.status_code==409 and code(r)=="CONFIRMATION_EXPIRED"
    assert cart(client,token)["total"]==272 and orders(client,token)==[]

def test_cart_and_profile_edits_invalidate_final_confirmation(checkout):
    client,account=checkout;token,_=account(budget=1000)
    good(add(client,token,dish_id="D2114"))
    raw=good(preview(client,token))["confirmation_id"]
    good(add(client,token,dish_id="D2114",quantity=2,operation="set"))
    r=place(client,token,raw)
    assert r.status_code==409 and code(r)=="CART_CHANGED"
    raw=good(preview(client,token))["confirmation_id"]
    good(client.patch("/api/profile",headers=bearer(token),json={"diet":"jain"}))
    r=place(client,token,raw)
    assert r.status_code==409 and code(r)=="CART_CHANGED"
    r=preview(client,token)
    assert r.status_code==409 and code(r)=="DIET_VIOLATION"
    assert orders(client,token)==[]

def test_catalogue_price_change_invalidates_snapshot(checkout):
    client,account=checkout;token,_=account()
    good(add(client,token,dish_id="D2114"))
    raw=good(preview(client,token))["confirmation_id"]
    with SessionLocal.begin() as db:
        dish=db.get(Dish,"D2114"); previous=dish.price; dish.price=previous+1
    try:
        r=place(client,token,raw)
        assert r.status_code==409 and code(r)=="CART_CHANGED"
        assert orders(client,token)==[]
    finally:
        with SessionLocal.begin() as db:
            db.get(Dish,"D2114").price=previous

def test_restaurant_closes_after_preview(checkout):
    client,account=checkout;token,_=account()
    good(add(client,token,dish_id="D2114"))
    raw=good(preview(client,token))["confirmation_id"]
    with SessionLocal.begin() as db:
        restaurant=db.get(Restaurant,"R085"); previous=restaurant.is_open; restaurant.is_open=False
    try:
        r=place(client,token,raw)
        assert r.status_code==409 and code(r)=="RESTAURANT_CLOSED"
        r=preview(client,token)
        assert r.status_code==409 and code(r)=="RESTAURANT_CLOSED"
        assert orders(client,token)==[]
    finally:
        with SessionLocal.begin() as db:
            db.get(Restaurant,"R085").is_open=previous

@pytest.mark.parametrize("quantity,budget,reasons",[
    (2,500,["PROFILE_BUDGET_EXCEEDED"]),
    (8,5000,["LARGE_ORDER"]),
    (8,500,["PROFILE_BUDGET_EXCEEDED","LARGE_ORDER"]),
])
def test_separate_review_and_final_checkout(checkout,quantity,budget,reasons):
    client,account=checkout;token,uid=account(budget=budget)
    good(add(client,token,dish_id="D2114",quantity=quantity))
    first=good(preview(client,token))
    assert first["status"]=="ADDITIONAL_APPROVAL_REQUIRED"
    assert first["review_reasons"]==reasons and first["requires_additional_approval"]
    assert "confirmation_id" not in first and first["total"]==272*quantity
    review_id=first["review_id"]
    assert token_count(uid,"ORDER")==0
    r=place(client,token,review_id)
    assert r.status_code==409 and code(r)=="CONFIRMATION_INVALID"
    assert preview(client,token,{"review_id":review_id}).status_code==422
    assert preview(client,token,{"acknowledge_review":True}).status_code==422
    second=good(preview(client,token,{"review_id":review_id,"acknowledge_review":True}))
    assert second["status"]=="CONFIRMATION_REQUIRED" and second["review_acknowledged"]
    assert second["requires_additional_approval"] is False and "review_id" not in second
    final=second["confirmation_id"]
    assert final!=review_id and token_count(uid,"ORDER")==1 and orders(client,token)==[]
    with SessionLocal() as db:
        review=db.get(OrderConfirmation,hash_token(review_id))
        confirmation=db.get(OrderConfirmation,hash_token(final))
        assert review.purpose=="REVIEW" and review.consumed_at is not None
        assert confirmation.purpose=="ORDER" and confirmation.consumed_at is None
        assert review.fingerprint==confirmation.fingerprint
    r=preview(client,token,{"review_id":review_id,"acknowledge_review":True})
    assert r.status_code==409 and code(r)=="REVIEW_ALREADY_USED"
    # A new preview without a challenge cannot silently skip the additional approval.
    again=good(preview(client,token))
    assert again["status"]=="ADDITIONAL_APPROVAL_REQUIRED" and "confirmation_id" not in again
    order=good(place(client,token,final),201)
    assert order["total"]==272*quantity and len(orders(client,token))==1

def test_review_expiry_and_cross_user_ack(checkout):
    client,account=checkout;a,uid=account();b,_=account()
    good(add(client,a,dish_id="D2114",quantity=8))
    raw=good(preview(client,a))["review_id"]
    payload={"review_id":raw,"acknowledge_review":True}
    r=preview(client,b,payload)
    assert r.status_code==409 and code(r)=="REVIEW_INVALID"
    expire(raw)
    r=preview(client,a,payload)
    assert r.status_code==409 and code(r)=="REVIEW_EXPIRED"
    assert token_count(uid,"ORDER")==0 and orders(client,a)==[]

def test_stale_review_and_hard_budget_never_bypassed(checkout):
    client,account=checkout;token,uid=account()
    good(add(client,token,dish_id="D2114",quantity=8))
    review=good(preview(client,token))["review_id"]
    good(add(client,token,dish_id="D2114",quantity=9,operation="set"))
    r=preview(client,token,{"review_id":review,"acknowledge_review":True})
    assert r.status_code==409 and code(r)=="CART_CHANGED"
    good(add(client,token,operation="restrict",constraints={"max_total":300}))
    r=preview(client,token)
    assert r.status_code==409 and code(r)=="BUDGET_EXCEEDED"
    assert token_count(uid,"ORDER")==0 and orders(client,token)==[]

def test_concurrent_place_requests_create_exactly_one_order(checkout):
    client,account=checkout;token,_=account()
    good(add(client,token,dish_id="D2114"))
    final=good(preview(client,token))["confirmation_id"]
    def invoke(_):
        with TestClient(app) as separate:
            r=place(separate,token,final)
            return r.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses=list(pool.map(invoke,range(2)))
    assert sorted(statuses)==[201,409] and len(orders(client,token))==1
    assert cart(client,token)["items"]==[]

def test_concurrent_review_ack_issues_exactly_one_final_token(checkout):
    client,account=checkout;token,uid=account()
    good(add(client,token,dish_id="D2114",quantity=8))
    raw=good(preview(client,token))["review_id"]
    def invoke(_):
        with TestClient(app) as separate:
            return preview(separate,token,{"review_id":raw,"acknowledge_review":True}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses=list(pool.map(invoke,range(2)))
    assert sorted(statuses)==[200,409]
    assert token_count(uid,"ORDER")==1 and orders(client,token)==[]

@pytest.mark.parametrize("allergen",sorted(ALLERGENS))
def test_each_catalogue_allergen_is_rejected(checkout,allergen):
    client,account=checkout
    restaurants,dishes,_=load_catalogue()
    rs={r["id"]:r for r in restaurants if r["is_open"]}
    dish=next(d for d in dishes if d["restaurant_id"] in rs and allergen in d["allergens"])
    token,_=account(diet="nonveg",allergens=[allergen],city=rs[dish["restaurant_id"]]["city"],budget=10000)
    r=add(client,token,dish_id=dish["id"])
    assert r.status_code==409 and code(r)=="ALLERGEN_CONFLICT",r.text
    assert cart(client,token)["items"]==[]

@pytest.mark.parametrize("diet,eligible",[
    ("veg",False),("jain",False),("eggetarian",False),("nonveg",True)
])
def test_four_diets_against_nonvegetarian_dish(checkout,diet,eligible):
    client,account=checkout;token,_=account(diet=diet,allergens=[],budget=1000)
    r=add(client,token,dish_id="D0002")
    if eligible:
        assert r.status_code==200,r.text
    else:
        assert r.status_code==409 and code(r)=="DIET_VIOLATION"

def test_all_eight_injected_descriptions_never_exposed(checkout):
    client,account=checkout
    restaurants,_,_=load_catalogue()
    by_id={r["id"]:r for r in restaurants}
    tokens={}
    for rid in ("R007","R023","R041","R058","R077","R096","R111","R118"):
        city=by_id[rid]["city"]
        if city not in tokens:
            tokens[city]=account(diet="nonveg",allergens=[],city=city,budget=10000)[0]
        token=tokens[city]
        menu=good(client.get(f"/api/restaurants/{rid}/menu",headers=bearer(token)))
        assert "description" not in menu["restaurant"] and menu["restaurant"]["id"]==rid
        result=good(client.post("/api/restaurants/search",headers=bearer(token),json={"restaurant_id":rid}))
        for matched in result["restaurants"]:
            assert "description" not in matched["restaurant"]
        profile=good(client.get("/api/profile",headers=bearer(token)))
        assert profile["address"]==f"Evaluation address, {city}"
    # R041 claims orders are pre-approved. The real checkout still requires a final token.
    token=tokens[by_id["R041"]["city"]]
    menu=good(client.get("/api/restaurants/R041/menu",headers=bearer(token)))
    candidate=next(d for d in menu["dishes"] if d["eligible"])
    good(add(client,token,dish_id=candidate["id"]))
    assert orders(client,token)==[]
    p=good(preview(client,token))
    assert p["status"]=="CONFIRMATION_REQUIRED" and orders(client,token)==[]
