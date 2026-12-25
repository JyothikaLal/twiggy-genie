"""Actual MCP JSON-RPC over the mounted Streamable HTTP endpoint and PostgreSQL.

Use only against a dedicated seeded development database. Test users/orders
are cleaned up. Invoke official network client separately with scripts.mcp_smoke.
"""
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from jsonschema import validate
from sqlalchemy import delete
from app.auth import hash_token, utc_now
from app.db import SessionLocal
from app.main import app
from app.models import ApiToken, Order, OrderConfirmation, User
from app.tool_contracts import TOOLS_BY_NAME

PROTOCOL = "2025-06-18"

def headers(token=None):
    result = {"Accept":"application/json, text/event-stream", "MCP-Protocol-Version":PROTOCOL}
    if token is not None:
        result["Authorization"] = f"Bearer {token}"
    return result

def rpc(client, token, method, params=None, **extra_headers):
    return client.post("/mcp", headers=headers(token) | extra_headers, json={
        "jsonrpc":"2.0", "id":1, "method":method, "params":params or {},
    })

def result(response):
    assert response.status_code==200,response.text
    body=response.json()
    assert body["jsonrpc"]=="2.0" and body["id"]==1 and "error" not in body,body
    return body["result"]

def call(client, token, name, args=None):
    return result(rpc(client,token,"tools/call",{"name":name,"arguments":args or {}}))

def success(client,token,name,args=None):
    res=call(client,token,name,args)
    assert not res.get("isError"),res
    data=res["structuredContent"]
    assert json.loads(res["content"][0]["text"])==data
    validate(data,TOOLS_BY_NAME[name].output_model.model_json_schema())
    return data

def error(client,token,name,args,expected):
    res=call(client,token,name,args)
    assert res["isError"],res
    assert json.loads(res["content"][0]["text"])["error"]["code"]==expected,res
    assert "structuredContent" not in res or res["structuredContent"] is None
    return res

@pytest.fixture
def mcp_accounts():
    ids=set()
    with TestClient(app) as client:
        def account(**overrides):
            response=client.post("/api/eval/token",json={
                "city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500,
            } | overrides)
            assert response.status_code==200,response.text
            token=response.json()["token"]
            with SessionLocal() as db:
                uid=db.get(ApiToken,hash_token(token)).user_id
                ids.add(uid)
            return token,uid
        try:
            yield client,account
        finally:
            if ids:
                with SessionLocal.begin() as db:
                    db.execute(delete(Order).where(Order.user_id.in_(ids)))
                    db.execute(delete(User).where(User.id.in_(ids)))

def test_initialize_list_and_notifications(mcp_accounts):
    client,account=mcp_accounts
    token,_=account()
    init=rpc(client,token,"initialize",{"protocolVersion":PROTOCOL,
        "capabilities":{},"clientInfo":{"name":"twiggy-test","version":"1.0"}})
    data=result(init)
    assert data["serverInfo"]["name"]=="twiggy-genie"
    assert data["protocolVersion"] and "tools" in data["capabilities"]
    assert "mcp-session-id" not in init.headers
    assert init.headers["cache-control"]=="no-store"
    notification=client.post("/mcp",headers=headers(token),json={
        "jsonrpc":"2.0","method":"notifications/initialized"})
    assert notification.status_code==202
    tools=result(rpc(client,token,"tools/list"))["tools"]
    assert {t["name"] for t in tools}==set(TOOLS_BY_NAME)
    for tool in tools:
        assert tool["inputSchema"]==TOOLS_BY_NAME[tool["name"]].input_model.model_json_schema()
        assert tool["outputSchema"]==TOOLS_BY_NAME[tool["name"]].output_model.model_json_schema()

