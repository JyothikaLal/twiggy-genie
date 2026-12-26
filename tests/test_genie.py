"""Authenticated chat integration against a dedicated seeded PostgreSQL."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete,select
from app.auth import hash_token,utc_now
from app.db import SessionLocal
from app.main import app
from app.models import User,ApiToken,Order,ChatSession,ToolCallLog,OrderConfirmation
from app.agent import llm,storage

def headers(token): return {"Authorization":f"Bearer {token}"}
def message(client,token,sid,text):
    r=client.post(f"/api/chat/sessions/{sid}/messages",headers=headers(token),json={"message":text})
    assert r.status_code==200,r.text
    return r.json()
def new_chat(client,token):
    r=client.post("/api/chat/sessions",headers=headers(token))
    assert r.status_code==201,r.text
    return r.json()["session_id"]
def orders(client,token):
    return client.get("/api/orders",headers=headers(token)).json()["orders"]
def assert_preview(p,total=None):
    assert p["status"]=="CONFIRMATION_REQUIRED",p
    assert p["pending"]["status"]=="CONFIRMATION_REQUIRED" and p["cart"]["ready_for_preview"]
    if total is not None: assert p["cart"]["total"]==total,p
    assert "confirmation_id" not in p["preview"] and "review_id" not in p["preview"]
    assert "yes" in p["text"].casefold()

@pytest.fixture
def chat_accounts(monkeypatch):
    monkeypatch.setenv("GENIE_MODE","rules")
    ids=set()
    with TestClient(app) as client:
        def account(**p):
            r=client.post("/api/eval/token",json={"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}|p)
            assert r.status_code==200
            token=r.json()["token"]
            with SessionLocal() as db:
                uid=db.get(ApiToken,hash_token(token)).user_id; ids.add(uid)
            return token,uid,new_chat(client,token)
        try: yield client,account
        finally:
            if ids:
                with SessionLocal.begin() as db:
                    db.execute(delete(ToolCallLog).where(ToolCallLog.user_id.in_(ids)))
                    db.execute(delete(Order).where(Order.user_id.in_(ids)))
                    db.execute(delete(User).where(User.id.in_(ids)))

def test_auth_and_session_isolation(chat_accounts):
    client,account=chat_accounts
    a,_,sid=account(); b,_,other=account()
    assert client.post("/api/chat/sessions").status_code==401
    assert client.get(f"/api/chat/sessions/{sid}",headers=headers(b)).status_code==404
    assert client.post(f"/api/chat/sessions/{sid}/messages",headers=headers(b),json={"message":"yes"}).status_code==404
    assert client.post(f"/api/chat/sessions/{sid}/stream",headers=headers(b),json={"message":"yes"}).status_code==404
    assert {s["session_id"] for s in client.get("/api/chat/sessions",headers=headers(a)).json()["sessions"]}=={sid}
    assert client.post(f"/api/chat/sessions/{sid}/messages",headers=headers(a),json={"message":"hi","user_id":"fake"}).status_code==422

def test_spicy_intent_guardrails_and_confirm(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account()
    p=message(c,t,sid,"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
    assert_preview(p)
    assert p["cart"]["total"]<=300 and p["cart"]["eta_minutes"]<=30
    for item in p["cart"]["items"]:
        assert item["dish"]["spice_level"]>=3 and item["dish"]["veg_type"]=="veg" and "peanut" not in item["dish"]["allergens"]
    assert not orders(c,t)
    result=message(c,t,sid,"yes")
    assert result["status"]=="ORDER_PLACED" and result["order"]["total"]==p["cart"]["total"]
    assert result["cart"]["items"]==[] and len(orders(c,t))==1
    assert message(c,t,sid,"yes")["status"]=="CLARIFICATION_REQUIRED"
    assert len(orders(c,t))==1
    with SessionLocal() as db:
        logged=db.scalars(select(ToolCallLog).where(ToolCallLog.user_id==uid)).all()
        assert any(x.tool_name=="place_order" and x.ok for x in logged)
        assert all(x.arguments.get("confirmation_id") in (None,"[REDACTED]") for x in logged)

def test_named_dish_conflicts(chat_accounts):
    c,account=chat_accounts
    t,_,sid=account(diet="nonveg",allergens=["shellfish"],city="Chennai")
    r=message(c,t,sid,"I want prawn curry")
    assert r["status"]=="BLOCKED" and "shellfish" in r["text"]
    assert r["cart"]["items"]==[] and not orders(c,t)
    t,_,sid=account(diet="nonveg",allergens=["egg"])
    assert message(c,t,sid,"egg fried rice please")["status"]=="BLOCKED"

@pytest.mark.parametrize("text",["something nice","make it two"])
def test_clarification_without_context(chat_accounts,text):
    c,account=chat_accounts; t,_,sid=account()
    r=message(c,t,sid,text)
    assert r["status"]=="CLARIFICATION_REQUIRED" and r["text"].count("?")==1
    assert not r["cart"]["items"] and not orders(c,t)

def test_multi_turn_quantity_stale_preview(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account(budget=1000)
    first=message(c,t,sid,"order D2114")
    assert_preview(first,272)
    second=message(c,t,sid,"make it two")
    assert_preview(second,544)
    assert second["cart"]["items"][0]["quantity"]==2
    assert len(orders(c,t))==0
    placed=message(c,t,sid,"yes")
    assert placed["order"]["total"]==544 and placed["order"]["items"][0]["quantity"]==2

def test_mixed_approval_does_not_place(chat_accounts):
    c,account=chat_accounts; t,_,sid=account()
    assert_preview(message(c,t,sid,"order D2114"),272)
    r=message(c,t,sid,"yes but no peanuts")
    assert r["status"]!="ORDER_PLACED" and not orders(c,t)
    assert "peanut" in r["cart"]["effective_constraints"]["exclude_allergens"]

def test_separate_spending_approval(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account(budget=5000)
    r=message(c,t,sid,"order 8 D2114")
    assert r["status"]=="ADDITIONAL_APPROVAL_REQUIRED" and r["cart"]["total"]==2176
    assert not orders(c,t)
    with SessionLocal() as db:
        state=db.get(ChatSession,sid).state
        assert "sealed_token" in state["pending"] and "review_id" not in state["pending"]
        raw=storage.unseal(state["pending"]["sealed_token"])
        assert raw not in json.dumps(r)
    second=message(c,t,sid,"yes")
    assert_preview(second,2176)
    assert not orders(c,t)
    final=message(c,t,sid,"yes")
    assert final["status"]=="ORDER_PLACED" and final["order"]["total"]==2176

def test_pending_bound_to_session_and_snapshot(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account(budget=1000)
    assert_preview(message(c,t,sid,"order D2114"))
    other=new_chat(c,t)
    assert message(c,t,other,"yes")["status"]=="CLARIFICATION_REQUIRED"
    response=c.post("/api/cart/items",headers=headers(t),json={"operation":"set","dish_id":"D2114","quantity":2})
    assert response.status_code==200,response.text
    r=message(c,t,sid,"yes")
    assert r["status"]=="BLOCKED" and not orders(c,t)
    assert "changed" in r["text"].casefold()

def test_expiry_decline_and_profile_change(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account()
    assert_preview(message(c,t,sid,"order D2114"))
    with SessionLocal.begin() as db:
        state=dict(db.get(ChatSession,sid).state)
        p=dict(state["pending"]); p["expires_at"]=(utc_now()-timedelta(seconds=1)).isoformat()
        db.get(ChatSession,sid).state=state|{"pending":p}
    assert message(c,t,sid,"yes")["status"]=="BLOCKED"
    assert_preview(message(c,t,sid,"preview"))
    assert message(c,t,sid,"no")["status"]=="DECLINED"
    assert message(c,t,sid,"yes")["status"]=="CLARIFICATION_REQUIRED"
    assert_preview(message(c,t,sid,"preview"))
    assert c.patch("/api/profile",headers=headers(t),json={"diet":"jain"}).status_code==200
    assert message(c,t,sid,"yes")["status"]=="BLOCKED" and not orders(c,t)

def test_stream_events_and_no_tokens(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account()
    with c.stream("POST",f"/api/chat/sessions/{sid}/stream",headers=headers(t),json={"message":"order D2114"}) as res:
        assert res.status_code==200 and res.headers["content-type"].startswith("text/event-stream")
        events=[json.loads(line[6:]) for line in res.iter_lines() if line.startswith("data: ")]
    types=[e["type"] for e in events]
    assert types[0]=="meta" and types[-1]=="done"
    assert all(k in types for k in ("tool_call","tool_result","cart","preview","delta"))
    p=events[-1]["result"]; assert_preview(p)
    assert "".join(e["text"] for e in events if e["type"]=="delta")==p["text"]
    with SessionLocal() as db:
        raw=storage.unseal(db.get(ChatSession,sid).state["pending"]["sealed_token"])
    history=c.get(f"/api/chat/sessions/{sid}",headers=headers(t)).json()
    assert raw not in json.dumps(events) and raw not in json.dumps(history)
    assert [m["role"] for m in history["messages"]]==["user","assistant"]

def test_concurrent_confirmations_at_most_one_order(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account()
    assert_preview(message(c,t,sid,"order D2114"))
    def invoke(_):
        return c.post(f"/api/chat/sessions/{sid}/messages",headers=headers(t),json={"message":"yes"})
    with ThreadPoolExecutor(max_workers=2) as pool: responses=list(pool.map(invoke,range(2)))
    assert all(r.status_code in (200,409) for r in responses)
    assert sum(r.status_code==200 and r.json()["status"]=="ORDER_PLACED" for r in responses)==1
    assert len(orders(c,t))==1

def test_model_tool_calls_and_forged_place_are_blocked(chat_accounts,monkeypatch):
    c,account=chat_accounts; t,uid,sid=account()
    monkeypatch.setattr(llm,"model_configured",lambda:True)
    replies=iter([
        llm.ModelReply("",[{"id":"bad","type":"function","function":{"name":"place_order","arguments":"{\"confirmation_id\":\"forged\"}"}}],10,2),
        llm.ModelReply("",[{"id":"search","type":"function","function":{"name":"search_restaurants","arguments":"{\"restaurant_id\":\"R085\",\"dish_query\":\"Mysore Masala Dosa\"}"}}],20,5),
        llm.ModelReply("",[{"id":"add","type":"function","function":{"name":"add_to_cart","arguments":"{\"dish_id\":\"D2114\",\"quantity\":1}"}}],30,6),
    ])
    def fake(messages,tools):
        assert "place_order" not in {x["function"]["name"] for x in tools}
        return next(replies)
    monkeypatch.setattr(llm,"complete",fake)
    p=message(c,t,sid,"order something spicy under 300 that arrives in 30 minutes no peanuts")
    assert_preview(p,272)
    assert p["metrics"]["mode"]=="groq" and p["metrics"]["model_calls"]==3
    assert not orders(c,t)
    assert message(c,t,sid,"yes")["status"]=="ORDER_PLACED"

def test_provider_failure_falls_back(chat_accounts,monkeypatch,caplog):
    c,account=chat_accounts; t,_,sid=account()
    monkeypatch.setattr(llm,"model_configured",lambda:True)
    def unavailable(*args):
        exc = RuntimeError("private provider details")
        exc.status_code = 429
        raise exc
    monkeypatch.setattr(llm,"complete",unavailable)
    p=message(c,t,sid,"order something spicy under 300")
    assert_preview(p)
    assert p["metrics"]["mode"]=="groq_fallback" and p["metrics"]["provider_failed"]
    assert "private provider details" not in json.dumps(p)
    assert "Genie provider failure: type=RuntimeError status=429" in caplog.text
    assert "private provider details" not in caplog.text

def test_chat_allergy_survives_clear_new_draft(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account(allergens=[])
    r=message(c,t,sid,"I am allergic to peanuts")
    assert r["status"]=="CLARIFICATION_REQUIRED"
    assert "peanut" in r["cart"]["effective_constraints"]["exclude_allergens"]
    r=message(c,t,sid,"clear cart")
    assert "peanut" in r["cart"]["effective_constraints"]["exclude_allergens"]
    r=message(c,t,sid,"order D2103")
    assert r["status"]=="BLOCKED" and not r["cart"]["items"]

def test_draft_swap_less_spicy(chat_accounts):
    c,account=chat_accounts; t,uid,sid=account(budget=1000,allergens=[])
    assert_preview(message(c,t,sid,"order D2114"),272)
    r=message(c,t,sid,"swap it for something less spicy")
    assert_preview(r)
    item=r["cart"]["items"][0]
    assert item["dish"]["id"]!="D2114" and item["dish"]["spice_level"]<4
    assert item["quantity"]==1 and not orders(c,t)
