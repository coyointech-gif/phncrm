"""Management reports · evidence-bound AI narrative (Claude Opus 5.5 via Emergent LLM key)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re

from emergentintegrations.llm.chat import LlmChat, StreamDone, TextDelta, UserMessage

log = logging.getLogger(__name__)
MODEL = ("anthropic", "claude-opus-5-5")
TOPICS = ["overall_performance", "financial_concerns", "service_bottlenecks", "customer_risks", "staff_exceptions"]
SYSTEM = (
    "You are a management analyst for Rescigo Health (waste-collection hygiene + healthcare services, Kerala, INR). "
    "You receive VERIFIED report metrics as JSON. Rules: use ONLY numbers present in the JSON; never invent amounts, "
    "complaints, causes, trends or blame individual employees unless a per-employee figure is in the data; if data is "
    "missing say so. Every insight must cite metric keys and periods (day, day_prev, week, week_prev, mtd, mtd_prev, now). "
    "Evening reports are provisional. Reply with JSON only."
)
SHAPE = ('{"headline": "one sentence", "insights": [{"topic": "<one of ' + "|".join(TOPICS) + '>", "text": "...", '
         '"evidence": [{"metric": "<key>", "period": "<period>"}]}], "actions": [{"action": "...", "team": "Finance|Operations|'
         'Support|HR|Management", "evidence": [{"metric": "<key>", "period": "<period>"}]}]}  — max 7 insights, exactly 5 actions.')


def _compact(report: dict) -> dict:
    out = {"type": report["kind"], "provisional": report["kind"] == "evening", "period": report["periods"]["day"],
           "alerts": report["alerts"], "sections": {}}
    for s in report["sections"]:
        out["sections"][s["key"]] = {"kpis": {k["key"]: {f: k.get(f) for f in ("label", "unit", "day", "day_prev", "week", "week_prev",
                                                                                  "mtd", "mtd_prev", "now") if k.get(f) is not None}
                                              for k in s["kpis"]},
                                     "warnings": s["warnings"], "unavailable": s["unavailable"]}
    return out


def _valid(items: list, keys: set) -> list:
    ok = []
    for it in items or []:
        ev = [e for e in it.get("evidence") or [] if isinstance(e, dict) and e.get("metric") in keys]
        if ev and (it.get("text") or it.get("action")):
            ok.append({**it, "evidence": ev})
    return ok


async def analyse(report: dict, focus: str = "") -> dict:
    key = os.environ.get("EMERGENT_LLM_KEY")
    if not key:
        return {"status": "unavailable", "reason": "AI key not configured"}
    data = _compact(report)
    keys = {k for s in data["sections"].values() for k in s["kpis"]} | {a["metric"] for a in report["alerts"]}
    prompt = f"Report data:\n{json.dumps(data, default=str)}\n\n{('Management focus: ' + focus[:300]) if focus else ''}\nReturn: {SHAPE}"
    chat = LlmChat(api_key=key, session_id=f"mgmt-report-{report['id']}", system_message=SYSTEM).with_model(*MODEL)
    try:
        async def run():
            buf = []
            async for ev in chat.stream_message(UserMessage(text=prompt)):
                if isinstance(ev, TextDelta):
                    buf.append(ev.content)
                elif isinstance(ev, StreamDone):
                    break
            return "".join(buf)
        text = await asyncio.wait_for(run(), timeout=180)
        m = re.search(r"\{.*\}", text, re.S)
        raw = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001
        log.warning("mgmt report AI failed: %s", e)
        return {"status": "failed", "reason": str(e)[:200]}
    ins, acts = _valid(raw.get("insights"), keys), _valid(raw.get("actions"), keys)
    dropped = len(raw.get("insights") or []) + len(raw.get("actions") or []) - len(ins) - len(acts)
    return {"status": "ok", "model": MODEL[1], "headline": str(raw.get("headline") or "")[:300], "insights": ins[:7],
            "actions": acts[:5], "dropped_unverified": dropped}
