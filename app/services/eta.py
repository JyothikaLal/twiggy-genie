"""Deterministic travel ETA: spherical distance, road multiplier and travel speed."""
from dataclasses import dataclass
from math import asin, ceil, cos, isfinite, radians, sin, sqrt
from app.config import ROAD_DISTANCE_FACTOR, TRAVEL_SPEED_KMH

@dataclass(frozen=True)
class TravelEstimate:
    distance_km: float
    road_distance_km: float
    travel_minutes: int

def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    if any(not isfinite(v) for v in (lat1,lng1,lat2,lng2)):
        raise ValueError("coordinates must be finite")
    if not (-90 <= lat1 <= 90 and -90 <= lat2 <= 90 and -180 <= lng1 <= 180 and -180 <= lng2 <= 180):
        raise ValueError("coordinates out of range")
    p1,p2 = radians(lat1),radians(lat2)
    a = sin((p2-p1)/2)**2 + cos(p1)*cos(p2)*sin(radians(lng2-lng1)/2)**2
    return 6371.0088 * 2 * asin(sqrt(min(1.0,max(0.0,a))))

def estimate_travel(lat1: float, lng1: float, lat2: float, lng2: float,
                    speed_kmh: float = TRAVEL_SPEED_KMH,
                    road_factor: float = ROAD_DISTANCE_FACTOR) -> TravelEstimate:
    if not isfinite(speed_kmh) or not isfinite(road_factor) or speed_kmh <= 0 or road_factor < 1:
        raise ValueError("invalid travel configuration")
    direct = haversine_km(lat1,lng1,lat2,lng2)
    road = direct*road_factor
    return TravelEstimate(distance_km=round(direct,3),road_distance_km=round(road,3),
                          travel_minutes=ceil(road/speed_kmh*60))

def delivery_eta(prep_minutes: int, travel: TravelEstimate) -> int:
    if prep_minutes < 0:
        raise ValueError("preparation time cannot be negative")
    return prep_minutes + travel.travel_minutes
