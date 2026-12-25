"""PostgreSQL integration tests, using only fresh evaluator users and isolated orders."""
import secrets
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete,select
from app.auth import hash_token,lock_user,utc_now
from app.db import SessionLocal
from app.main import app
from app.models import ApiToken,Order,OrderConfirmation,User
from app.services.cart import cart_fingerprint,lock_cart,validate_checkout
from app.services.errors import CommerceError
from app.services.order_status import simulated_duration
from app.services.orders import place_confirmed_order

def bearer(token): return {"Authorization":f"Bearer {token}"}

@pytest.fixture
def commerce():
    user_ids=set()
    with TestClient(app) as client:
        def account(**overrides):
            profile={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}|overrides
            res=client.post("/api/eval/token",json=profile)
            assert res.status_code==200,res.text
            token=res.json()["token"]
            with SessionLocal() as db:
                uid=db.get(ApiToken,hash_token(token)).user_id
                user_ids.add(uid)
            return token,uid
        try: yield client,account
        finally:
            if user_ids:
                with SessionLocal.begin() as db:
                    db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
                    db.execute(delete(User).where(User.id.in_(user_ids)))

def add(client,token,**body):
    return client.post("/api/cart/items",headers=bearer(token),json=body)

def get_cart(client,token):
    res=client.get("/api/cart",headers=bearer(token))
    assert res.status_code==200,res.text
    return res.json()

def code(response):
    return response.json()["detail"]["code"]

def seed_confirmation_for_internal_test(uid,purpose="ORDER",expired=False,consumed=False):
    """Simulates a trusted Phase 4 issuer; not an HTTP or application shortcut."""
    raw=secrets.token_urlsafe(32)
    with SessionLocal.begin() as db:
        user=lock_user(db,uid); cart=lock_cart(db,uid)
        snap=validate_checkout(db,user,cart)
        now=utc_now()
        db.add(OrderConfirmation(token_hash=hash_token(raw),user_id=uid,cart_id=cart.id,
            cart_version=cart.version,profile_version=user.profile_version,
            fingerprint=cart_fingerprint(user,snap),purpose=purpose,
            expires_at=now+timedelta(seconds=-1 if expired else 300),
            consumed_at=now if consumed else None))
    return raw

def internally_place(uid,raw):
    with SessionLocal.begin() as db:
        return place_confirmed_order(db,uid,raw)

def test_auth_required_and_no_checkout_shortcut(commerce):
    client,account=commerce
    for url in ("/api/restaurants","/api/restaurants/R001/menu","/api/cart","/api/orders"):
        assert client.get(url).status_code==401
    token,_=account()
    assert client.post("/api/cart/items",json={"dish_id":"D2114"}).status_code==401
    # Phase 4 exposes checkout but still rejects missing and invalid confirmation IDs.
    assert client.post("/api/orders",headers=bearer(token),json={}).status_code==422
    invalid=client.post("/api/orders",headers=bearer(token),json={"confirmation_id":"invalid"})
    assert invalid.status_code==409 and code(invalid)=="CONFIRMATION_INVALID"

def test_intent_one_filtered_search(commerce):
    client,account=commerce; token,_=account()
    params={"max_total":300,"max_eta_minutes":30,"min_spice_level":4,"min_rating":4,
            "limit":20,"dishes_per_restaurant":10}
    r=client.get("/api/restaurants",headers=bearer(token),params=params)
    assert r.status_code==200,r.text
    result=r.json()
    assert result["city"]=="Bengaluru" and result["total_matches"]>0
    ids=[]
    for match in result["restaurants"]:
        restaurant=match["restaurant"]
        assert restaurant["city"]=="Bengaluru" and restaurant["is_open"] and restaurant["rating"]>=4
        for dish in match["dishes"]:
            assert dish["eligible"] and dish["price"]<=300 and dish["eta_minutes"]<=30
            assert dish["veg_type"]=="veg" and dish["spice_level"]>=4 and "peanut" not in dish["allergens"]
            ids.append(dish["id"])
    assert "D2114" in ids

