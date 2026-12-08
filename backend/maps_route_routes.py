"""Road route (with live traffic when Google is available) for an ordered list of stops."""
import os
from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import decode_token


async def get_current_user_or_staff(request: Request) -> dict:
    """Any signed-in app user (office, field staff, partner, customer) may ask for a road route."""
    h = request.headers.get("Authorization", "")
    try:
        return decode_token(h[7:]) if h.startswith("Bearer ") else {}
    except Exception:  # noqa: BLE001
        return {}

router = APIRouter(tags=["maps"])


class Pt(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RoadRouteIn(BaseModel):
    points: List[Pt] = Field(min_length=2, max_length=26)
    optimize: bool = False


def _decode(poly: str) -> list:
    out, idx, lat, lng = [], 0, 0, 0
    while idx < len(poly):
        vals = []
        for _ in range(2):
            shift = res = 0
            while True:
                b = ord(poly[idx]) - 63
                idx += 1
                res |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(res >> 1) if res & 1 else res >> 1)
        lat += vals[0]
        lng += vals[1]
        out.append([lat / 1e5, lng / 1e5])
    return out


async def _google(pts: List[Pt], optimize: bool) -> Optional[dict]:
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not key:
        return None
    mid = "|".join(f"{p.lat},{p.lng}" for p in pts[1:-1])
    params = {"origin": f"{pts[0].lat},{pts[0].lng}", "destination": f"{pts[-1].lat},{pts[-1].lng}",
              "mode": "driving", "departure_time": "now", "traffic_model": "best_guess", "key": key}
    if mid:
        params["waypoints"] = ("optimize:true|" if optimize else "") + mid
    async with httpx.AsyncClient(timeout=20) as hx:
        data = (await hx.get("https://maps.googleapis.com/maps/api/directions/json", params=params)).json()
    if data.get("status") != "OK" or not data.get("routes"):
        return None
    r = data["routes"][0]
    legs = r.get("legs") or []
    dist = sum((lg.get("distance") or {}).get("value", 0) for lg in legs)
    dur = sum((lg.get("duration") or {}).get("value", 0) for lg in legs)
    traffic = sum((lg.get("duration_in_traffic") or lg.get("duration") or {}).get("value", 0) for lg in legs)
    path = []
    for lg in legs:
        for st in lg.get("steps") or []:
            path.extend(_decode((st.get("polyline") or {}).get("points", "")))
    return {"provider": "google", "path": path or _decode((r.get("overview_polyline") or {}).get("points", "")),
            "order": r.get("waypoint_order") if optimize else None, "distance_km": round(dist / 1000, 2),
            "duration_min": round(dur / 60, 1), "traffic_min": round(traffic / 60, 1), "has_traffic": True}


async def _osrm(pts: List[Pt], optimize: bool) -> Optional[dict]:
    coords = ";".join(f"{p.lng},{p.lat}" for p in pts)
    svc = "trip" if optimize and len(pts) > 2 else "route"
    url = f"https://router.project-osrm.org/{svc}/v1/driving/{coords}"
    params = {"overview": "full", "geometries": "geojson"}
    if svc == "trip":
        params.update({"source": "first", "destination": "last", "roundtrip": "false"})
    async with httpx.AsyncClient(timeout=20) as hx:
        data = (await hx.get(url, params=params)).json()
    routes = data.get("trips") or data.get("routes")
    if data.get("code") != "Ok" or not routes:
        return None
    r = routes[0]
    order = None
    if svc == "trip":
        wp = data.get("waypoints") or []
        mid = sorted(range(1, len(pts) - 1), key=lambda i: wp[i]["waypoint_index"])
        order = [i - 1 for i in mid]
    return {"provider": "osrm", "path": [[c[1], c[0]] for c in r["geometry"]["coordinates"]], "order": order,
            "distance_km": round(r["distance"] / 1000, 2), "duration_min": round(r["duration"] / 60, 1),
            "traffic_min": None, "has_traffic": False}


@router.post("/maps/road-route")
async def road_route(body: RoadRouteIn, who: dict = Depends(get_current_user_or_staff)):
    if not who.get("sub") or who.get("type") not in (None, "access", "staff", "customer", "partner", "partner_app"):
        raise HTTPException(401, "Not authenticated")
    for fn in (_google, _osrm):
        try:
            res = await fn(body.points, body.optimize)
        except Exception:  # noqa: BLE001
            res = None
        if res:
            return res
    raise HTTPException(502, "Road route is not available right now — showing straight lines")
