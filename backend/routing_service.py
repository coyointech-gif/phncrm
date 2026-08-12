"""Routing utilities — real road distance + travel time via public OSRM.

Uses the community OSRM demo server. In production you'd swap this for a paid
provider (Google Distance Matrix / Mapbox Directions) but the API surface is
identical so downstream code doesn't need to change.

Falls back to a haversine estimate + a 40 km/h assumption when the routing
service is unreachable so callers never see a hard failure.
"""
import logging
import math
import os
from typing import Optional, Tuple

import httpx

log = logging.getLogger("rescigo.routing")

# Public OSRM demo — 429s under sustained load. Override with an env var to
# point at a paid provider or a self-hosted OSRM instance.
OSRM_BASE = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
_TIMEOUT = 8.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance — safe fallback used only when routing fails."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


async def road_route(
    from_lat: float, from_lng: float,
    to_lat: float, to_lng: float,
) -> dict:
    """Fetch driving distance + duration from OSRM. Returns:
        {
          "distance_km": float,
          "duration_min": float,
          "source": "osrm" | "fallback",
        }
    Never raises — falls back to haversine × 1.25 + 40 km/h ETA if OSRM fails."""
    url = (f"{OSRM_BASE}/route/v1/driving/"
            f"{from_lng},{from_lat};{to_lng},{to_lat}"
            "?overview=false&alternatives=false&steps=false")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(url)
        r.raise_for_status()
        data = r.json()
        route = (data.get("routes") or [{}])[0]
        distance_m = float(route.get("distance") or 0)
        duration_s = float(route.get("duration") or 0)
        if distance_m > 0:
            return {
                "distance_km": round(distance_m / 1000.0, 2),
                "duration_min": round(duration_s / 60.0, 1),
                "source": "osrm",
            }
    except Exception as e:  # noqa
        log.warning("OSRM route failed (%s → %s): %s", (from_lat, from_lng), (to_lat, to_lng), e)
    # Fallback: haversine × 1.25 (rough road factor), 40 km/h
    hv = haversine_km(from_lat, from_lng, to_lat, to_lng)
    approx_km = round(hv * 1.25, 2)
    approx_min = round(approx_km / 40.0 * 60.0, 1)
    return {"distance_km": approx_km, "duration_min": approx_min, "source": "fallback"}


async def multi_leg_route(
    stops: list,
) -> Optional[dict]:
    """Compute a multi-stop route (partner → pickup → drop). `stops` is a
    list of (lat, lng) tuples of length ≥ 2. Returns total distance + duration."""
    if not stops or len(stops) < 2:
        return None
    coords = ";".join(f"{lng},{lat}" for (lat, lng) in stops)
    url = f"{OSRM_BASE}/route/v1/driving/{coords}?overview=false"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(url)
        r.raise_for_status()
        data = r.json()
        route = (data.get("routes") or [{}])[0]
        distance_m = float(route.get("distance") or 0)
        duration_s = float(route.get("duration") or 0)
        legs = [{
            "distance_km": round(float(l.get("distance", 0)) / 1000.0, 2),
            "duration_min": round(float(l.get("duration", 0)) / 60.0, 1),
        } for l in route.get("legs", [])]
        if distance_m > 0:
            return {
                "total_km": round(distance_m / 1000.0, 2),
                "total_min": round(duration_s / 60.0, 1),
                "legs": legs,
                "source": "osrm",
            }
    except Exception as e:  # noqa
        log.warning("OSRM multi-leg failed: %s", e)
    # Fallback — chain haversine legs
    total_km = 0.0
    legs = []
    for i in range(len(stops) - 1):
        a, b = stops[i], stops[i + 1]
        km = haversine_km(a[0], a[1], b[0], b[1]) * 1.25
        legs.append({"distance_km": round(km, 2), "duration_min": round(km / 40.0 * 60.0, 1)})
        total_km += km
    return {
        "total_km": round(total_km, 2),
        "total_min": round(total_km / 40.0 * 60.0, 1),
        "legs": legs,
        "source": "fallback",
    }