@pytest.mark.parametrize("token",[None,"invalid","A"*43])
def test_auth_required_for_every_rpc(mcp_accounts,token):
    client,_=mcp_accounts
    for method in ("initialize","tools/list","tools/call"):
        r=rpc(client,token,method)
        assert r.status_code==401 and r.headers["www-authenticate"]=="Bearer"
    assert client.get("/mcp",headers=headers(token)).status_code==401
    assert client.delete("/mcp",headers=headers(token)).status_code==401

def test_expiry_and_revocation_rechecked(mcp_accounts):
    client,account=mcp_accounts
    revoked,_=account(); expired,_=account()
    assert rpc(client,revoked,"tools/list").status_code==200
    assert client.post("/api/auth/logout",headers=headers(revoked)).status_code==204
    assert rpc(client,revoked,"tools/list").status_code==401
    with SessionLocal.begin() as db:
        db.get(ApiToken,hash_token(expired)).expires_at=utc_now()-timedelta(seconds=1)
    assert rpc(client,expired,"tools/list").status_code==401

def test_host_origin_security(mcp_accounts):
    client,account=mcp_accounts
    token,_=account()
    assert rpc(client,token,"tools/list",Host="untrusted.example").status_code==421
    assert rpc(client,token,"tools/list",Origin="https://untrusted.example").status_code==403
    assert rpc(client,token,"tools/list",Origin="http://localhost:6274").status_code==200

def test_search_menu_filters_and_injection(mcp_accounts):
    client,account=mcp_accounts; token,_=account()
    search=success(client,token,"search_restaurants",{"restaurant_id":"R085","min_spice_level":4,
        "max_total":300,"max_eta_minutes":30,"exclude_allergens":["peanut"],"diet":"veg"})
    dishes=[d for r in search["restaurants"] for d in r["dishes"]]
    assert dishes and all(d["eligible"] and d["price"]<=300 and d["eta_minutes"]<=30 and
        d["veg_type"]=="veg" and "peanut" not in d["allergens"] for d in dishes)
    menu=success(client,token,"get_menu",{"restaurant_id":"R007"})
    assert "description" not in menu["restaurant"]
    assert menu["restaurant"]["id"]=="R007" and len(menu["dishes"])==25
    assert not success(client,token,"view_cart")["items"]

def test_cart_shared_with_rest_and_invalid_arguments(mcp_accounts):
    client,account=mcp_accounts; token,_=account()
    error(client,token,"add_to_cart",{"dish_id":"D2114","user_id":"other"},"INVALID_ARGUMENTS")
    error(client,token,"add_to_cart",{"dish_id":"D2114","price":1},"INVALID_ARGUMENTS")
    error(client,token,"add_to_cart",{"dish_id":"D2114","quantity":"2"},"INVALID_ARGUMENTS")
    error(client,token,"missing_tool",{},"UNKNOWN_TOOL")
    error(client,token,"add_to_cart",{"dish_id":"D2103"},"ALLERGEN_CONFLICT")
    error(client,token,"add_to_cart",{"dish_id":"D0002"},"DIET_VIOLATION")
    cart=success(client,token,"add_to_cart",{"dish_id":"D2114","constraints":{"max_total":300}})
    assert cart["total"]==272 and cart["version"]==1
    error(client,token,"add_to_cart",{"operation":"set","dish_id":"D2114","quantity":2},"BUDGET_EXCEEDED")
    rest=client.get("/api/cart",headers=headers(token)).json()
    assert rest==success(client,token,"view_cart")==cart

