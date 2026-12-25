"""Deterministic Haversine distance and delivery ETA calculator.

Formula (documented in ARCHITECTURE.md §7):
    distance_km           = haversine(restaurant.lat, restaurant.lng, dest.lat, dest.lng)
    travel_minutes        = ceil(max(2.0, distance_km * 3.5))
    dispatch_buffer_min   = 3
    estimated_eta_minutes = prep_minutes + dispatch_buffer_min + travel_minutes

Estimates are clearly labelled as `estimated` — never guaranteed delivery times.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.cities import get_city_centroid

EARTH_RADIUS_KM = 6371.0
MINUTES_PER_KM = 3.5
MIN_TRAVEL_MINUTES = 2.0
DISPATCH_BUFFER_MINUTES = 3


@dataclass(frozen=True)
class DeliveryEstimate:
    distance_km: Decimal
    prep_minutes: int
    travel_minutes: int
    dispatch_buffer_minutes: int
    estimated_eta_minutes: int
    is_estimate: bool = True


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> Decimal:
    """Compute great-circle distance in kilometers rounded to 3 decimal places."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lng2) - float(lng1))

    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    km = EARTH_RADIUS_KM * c
    return Decimal(str(km)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def calculate_eta(
    *,
    restaurant_lat: float,
    restaurant_lng: float,
    delivery_lat: float,
    delivery_lng: float,
    prep_minutes: int,
) -> DeliveryEstimate:
    if prep_minutes < 0:
        raise ValueError("prep_minutes must be non-negative")
    distance_km = haversine_km(restaurant_lat, restaurant_lng, delivery_lat, delivery_lng)
    travel_minutes = math.ceil(max(MIN_TRAVEL_MINUTES, float(distance_km) * MINUTES_PER_KM))
    total_eta = prep_minutes + DISPATCH_BUFFER_MINUTES + travel_minutes
    return DeliveryEstimate(
        distance_km=distance_km,
        prep_minutes=prep_minutes,
        travel_minutes=travel_minutes,
        dispatch_buffer_minutes=DISPATCH_BUFFER_MINUTES,
        estimated_eta_minutes=total_eta,
    )


def resolve_fallback_coordinates(city: str | None) -> tuple[float, float] | None:
    centroid = get_city_centroid(city)
    if centroid is None:
        return None
    return (centroid.lat, centroid.lng)