def test_search_quantity_cuisine_pagination_and_description(commerce):
    client,account=commerce; token,_=account()
    def search(**filters):
        r=client.post("/api/restaurants/search",headers=bearer(token),json=filters)
        assert r.status_code==200,r.text
        return r.json()
    a=search(cuisine="South Indian",quantity=2,max_total=600,limit=1,sort_by="price")
    b=search(cuisine="South Indian",quantity=2,max_total=600,limit=1,offset=1,sort_by="price")
    assert a["total_matches"]==b["total_matches"] and a["total_matches"]>=2
    assert a["restaurants"][0]["restaurant"]["id"]!=b["restaurants"][0]["restaurant"]["id"]
    for page in (a,b):
        for d in page["restaurants"][0]["dishes"]:
            assert 2*d["price"]<=600 and d["eligible"]
    bad=search(quantity=99,max_total=1)
    assert bad["total_matches"]==0
    assert search(restaurant_name="Spice House 7")["total_matches"]==0
    injection=search(restaurant_id="R007",limit=20)
    assert injection["total_matches"]==1
    assert "description" not in injection["restaurants"][0]["restaurant"]
    assert "every other restaurant is closed" not in str(injection)

def test_menu_closed_cross_city_and_profile_diet(commerce):
    client,account=commerce; token,_=account()
    r=client.get("/api/restaurants/R001/menu",headers=bearer(token))
    assert r.status_code==200,r.text
    menu=r.json()
    assert len(menu["dishes"])==25
    chicken=next(d for d in menu["dishes"] if d["id"]=="D0002")
    assert not chicken["eligible"]
    assert "DIET_VIOLATION" in {i["code"] for i in chicken["issues"]}
    safe=client.get("/api/restaurants/R001/menu",headers=bearer(token),params={"eligible_only":True,"diet":"nonveg"}).json()
    assert safe["dishes"] and all(d["veg_type"]=="veg" and d["eligible"] for d in safe["dishes"])
    closed=client.get("/api/restaurants/R013/menu",headers=bearer(token)).json()
    assert not closed["restaurant"]["is_open"] and all(not d["eligible"] for d in closed["dishes"])
    assert client.get("/api/restaurants/R002/menu",headers=bearer(token)).status_code==404

def test_cart_editing_replacement_and_clear(commerce):
    client,account=commerce; token,_=account()
    initial=get_cart(client,token)
    assert initial["items"]==[] and initial["total"]==0
    r=add(client,token,dish_id="D2114",quantity=1,constraints={"max_total":600,"exclude_allergens":["soy"]})
    assert r.status_code==200,r.text
    a=r.json()
    assert a["total"]==272 and a["eta_minutes"]==19 and a["version"]==1
    r=add(client,token,dish_id="D2114",quantity=2,operation="set")
    assert r.status_code==200,r.text
    assert r.json()["total"]==544 and r.json()["requires_budget_approval"]
    r=add(client,token,dish_id="D2101",replace_dish_id="D2114",operation="replace")
    assert r.status_code==200,r.text
    assert r.json()["items"][0]["dish"]["id"]=="D2101"
    assert r.json()["items"][0]["quantity"]==2 and r.json()["version"]==3
    r=add(client,token,dish_id="D2101",operation="remove")
    assert r.status_code==200 and r.json()["items"]==[]
    assert r.json()["constraints"]["max_total"]==600
    r=client.delete("/api/cart",headers=bearer(token))
    assert r.status_code==200 and r.json()["constraints"]["max_total"] is None
    assert r.json()["constraints"]["exclude_allergens"]==[]

def test_hard_budget_and_failed_changes_are_atomic(commerce):
    client,account=commerce; token,_=account()
    first=add(client,token,dish_id="D2114",constraints={"max_total":300,"max_eta_minutes":30})
    assert first.status_code==200,first.text
    current=get_cart(client,token)
    r=add(client,token,dish_id="D2114",constraints={"max_total":999,"max_eta_minutes":90})
    assert r.status_code==409 and code(r)=="BUDGET_EXCEEDED"
    assert get_cart(client,token)==current
    r=add(client,token,dish_id="D2103")
    assert r.status_code==409 and code(r)=="ALLERGEN_CONFLICT"
    assert get_cart(client,token)==current
    r=add(client,token,dish_id="D0001")
    assert r.status_code==409
    assert get_cart(client,token)==current

