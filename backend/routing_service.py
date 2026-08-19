"""Routing utilities — real road distance + travel time.

Iter 163 — pluggable provider:
    ROUTING_PROVIDER=osrm      (default, free community demo)
    ROUTING_PROVIDER=google    (Directions API — includes live traffic)

The API surface is provider-agnostic. Callers just await
`road_route(a_lat, a_lng, b_lat, b_lng)` and receive a normalised
`{distance_km, duration_min, duration_traffic_min?, source}` dict.
Google adds `duration_traffic_min` when a live-traffic estimate is
available; OSRM leaves it out (source stays "osrm").

Any failure — network, quota, missing key — falls back to a
haversine × 1.25 estimate at 40 km/h so callers never see a hard
error and the UI can badge the row as "estimate".
"""
import logging
import math
import os
import time
from typing import Optional

import httpx

log = logging.getLogger("rescigo.routing")

# Provider selection. Anything other than "google" falls through to
# OSRM. Case-insensitive so `Google` / `GOOGLE` also work.
PROVIDER = (os.environ.get("ROUTING_PROVIDER") or "osrm").lower()

# Public OSRM demo — 429s under sustained load. Override with an env var to
# point at a paid provider or a self-hosted OSRM instance.
OSRM_BASE = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
GOOGLE_KEY = os.environ.get("GOOGLE_DIRECTIONS_API_KEY") or os.environ.get("GOOGLE_MAPS_API_KEY")
GOOGLE_BASE = "https://maps.googleapis.com/maps/api/directions/json"
_TIMEOUT = 8.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance — safe fallback used only when routing fails."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def _haversine_fallback(from_lat, from_lng, to_lat, to_lng) -> dict:
    hv = haversine_km(from_lat, from_lng, to_lat, to_lng)
    approx_km = round(hv * 1.25, 2)
    approx_min = round(approx_km / 40.0 * 60.0, 1)
    return {"distance_km": approx_km, "duration_min": approx_min, "source": "fallback"}


async def _osrm_route(from_lat, from_lng, to_lat, to_lng) -> Optional[dict]:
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
    except Exception as e:  # noqa: BLE001
        log.warning("OSRM route failed (%s → %s): %s",
                     (from_lat, from_lng), (to_lat, to_lng), e)
    return None


async def _google_route(from_lat, from_lng, to_lat, to_lng) -> Optional[dict]:
    """Google Directions API. Requires GOOGLE_DIRECTIONS_API_KEY. Returns
    duration_in_traffic when the API supplies it (best-in-class real-time
    ETA). Never raises."""
    if not GOOGLE_KEY:
        log.warning("ROUTING_PROVIDER=google but GOOGLE_DIRECTIONS_API_KEY is unset")
        return None
    params = {
        "origin": f"{from_lat},{from_lng}",
        "destination": f"{to_lat},{to_lng}",
        "mode": "driving",
        # `departure_time=now` unlocks duration_in_traffic on the response.
        # Google requires Unix seconds; must be >= current time.
        "departure_time": str(int(time.time())),
        "traffic_model": "best_guess",
        "key": GOOGLE_KEY,
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(GOOGLE_BASE, params=params)
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "OK":
            log.warning("Google Directions status=%s error=%s",
                         data.get("status"), data.get("error_message"))
            return None
        leg = (data.get("routes") or [{}])[0].get("legs", [{}])[0]
        dist_m = float((leg.get("distance") or {}).get("value") or 0)
        dur_s = float((leg.get("duration") or {}).get("value") or 0)
        traffic_s = ((leg.get("duration_in_traffic") or {}).get("value"))
        out = {
            "distance_km": round(dist_m / 1000.0, 2),
            "duration_min": round(dur_s / 60.0, 1),
            "source": "google",
        }
        if traffic_s is not None:
            out["duration_traffic_min"] = round(float(traffic_s) / 60.0, 1)
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("Google Directions failed (%s → %s): %s",
                     (from_lat, from_lng), (to_lat, to_lng), e)
    return None


async def road_route(
    from_lat: float, from_lng: float,
    to_lat: float, to_lng: float,
) -> dict:
    """Provider-dispatched routing. Always returns a dict — never raises."""
    if PROVIDER == "google":
        r = await _google_route(from_lat, from_lng, to_lat, to_lng)
        if r:
            return r
        # If Google is misconfigured, gracefully drop to OSRM before
        # falling back to haversine — safer than dying quietly.
        r = await _osrm_route(from_lat, from_lng, to_lat, to_lng)
        if r:
            return r
    else:
        r = await _osrm_route(from_lat, from_lng, to_lat, to_lng)
        if r:
            return r
    return _haversine_fallback(from_lat, from_lng, to_lat, to_lng)


async def multi_leg_route(
    stops: list,
) -> Optional[dict]:
    """Compute a multi-stop route. Google Directions supports up to 25
    waypoints per request; OSRM handles many more. We only switch to
    Google when explicitly configured — otherwise stick with OSRM."""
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
