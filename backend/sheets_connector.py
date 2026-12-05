"""Emergent connector token helper + thin Google Sheets client."""
import os
import time
from datetime import datetime
from urllib.parse import quote

import httpx

CONNECTORS_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
_tokens: dict = {}


class ConnectorError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def connection_id() -> str:
    return os.environ["GOOGLE_SHEETS_CONNECTION_ID"]


async def provider_token(cid: str, fresh: bool = False) -> str:
    token, expires = _tokens.get(cid, ("", 0.0))
    if token and not fresh and time.time() < expires - 60:
        return token
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            CONNECTORS_BASE.rstrip("/") + "/connectors/v2/access-token",
            headers={"Authorization": f"Bearer {os.environ['EMERGENT_LLM_KEY']}"},
            json={"connection_id": cid},
        )
    body = r.json()
    if r.status_code != 200:
        raise ConnectorError(body.get("code", "provider_error"), body.get("message", r.text))
    _tokens[cid] = (body["access_token"], _expiry(body.get("expires_at")))
    return body["access_token"]


def _expiry(expires_at):
    try:
        return datetime.fromisoformat(expires_at.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return time.time() + 300


async def sheets_call(method: str, path: str, **kwargs) -> dict:
    """Call Sheets API; refresh token once on 401; raise on error."""
    import asyncio
    cid = connection_id()
    for attempt in range(6):
        for fresh in (False, True):
            token = await provider_token(cid, fresh=fresh)
            async with httpx.AsyncClient(timeout=120) as client:
                r = await client.request(method, SHEETS + path,
                                         headers={"Authorization": f"Bearer {token}"}, **kwargs)
            if r.status_code != 401:
                break
        if r.status_code not in (429, 500, 503) or attempt == 5:
            break
        await asyncio.sleep(min(65, 10 * (attempt + 1)))  # per-minute write quota resets every 60 s
    if r.status_code == 429:
        raise ConnectorError("provider_error", "Google Sheets is busy (too many writes per minute) — try again in a few minutes")
    if r.status_code >= 400:
        raise ConnectorError("provider_error", f"Sheets {r.status_code}: {r.text[:300]}")
    return r.json() if r.content else {}


def a1(tab: str, cell: str = "") -> str:
    rng = f"'{tab.replace(chr(39), chr(39) * 2)}'" + (f"!{cell}" if cell else "")
    return quote(rng, safe="")