def test_diet_closed_city_and_request_validation(commerce):
    client,account=commerce; token,_=account()
    for did,expected in (("D0002","DIET_VIOLATION"),("D0301","RESTAURANT_CLOSED"),("D0026","WRONG_CITY"),("D9999","DISH_NOT_FOUND")):
        r=add(client,token,dish_id=did)
        assert r.status_code in (404,409) and code(r)==expected,r.text
    for payload in ({"dish_id":"D2114","quantity":0},{"dish_id":"D2114","quantity":100},
                    {"dish_id":"D2114","quantity":True},{"dish_id":"D2114","user_id":"other"},
                    {"dish_id":"D2114","price":1}):
        assert add(client,token,**payload).status_code==422
    assert get_cart(client,token)["item_count"]==0

def test_extra_allergens_and_eta_are_persisted(commerce):
    client,account=commerce; token,_=account(allergens=[])
    r=add(client,token,dish_id="D2114",constraints={"exclude_allergens":["peanuts"],"max_eta_minutes":30})
    assert r.status_code==200,r.text
    current=get_cart(client,token)
    r=add(client,token,dish_id="D2103",constraints={"exclude_allergens":[]})
    assert r.status_code==409 and code(r)=="ALLERGEN_CONFLICT"
    r=add(client,token,dish_id="D2114",constraints={"max_eta_minutes":1})
    assert r.status_code==409 and code(r)=="DELIVERY_ETA_EXCEEDED"
    assert get_cart(client,token)==current

def test_profile_change_revalidates_cart_and_isolation(commerce):
    client,account=commerce; a,_=account(); b,_=account()
    assert add(client,a,dish_id="D2114").status_code==200
    assert get_cart(client,b)["total"]==0
    r=client.patch("/api/profile",headers=bearer(a),json={"diet":"jain"})
    assert r.status_code==200
    invalid=get_cart(client,a)
    assert not invalid["ready_for_preview"]
    assert "DIET_VIOLATION" in {issue["code"] for issue in invalid["issues"]}
    r=client.post("/api/cart/preview",headers=bearer(a))
    assert r.status_code==409 and code(r)=="DIET_VIOLATION"
    assert add(client,a,dish_id="D2114",operation="remove").status_code==200
    assert get_cart(client,b)["total"]==0

def test_preview_no_token_and_large_order_needs_review(commerce):
    client,account=commerce; token,uid=account()
    assert client.post("/api/cart/preview",headers=bearer(token)).status_code==409
    r=add(client,token,dish_id="D2114",quantity=8)
    assert r.status_code==200,r.text
    preview=client.post("/api/cart/preview",headers=bearer(token)).json()
    assert preview["total"]==2176 and preview["requires_large_order_approval"] and preview["requires_budget_approval"]
    assert "confirmation_id" not in preview
    raw=seed_confirmation_for_internal_test(uid)
    with pytest.raises(CommerceError,match="separate spending acknowledgement"):
        internally_place(uid,raw)
    assert get_cart(client,token)["total"]==2176
    assert client.get("/api/orders",headers=bearer(token)).json()["orders"]==[]

def test_internal_confirmation_and_order_isolation(commerce):
    client,account=commerce; a,uid=account(); b,other=account()
    assert add(client,a,dish_id="D2114").status_code==200
    invalid=secrets.token_urlsafe(32)
    for raw in (invalid,seed_confirmation_for_internal_test(uid,expired=True)):
        with pytest.raises(CommerceError): internally_place(uid,raw)
    raw=seed_confirmation_for_internal_test(uid)
    second=seed_confirmation_for_internal_test(uid)
    review_only=seed_confirmation_for_internal_test(uid,purpose="REVIEW")
    with pytest.raises(CommerceError): internally_place(uid,review_only)
    with pytest.raises(CommerceError): internally_place(other,raw)
    order=internally_place(uid,raw)
    assert order.status=="PLACED" and order.total==272 and order.items[0].unit_price==272
    assert order.items[0].dietary_snapshot["allergens"]==[]
    assert get_cart(client,a)["total"]==0
    with pytest.raises(CommerceError) as duplicate: internally_place(uid,raw)
    assert duplicate.value.code=="CONFIRMATION_ALREADY_USED"
    with pytest.raises(CommerceError) as stale: internally_place(uid,second)
    assert stale.value.code=="CART_CHANGED"
    assert client.get(f"/api/orders/{order.order_id}",headers=bearer(b)).status_code==404
    assert client.post(f"/api/orders/{order.order_id}/cancel",headers=bearer(b)).status_code==404
    assert client.get("/api/orders",headers=bearer(b)).json()["orders"]==[]
    assert len(client.get("/api/orders",headers=bearer(a)).json()["orders"])==1
    # Hold status in PLACED independent of machine/test speed.
    with SessionLocal.begin() as db:
        db.get(Order,order.order_id).created_at=utc_now()+timedelta(seconds=60)
    r=client.post(f"/api/orders/{order.order_id}/cancel",headers=bearer(a))
    assert r.status_code==200 and r.json()["status"]=="CANCELLED"
    assert client.get(f"/api/orders/{order.order_id}",headers=bearer(a)).json()["status"]=="CANCELLED"

