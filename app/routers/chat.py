"""Authenticated Genie chat, JSON turns and fetch-compatible SSE streaming."""
import json
import anyio
from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials
from app.auth import bearer_scheme, resolve_token, unauthorized
from app.db import SessionLocal
from app.auth_schemas import InputModel
from app.agent import storage
from app.agent.engine import run_turn
from app.services.errors import CommerceError

router=APIRouter(prefix="/api/chat",tags=["Genie"])

class MessageRequest(InputModel):
    message: str=Field(min_length=1,max_length=1600,strict=True)

def get_chat_user_id(credentials: HTTPAuthorizationCredentials|None=Depends(bearer_scheme)) -> str:
    # Resolve identity in a short transaction; never retain an auth database
    # connection for the duration of a streamed model/tool response.
    if credentials is None or credentials.scheme.casefold()!="bearer":
        raise unauthorized()
    with SessionLocal() as db:
        principal=resolve_token(db,credentials.credentials)
        if principal is None: raise unauthorized()
        return principal.user.id

def no_store(response):
    response.headers["Cache-Control"]="no-store"

def message_text(body):
    text=body.message.strip()
    if not text: raise CommerceError("EMPTY_MESSAGE","Enter a message",422)
    return text

@router.post("/sessions",status_code=201)
def new_session(response: Response,user_id: str=Depends(get_chat_user_id)):
    no_store(response)
    return storage.create_session(user_id)

@router.get("/sessions")
def sessions(response: Response,user_id: str=Depends(get_chat_user_id)):
    no_store(response)
    return {"sessions":storage.list_sessions(user_id)}

@router.get("/sessions/{session_id}")
def session_detail(session_id: str,response: Response,user_id: str=Depends(get_chat_user_id)):
    no_store(response)
    return storage.history(user_id,session_id)

@router.post("/sessions/{session_id}/messages")
def message(session_id: str,body: MessageRequest,response: Response,user_id: str=Depends(get_chat_user_id)):
    no_store(response)
    turn=storage.start_turn(user_id,session_id,message_text(body))
    for event in run_turn(turn):
        if event["type"]=="done": return event["result"]
    raise CommerceError("CHAT_FAILED","No chat result was produced",503)

def _next(generator):
    return next(generator,None)

@router.post("/sessions/{session_id}/stream")
async def stream(session_id: str,body: MessageRequest,user_id: str=Depends(get_chat_user_id)):
    # Authorization and session ownership are checked before opening the stream.
    turn=await run_in_threadpool(storage.start_turn,user_id,session_id,message_text(body))
    generator=run_turn(turn)
    async def events():
        try:
            while True:
                value=await run_in_threadpool(_next,generator)
                if value is None: break
                yield f"event: {value['type']}\ndata: {json.dumps(value,ensure_ascii=False)}\n\n"
        except Exception:
            yield 'event: error\ndata: {"type":"error","message":"Chat interrupted; refresh the cart or order history."}\n\n'
        finally:
            # A disconnected client cannot leave an approval valid in an
            # unfinished turn. If done was stored, abandon_turn is a no-op.
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(generator.close)
                await run_in_threadpool(storage.abandon_turn,turn)
    return StreamingResponse(events(),media_type="text/event-stream",
        headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})
