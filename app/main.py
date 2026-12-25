from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.models import Restaurant, Dish
from app.routers.auth import router as auth_router

app = FastAPI(title="Twiggy Genie", version="0.2.0")
app.include_router(auth_router)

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
