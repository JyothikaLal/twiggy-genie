"""Pure simulator functions: no threads or background workers required."""
import os
from datetime import datetime
from math import ceil,isfinite
from app.config import ROOT  # Loads .env before reading simulator settings.

ORDER_SIM_SECONDS_PER_MINUTE=float(os.getenv("ORDER_SIM_SECONDS_PER_MINUTE","1"))
if not isfinite(ORDER_SIM_SECONDS_PER_MINUTE) or ORDER_SIM_SECONDS_PER_MINUTE<=0:
    raise ValueError("ORDER_SIM_SECONDS_PER_MINUTE must be finite and positive")
ORDER_STATUS_SEQUENCE=("PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED")
CANCELLABLE=frozenset({"PLACED","ACCEPTED"})

def simulated_duration(eta_minutes: int, scale: float=ORDER_SIM_SECONDS_PER_MINUTE) -> float:
    if not isfinite(scale) or scale<=0 or eta_minutes<0:
        raise ValueError("invalid simulation parameters")
    return max(20.0,eta_minutes*scale)

def elapsed_fraction(created_at: datetime, eta_minutes: int, now: datetime,
                     scale: float=ORDER_SIM_SECONDS_PER_MINUTE) -> float:
    return min(1.0,max(0.0,(now-created_at).total_seconds()/simulated_duration(eta_minutes,scale)))

def simulated_status(stored_status: str,created_at: datetime,eta_minutes: int,now: datetime,
                     scale: float=ORDER_SIM_SECONDS_PER_MINUTE) -> str:
    if stored_status=="CANCELLED":
        return "CANCELLED"
    fraction=elapsed_fraction(created_at,eta_minutes,now,scale)
    index=4 if fraction>=1 else 3 if fraction>=0.65 else 2 if fraction>=0.20 else 1 if fraction>=0.08 else 0
    # Never move backwards if the clock/config changes.
    return ORDER_STATUS_SEQUENCE[max(index,ORDER_STATUS_SEQUENCE.index(stored_status))]

def remaining_eta(stored_status: str,created_at: datetime,eta_minutes: int,now: datetime,
                  scale: float=ORDER_SIM_SECONDS_PER_MINUTE) -> int:
    if stored_status in {"DELIVERED","CANCELLED"}: return 0
    return ceil(eta_minutes*(1-elapsed_fraction(created_at,eta_minutes,now,scale)))
