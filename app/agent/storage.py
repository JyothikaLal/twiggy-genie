"""Short DB transactions for chat history, tool traces and private approval state."""
import os
import re
from dataclasses import dataclass
from datetime import timedelta, datetime
from functools import lru_cache
from uuid import uuid4
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from app.auth import utc_now
from app.db import SessionLocal
from app.models import ChatSession, ChatMessage, ToolCallLog, User, Order
from app.services.errors import CommerceError

SECRET_TEXT=re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
SECRET_KEYS={"token","authorization","confirmation_id","review_id","sealed_token","api_key","password"}
def redact(value):
    if isinstance(value,dict):
        return {k:("[REDACTED]" if k.casefold() in SECRET_KEYS else redact(v)) for k,v in value.items()}
    if isinstance(value,list): return [redact(v) for v in value]
    if isinstance(value,str): return SECRET_TEXT.sub("[REDACTED]",value)
    return value

@lru_cache(maxsize=1)
def cipher():
    key=os.getenv("GENIE_STATE_KEY","").strip()
    # Local development can use a per-process key. A restart invalidates only
    # pending approvals, never placed orders. Configure a stable key on deploy.
    return Fernet(key.encode() if key else Fernet.generate_key())

def seal(token: str) -> str:
    return cipher().encrypt(token.encode()).decode()

def unseal(token: str) -> str:
    try: return cipher().decrypt(token.encode()).decode()
    except (InvalidToken,ValueError,TypeError,AttributeError):
        raise CommerceError("APPROVAL_EXPIRED","Please request a fresh checkout preview",409) from None

def owned(db,user_id,session_id,lock=False):
    stmt=select(ChatSession).where(ChatSession.id==session_id,ChatSession.user_id==user_id)
    if lock: stmt=stmt.with_for_update()
    row=db.scalar(stmt)
    if row is None: raise CommerceError("CHAT_NOT_FOUND","Chat session not found",404)
    return row

def public_pending(state: dict):
    p=state.get("pending")
    if not p: return None
    try:
        if datetime.fromisoformat(p["expires_at"])<=utc_now(): return None
    except (ValueError,TypeError,KeyError): return None
    return {k:p[k] for k in ("status","total","expires_at") if k in p}

def create_session(user_id):
    with SessionLocal.begin() as db:
        row=ChatSession(user_id=user_id,state={})
        db.add(row); db.flush()
        return {"session_id":row.id,"created_at":row.created_at.isoformat(),"pending":None}

def list_sessions(user_id):
    with SessionLocal() as db:
        rows=db.scalars(select(ChatSession).where(ChatSession.user_id==user_id)
            .order_by(ChatSession.created_at.desc()).limit(50)).all()
        return [{"session_id":r.id,"created_at":r.created_at.isoformat(),"pending":public_pending(r.state or {})} for r in rows]

def history(user_id,session_id):
    with SessionLocal() as db:
        row=owned(db,user_id,session_id)
        msgs=db.scalars(select(ChatMessage).where(ChatMessage.session_id==row.id)
            .order_by(ChatMessage.id.desc()).limit(100)).all()[::-1]
        return {"session_id":row.id,"pending":public_pending(row.state or {}),
            "messages":[{"id":m.id,"role":m.role,"content":redact(m.content),
                         "created_at":m.created_at.isoformat()} for m in msgs]}

@dataclass(frozen=True)
class Turn:
    session_id: str
    user_id: str
    turn_id: str
    message: str
    previous_pending: dict | None
    previous_messages: list[dict]
    last_order_id: str | None
    profile: dict
    safety_constraints: dict

def start_turn(user_id,session_id,message):
    with SessionLocal.begin() as db:
        row=owned(db,user_id,session_id,True)
        state=dict(row.state or {})
        if state.get("busy"):
            # 10-minute crash recovery window; normal turns are bounded below 2 min.
            try: active=datetime.fromisoformat(state["busy_at"])>utc_now()-timedelta(minutes=10)
            except (KeyError,ValueError,TypeError): active=True
            if active: raise CommerceError("CHAT_BUSY","Wait for the current Genie response to finish",409)
        user=db.get(User,user_id)
        if user is None: raise CommerceError("AUTH_REQUIRED","User unavailable",401)
        previous=db.scalars(select(ChatMessage).where(ChatMessage.session_id==row.id,
            ChatMessage.role.in_(["user","assistant"])).order_by(ChatMessage.id.desc()).limit(10)).all()[::-1]
        messages=[{"role":m.role,"content":redact(m.content.get("text",""))} for m in previous]
        last_order=state.get("last_order_id") or db.scalar(select(Order.id).where(Order.user_id==user_id)
            .order_by(Order.created_at.desc()).limit(1))
        turn_id=str(uuid4())
        # Consume pending chat authorization at turn start. Only this turn can
        # attempt to use it. Other turns must generate another preview.
        pending=state.pop("pending",None)
        row.state=state | {"busy":turn_id,"busy_at":utc_now().isoformat()}
        safe=redact(message)
        db.add(ChatMessage(session_id=row.id,role="user",content={"text":safe,"turn_id":turn_id}))
        return Turn(row.id,user_id,turn_id,safe,pending,messages,last_order,
                    {"city":user.city,"diet":user.diet,"allergens":list(user.allergens),"budget":user.budget},
                    state.get("safety_constraints",{}))

def finish_turn(turn: Turn,result: dict,pending: dict|None,last_order_id: str|None,safety_constraints: dict):
    with SessionLocal.begin() as db:
        row=owned(db,turn.user_id,turn.session_id,True)
        if (row.state or {}).get("busy")!=turn.turn_id:
            raise CommerceError("CHAT_STALE","Chat turn no longer active",409)
        state={k:v for k,v in (row.state or {}).items() if k not in {"busy","busy_at","pending"}}
        if pending: state["pending"]=pending
        if last_order_id: state["last_order_id"]=last_order_id
        state["safety_constraints"]=safety_constraints
        row.state=state
        db.add(ChatMessage(session_id=row.id,role="assistant",content=redact(result)))

def abandon_turn(turn: Turn):
    with SessionLocal.begin() as db:
        row=owned(db,turn.user_id,turn.session_id,True)
        if (row.state or {}).get("busy")==turn.turn_id:
            row.state={k:v for k,v in row.state.items() if k not in {"busy","busy_at","pending"}}

def log_tool(turn: Turn,name,args,summary,ok,latency):
    with SessionLocal.begin() as db:
        db.add(ToolCallLog(session_id=turn.session_id,user_id=turn.user_id,
            tool_name=name[:60],arguments=redact(args),result_summary=redact(summary),
            ok=ok,latency_ms=latency))
