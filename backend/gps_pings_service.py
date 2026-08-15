"""EagleEye · rolling GPS breadcrumbs.

A single `gps_pings` collection captures every geolocation ping from any
actor (field staff, office, gov, customer, ambulance driver). Each ping
is dead-cheap: `{id, tenant_id, actor_id, group, lat, lng, heading?, ts,
source?}`. Points are auto-purged after 7 days by a MongoDB TTL index
so the collection stays bounded even for large fleets.

This module is imported by both `live_routes.py` (staff /live/ping) and
`customer_app_routes.py` (customer /me/location/ping) so all writes go
through the same helper. `eagleeye_routes.py` reads it back for the
map's breadcrumb polyline.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from core import db, new_id, now_iso


PING_TTL_DAYS = 7


async def ensure_index() -> None:
    """Create the (actor_id, ts) compound index + a TTL index on `ts`
    (7 days). Safe to call multiple times — MongoDB is idempotent."""
    try:
        await db.gps_pings.create_index([("actor_id", 1), ("ts", -1)])
        await db.gps_pings.create_index([("tenant_id", 1), ("group", 1), ("ts", -1)])
        await db.gps_pings.create_index(
            "ts_expiry", expireAfterSeconds=PING_TTL_DAYS * 86400,
        )
    except Exception:  # noqa: BLE001
        # Race-condition on multi-worker boot — safe to ignore.
        pass


async def record_ping(*, tenant_id: str, actor_id: str, group: str,
                        lat: float, lng: float,
                        heading: Optional[float] = None,
                        source: Optional[str] = None) -> None:
    """Persist one GPS ping. Called from any actor-facing endpoint."""
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return
    now = datetime.now(timezone.utc)
    await db.gps_pings.insert_one({
        "id":        new_id(),
        "tenant_id": tenant_id,
        "actor_id":  actor_id,
        "group":     group,
        "lat":       float(lat),
        "lng":       float(lng),
        "heading":   heading,
        "source":    source,
        "ts":        now.isoformat(),
        # Bare datetime column purely for the TTL index; Mongo needs an
        # actual BSON date to expire the row.
        "ts_expiry": now,
    })


async def actor_track(actor_id: str, tenant_id: str,
                        since_hours: int = 24,
                        limit: int = 500) -> list[dict]:
    """Return the actor's GPS trail, newest last, ready to feed straight
    into a Leaflet polyline. Points are already filtered to the caller's
    tenant so cross-tenant leakage is impossible."""
    cutoff = (datetime.now(timezone.utc)
                - timedelta(hours=max(1, min(since_hours, 24 * PING_TTL_DAYS)))).isoformat()
    rows = await db.gps_pings.find(
        {"tenant_id": tenant_id, "actor_id": actor_id, "ts": {"$gte": cutoff}},
        {"_id": 0, "lat": 1, "lng": 1, "ts": 1, "heading": 1, "source": 1},
    ).sort("ts", 1).to_list(length=max(1, min(limit, 2000)))
    return rows
