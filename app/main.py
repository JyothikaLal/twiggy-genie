from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Route
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.mcp_server import MCPHTTPHandler, mcp_lifespan
from app.models import Restaurant, Dish
from app.routers.auth import router as auth_router
from app.routers.chat import router as chat_router
from app.routers.commerce import router as commerce_router
from app.services.errors import CommerceError

app = FastAPI(title="Twiggy Genie", version="0.7.0", lifespan=mcp_lifespan)
app.include_router(auth_router)
app.include_router(commerce_router)
app.include_router(chat_router)
app.router.routes.append(Route("/mcp", endpoint=MCPHTTPHandler()))

@app.exception_handler(CommerceError)
async def commerce_error(request: Request, exc: CommerceError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.as_dict()},
                        headers={"Cache-Control": "no-store"})

@app.exception_handler(RequestValidationError)
async def safe_validation_error(request: Request, exc: RequestValidationError):
    # Do not echo input values (passwords, tokens or other sensitive profile fields).
    details = [{"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
               for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": details},
                        headers={"Cache-Control": "no-store"})

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/health")
def catalogue_health():
    try:
        with SessionLocal() as db:
            restaurants = db.scalar(select(func.count()).select_from(Restaurant))
            dishes = db.scalar(select(func.count()).select_from(Dish))
            online = db.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(True)))
    except SQLAlchemyError:
        raise HTTPException(503, "Database or schema unavailable") from None
    return {"status": "ok", "restaurants": restaurants, "dishes": dishes, "open_restaurants": online}


# Build frontend first for a same-origin production deployment. All API and
# MCP routes above take precedence; no files outside frontend/dist are served.
web_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if (web_dist / "index.html").is_file():
    app.mount("/", StaticFiles(directory=web_dist, html=True), name="genie-web")