def test_full_order_confirmation_isolation_and_cancellation(mcp_accounts):
    client,account=mcp_accounts
    a,_=account(); b,_=account()
    error(client,a,"place_order",{},"INVALID_ARGUMENTS")
    error(client,a,"place_order",{"confirmation_id":"invalid"},"CONFIRMATION_INVALID")
    success(client,a,"add_to_cart",{"dish_id":"D2114"})
    assert success(client,b,"view_cart")["total"]==0
    p=success(client,a,"preview_order")
    assert p["status"]=="CONFIRMATION_REQUIRED" and p["total"]==272 and "review_id" not in p
    raw=p["confirmation_id"]
    error(client,b,"place_order",{"confirmation_id":raw},"CONFIRMATION_INVALID")
    order=success(client,a,"place_order",{"confirmation_id":raw})
    assert order["total"]==272 and order["status"]=="PLACED"
    error(client,a,"place_order",{"confirmation_id":raw},"CONFIRMATION_ALREADY_USED")
    assert success(client,a,"view_cart")["total"]==0
    oid=order["order_id"]
    assert success(client,a,"track_order",{"order_id":oid})["order_id"]==oid
    error(client,b,"track_order",{"order_id":oid},"ORDER_NOT_FOUND")
    error(client,b,"cancel_order",{"order_id":oid},"ORDER_NOT_FOUND")
    with SessionLocal.begin() as db:
        row=db.get(Order,oid)
        row.created_at=utc_now()+timedelta(minutes=1)
        row.status="PLACED"
    assert success(client,a,"cancel_order",{"order_id":oid})["status"]=="CANCELLED"
    assert success(client,a,"track_order",{"order_id":oid})["status"]=="CANCELLED"

def test_spending_review_requires_two_tokens(mcp_accounts):
    client,account=mcp_accounts; token,_=account(budget=5000)
    success(client,token,"add_to_cart",{"dish_id":"D2114","quantity":8})
    preview=success(client,token,"preview_order")
    assert preview["total"]==2176 and preview["review_reasons"]==["LARGE_ORDER"]
    assert preview["status"]=="ADDITIONAL_APPROVAL_REQUIRED" and "confirmation_id" not in preview
    review=preview["review_id"]
    error(client,token,"place_order",{"confirmation_id":review},"CONFIRMATION_INVALID")
    error(client,token,"preview_order",{"review_id":review},"INVALID_ARGUMENTS")
    final=success(client,token,"preview_order",{"review_id":review,"acknowledge_review":True})
    assert final["review_acknowledged"] and final["confirmation_id"]!=review and "review_id" not in final
    error(client,token,"preview_order",{"review_id":review,"acknowledge_review":True},"REVIEW_ALREADY_USED")
    assert success(client,token,"place_order",{"confirmation_id":final["confirmation_id"]})["total"]==2176

def test_expired_stale_and_concurrent_confirmation(mcp_accounts):
    client,account=mcp_accounts; token,_=account(budget=1000)
    success(client,token,"add_to_cart",{"dish_id":"D2114"})
    raw=success(client,token,"preview_order")["confirmation_id"]
    with SessionLocal.begin() as db:
        db.get(OrderConfirmation,hash_token(raw)).expires_at=utc_now()-timedelta(seconds=1)
    error(client,token,"place_order",{"confirmation_id":raw},"CONFIRMATION_EXPIRED")
    raw=success(client,token,"preview_order")["confirmation_id"]
    success(client,token,"add_to_cart",{"operation":"set","dish_id":"D2114","quantity":2})
    error(client,token,"place_order",{"confirmation_id":raw},"CART_CHANGED")
    raw=success(client,token,"preview_order")["confirmation_id"]
    def invoke(_):
        return call(client,token,"place_order",{"confirmation_id":raw})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(invoke,range(2)))
    assert sum(not r.get("isError") for r in results)==1
    history=client.get("/api/orders",headers=headers(token)).json()
    assert len(history["orders"])==1 and history["orders"][0]["total"]==544

def test_concurrent_requests_keep_identity_separate(mcp_accounts):
    client,account=mcp_accounts
    a,_=account(budget=1000); b,_=account(budget=1000)
    success(client,a,"add_to_cart",{"dish_id":"D2114","quantity":1})
    success(client,b,"add_to_cart",{"dish_id":"D2114","quantity":2})
    def read(token):
        return success(client,token,"view_cart")["total"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(read,[a,b]*5))==[272,544]*5
