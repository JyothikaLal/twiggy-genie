import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://twiggy:twiggy_local@127.0.0.1:5433/twiggy")
# Neon may give a URL without the SQLAlchemy driver suffix.
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
TRAVEL_SPEED_KMH = float(os.getenv("TRAVEL_SPEED_KMH", "25"))
ROAD_DISTANCE_FACTOR = float(os.getenv("ROAD_DISTANCE_FACTOR", "1.25"))
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "300"))
if TRAVEL_SPEED_KMH <= 0 or ROAD_DISTANCE_FACTOR < 1 or CONFIRMATION_TTL_SECONDS <= 0:
    raise ValueError("Invalid ETA or confirmation configuration")