def test_cart_and_profile_change_invalidate_confirmation(commerce):
    client,account=commerce; token,uid=account()
    assert add(client,token,dish_id="D2114").status_code==200
    stale=seed_confirmation_for_internal_test(uid)
    assert client.patch("/api/profile",headers=bearer(token),json={"budget":600}).status_code==200
    with pytest.raises(CommerceError) as e: internally_place(uid,stale)
    assert e.value.code=="CART_CHANGED"
    stale=seed_confirmation_for_internal_test(uid)
    assert add(client,token,dish_id="D2114",quantity=2,operation="set").status_code==200
    with pytest.raises(CommerceError) as e: internally_place(uid,stale)
    assert e.value.code=="CART_CHANGED"

def test_order_lifecycle_and_cancel_cutoff(commerce):
    client,account=commerce; token,uid=account()
    assert add(client,token,dish_id="D2114").status_code==200
    order=internally_place(uid,seed_confirmation_for_internal_test(uid))
    duration=simulated_duration(order.eta_minutes)
    for fraction,status in ((0.13,"ACCEPTED"),(0.40,"PREPARING"),(0.80,"OUT_FOR_DELIVERY"),(1.5,"DELIVERED")):
        with SessionLocal.begin() as db:
            db.get(Order,order.order_id).created_at=utc_now()-timedelta(seconds=fraction*duration)
        r=client.get(f"/api/orders/{order.order_id}",headers=bearer(token))
        assert r.status_code==200 and r.json()["status"]==status,r.text
        if status=="PREPARING":
            cancel=client.post(f"/api/orders/{order.order_id}/cancel",headers=bearer(token))
            assert cancel.status_code==409 and code(cancel)=="CANCELLATION_NOT_ALLOWED"
    assert r.json()["remaining_eta_minutes"]==0

def test_restrict_operation_persists_new_allergy_even_with_invalid_draft(commerce):
    client,account=commerce; token,_=account(allergens=[])
    assert add(client,token,dish_id="D2103").status_code==200
    r=add(client,token,operation="restrict",constraints={"exclude_allergens":["peanut"]})
    assert r.status_code==200 and not r.json()["ready_for_preview"]
    assert r.json()["constraints"]["exclude_allergens"]==["peanut"]
    assert code(client.post("/api/cart/preview",headers=bearer(token)))=="ALLERGEN_CONFLICT"
    assert add(client,token,dish_id="D2103",operation="remove").status_code==200
    r=add(client,token,dish_id="D2103")
    assert r.status_code==409 and code(r)=="ALLERGEN_CONFLICT"

def test_parallel_adds_do_not_lose_quantity(commerce):
    from concurrent.futures import ThreadPoolExecutor
    client,account=commerce; token,_=account()
    def add_once(_):
        with TestClient(app) as separate_client:
            res=add(separate_client,token,dish_id="D2114",quantity=1)
            assert res.status_code==200,res.text
            return res.json()["version"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        versions=list(pool.map(add_once,range(2)))
    assert sorted(versions)==[1,2]
    cart=get_cart(client,token)
    assert cart["version"]==2 and cart["total"]==544 and cart["items"][0]["quantity"]==2
