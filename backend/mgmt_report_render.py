"""Management reports · HTML email, PDF and CSV renderers (from an immutable snapshot)."""
from __future__ import annotations

import csv
import io
from html import escape as e

RED, WHITE, BG, TXT, MUTED, OK = "#D71920", "#FFFFFF", "#F7F8FA", "#171A21", "#717782", "#17845B"
EXEC = ["inv_amount", "inv_count", "collected", "outstanding", "sr_created", "sr_completed", "sr_cancelled", "sr_closing",
        "w_kg_verified", "w_kg_billed", "hc_new", "cu_new", "tk_new", "tk_open", "ch_new", "ch_unanswered", "st_avg_pickups"]
ORDER = ["finance", "service_ops", "waste", "healthcare", "customers", "support", "staff", "system"]


def fmt(v, unit):
    if v is None:
        return "—"
    if unit == "text" or isinstance(v, str):
        return str(v)
    if unit == "inr":
        return f"₹{v:,.0f}" if abs(v) >= 100 else f"₹{v:,.2f}"
    if unit == "pct":
        return f"{v:.1f}%"
    if unit == "kg":
        return f"{v:,.1f} kg"
    if unit in ("hours", "minutes"):
        return f"{v:,.1f}{'h' if unit == 'hours' else 'm'}"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def delta(k, cur="day", prev="day_prev"):
    a, b = k.get(cur), k.get(prev)
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return "", MUTED
    if b == 0:
        return ("new" if a else "="), MUTED
    pct = 100 * (a - b) / abs(b)
    good = (pct >= 0) == (k.get("better", "up") == "up")
    return f"{'▲' if pct > 0 else '▼' if pct < 0 else ''}{abs(pct):.0f}%", OK if good or pct == 0 else RED


def all_kpis(r):
    return {k["key"]: k for s in r["sections"] for k in s["kpis"]}


def _kpi_rows(kpis):
    rows = []
    for k in kpis:
        if "now" in k:
            rows.append(f'<tr><td style="padding:6px 8px;border-bottom:1px solid #ECEEF2">{e(k["label"])}</td>'
                        f'<td colspan="3" style="padding:6px 8px;border-bottom:1px solid #ECEEF2;font-weight:700">{e(fmt(k["now"], k["unit"]))}</td></tr>')
            continue
        d, col = delta(k)
        rows.append(f'<tr><td style="padding:6px 8px;border-bottom:1px solid #ECEEF2">{e(k["label"])}</td>'
                    f'<td style="padding:6px 8px;border-bottom:1px solid #ECEEF2;font-weight:700">{e(fmt(k.get("day"), k["unit"]))} '
                    f'<span style="color:{col};font-size:11px">{e(d)}</span></td>'
                    f'<td style="padding:6px 8px;border-bottom:1px solid #ECEEF2">{e(fmt(k.get("week"), k["unit"]))}</td>'
                    f'<td style="padding:6px 8px;border-bottom:1px solid #ECEEF2">{e(fmt(k.get("mtd"), k["unit"]))}</td></tr>')
    head = (f'<tr style="color:{MUTED};font-size:11px;text-align:left"><th style="padding:6px 8px">Metric</th><th style="padding:6px 8px">Period · vs prev</th>'
            f'<th style="padding:6px 8px">Week</th><th style="padding:6px 8px">MTD</th></tr>')
    return f'<table role="presentation" width="100%" style="border-collapse:collapse;font-size:13px;table-layout:fixed;word-wrap:break-word">{head}{"".join(rows)}</table>'


def _table(t, limit=5):
    if not t["rows"]:
        return ""
    cols = [c for c in t["columns"] if c != "Link"]
    li = t["columns"].index("Link") if "Link" in t["columns"] else None
    body = ""
    for r in t["rows"][:limit]:
        cells = [x for i, x in enumerate(r) if i != li]
        first = e(str(cells[0]))
        if li is not None and str(r[li]).startswith("https://"):
            first = f'<a href="{e(str(r[li]))}" style="color:{RED};text-decoration:none">{first}</a>'
        body += "<tr>" + "".join(f'<td style="padding:5px 8px;border-bottom:1px solid #ECEEF2">{first if i == 0 else e(str(x))}</td>'
                                 for i, x in enumerate(cells)) + "</tr>"
    more = f'<div style="color:{MUTED};font-size:11px;padding:4px 8px">+{t["total_rows"] - limit} more in the PDF</div>' if t["total_rows"] > limit else ""
    head = "".join(f'<th style="padding:5px 8px;text-align:left;color:{MUTED};font-weight:600">{e(c)}</th>' for c in cols)
    return (f'<div style="font-weight:700;margin:14px 0 4px;font-size:13px">{e(t["title"])}</div>'
            f'<table role="presentation" width="100%" style="border-collapse:collapse;font-size:12px;table-layout:fixed;word-wrap:break-word"><tr>{head}</tr>{body}</table>{more}')


def _card(title, inner):
    return (f'<tr><td style="padding:0 10px 14px"><table role="presentation" width="100%" style="table-layout:fixed;word-wrap:break-word;background:{WHITE};border-radius:12px;'
            f'border:1px solid #ECEEF2"><tr><td style="padding:14px 12px"><div style="font-size:16px;font-weight:800;color:{TXT};'
            f'margin-bottom:8px">{e(title)}</div>{inner}</td></tr></table></td></tr>')


def _ai_html(ai):
    if not ai or ai.get("status") != "ok":
        return f'<p style="color:{MUTED};font-size:13px">AI analysis unavailable for this report{(" — " + e(ai.get("reason", ""))) if ai else ""}. All figures below are unaffected.</p>'
    ev = lambda it: ", ".join(f'{x["metric"]}·{x["period"]}' for x in it["evidence"])  # noqa: E731
    ins = "".join(f'<li style="margin-bottom:8px">{e(i["text"])}<div style="color:{MUTED};font-size:11px">Evidence: {e(ev(i))}</div></li>' for i in ai["insights"])
    act = "".join(f'<li style="margin-bottom:8px"><b>{e(a.get("team", ""))}:</b> {e(a["action"])}<div style="color:{MUTED};font-size:11px">Evidence: {e(ev(a))}</div></li>'
                  for a in ai["actions"])
    return (f'<p style="font-size:14px;font-weight:600;margin:0 0 10px">{e(ai.get("headline", ""))}</p><ul style="padding-left:18px;font-size:13px;margin:0">{ins}</ul>'
            f'<div style="font-weight:700;margin:12px 0 6px;font-size:13px">Top 5 management actions</div><ol style="padding-left:18px;font-size:13px;margin:0">{act}</ol>')


def render_html(r: dict) -> str:
    K = all_kpis(r)
    prov = r["kind"] == "evening"
    title = "Morning Management Report" if r["kind"] == "morning" else "Evening Management Debrief"
    p = r["periods"]["day"]
    sub = (f'{p["lo"]} (full day, IST)' if not prov else f'{p["lo"]} · 00:00 → {r["extracted_at"][11:16]} IST · PROVISIONAL')
    rev = f' · Revision {r["revision"]}' if r.get("revision", 1) > 1 else ""
    cells = ""
    for i, key in enumerate([k for k in EXEC if k in K]):
        k = K[key]
        v = k.get("now", k.get("day"))
        d, col = delta(k) if "now" not in k else ("now", MUTED)
        cells += (("<tr>" if i % 2 == 0 else "") + f'<td width="50%" style="padding:5px;vertical-align:top"><div style="background:{BG};border-radius:10px;padding:10px">'
                  f'<div style="font-size:11px;color:{MUTED}">{e(k["label"])}</div><div style="font-size:18px;font-weight:800;color:{TXT}">{e(fmt(v, k["unit"]))}</div>'
                  f'<div style="font-size:11px;color:{col}">{e(d)}{"" if "now" in k else " vs prev · MTD " + e(fmt(k.get("mtd"), k["unit"]))}</div></div></td>'
                  + ("</tr>" if i % 2 == 1 else ""))
    if not cells.endswith("</tr>"):
        cells += "</tr>"
    secs = {s["key"]: s for s in r["sections"]}
    body = _card("Executive summary" + (" (provisional)" if prov else ""), f'<table role="presentation" width="100%" style="table-layout:fixed">{cells}</table>')
    body += _card("AI management insights", _ai_html(r.get("ai")))
    for key in ORDER:
        s = secs.get(key)
        if not s:
            continue
        inner = _kpi_rows(s["kpis"]) + "".join(_table(t) for t in s["tables"][:3])
        notes = s["warnings"] + s["unavailable"]
        if notes:
            inner += "".join(f'<div style="color:{MUTED};font-size:11px;margin-top:6px">• {e(n)}</div>' for n in notes)
        body += _card(s["title"], inner)
    al = "".join(f'<li style="margin-bottom:4px"><b style="color:{RED}">{e(str(a["value"]))}</b> {e(a["label"])}</li>' for a in r["alerts"])
    body += _card("Critical pending actions", f'<ul style="padding-left:18px;font-size:13px;margin:0">{al or "<li>No critical alerts.</li>"}</ul>')
    base = r["base_url"]
    links = (f'<a href="{e(base)}/reports/management" style="color:{RED};font-weight:700">Open report history</a> · '
             f'<a href="{e(base)}/finance/invoice-analytics" style="color:{RED}">Invoice Analytics</a> · '
             f'<a href="{e(base)}/pricing/waste-report" style="color:{RED}">Waste Reports</a> · '
             f'<a href="{e(base)}/dashboard" style="color:{RED}">Superadmin dashboard</a>')
    body += _card("Full dashboard", f'<div style="font-size:13px">{links}</div>')
    return (f'<!doctype html><html><body style="margin:0;background:{BG};font-family:Arial,Helvetica,sans-serif;color:{TXT}">'
            f'<table role="presentation" width="100%" style="background:{BG}"><tr><td align="center">'
            f'<table role="presentation" width="100%" style="max-width:680px;table-layout:fixed;word-wrap:break-word">'
            f'<tr><td style="background:{RED};padding:22px 20px;color:{WHITE}"><div style="font-size:12px;letter-spacing:2px;font-weight:700">RESCIGO HEALTH</div>'
            f'<div style="font-size:22px;font-weight:800;margin-top:4px">{e(title)}</div><div style="font-size:13px;opacity:.9;margin-top:4px">{e(sub)}{e(rev)}</div></td></tr>'
            f'<tr><td style="height:16px"></td></tr>{body}'
            f'<tr><td style="padding:8px 20px 28px;color:{MUTED};font-size:11px">Report {e(r["id"][:8])} · definitions {e(r["definitions_version"])} · '
            f'data extracted {e(r["extracted_at"][:19])} IST. Sent by Rescigo Health to authorised management recipients. '
            f'Customer codes only; open records in the dashboard for details.</td></tr></table></td></tr></table></body></html>')


def render_csv(r: dict) -> str:
    from core import csv_safe_row
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["report_id", r["id"], "type", r["kind"], "period", r["periods"]["day"]["lo"], "revision", r.get("revision", 1),
                "extracted_at", r["extracted_at"], "definitions", r["definitions_version"]])
    w.writerow(["section", "metric", "label", "unit", "day", "day_prev", "week", "week_prev", "mtd", "mtd_prev", "now"])
    for s in r["sections"]:
        for k in s["kpis"]:
            w.writerow(csv_safe_row([s["key"], k["key"], k["label"], k["unit"], *[k.get(f) for f in
                                     ("day", "day_prev", "week", "week_prev", "mtd", "mtd_prev", "now")]]))
    for s in r["sections"]:
        for t in s["tables"]:
            w.writerow([])
            w.writerow(csv_safe_row([s["key"], t["title"]]))
            w.writerow(csv_safe_row(t["columns"]))
            for row in t["rows"]:
                w.writerow(csv_safe_row(row))
    return buf.getvalue()


def render_pdf(r: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], textColor=colors.HexColor(RED), fontSize=18, alignment=0)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=colors.HexColor(TXT), fontSize=13)
    sm = ParagraphStyle("sm", parent=ss["BodyText"], fontSize=8, textColor=colors.HexColor(MUTED))
    bd = ParagraphStyle("bd", parent=ss["BodyText"], fontSize=9)
    P = lambda t, s=bd: Paragraph(e(str(t)), s)  # noqa: E731
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    title = "Morning Management Report" if r["kind"] == "morning" else "Evening Management Debrief (provisional)"
    st = [P(f"RESCIGO HEALTH · {title}", h1),
          P(f'Period {r["periods"]["day"]["start"][:16]} → {r["periods"]["day"]["end"][:16]} IST · revision {r.get("revision", 1)} · '
            f'extracted {r["extracted_at"][:19]} · definitions {r["definitions_version"]} · report {r["id"]}', sm), Spacer(1, 6)]
    ts_ = TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BG)),
                      ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DADDE3")), ("VALIGN", (0, 0), (-1, -1), "TOP")])
    ai = r.get("ai") or {}
    st.append(P("AI management insights", h2))
    if ai.get("status") == "ok":
        st.append(P(ai.get("headline", "")))
        for i in ai["insights"]:
            st.append(P(f'• {i["text"]}  [evidence: {", ".join(x["metric"] + "·" + x["period"] for x in i["evidence"])}]'))
        for n, a in enumerate(ai["actions"], 1):
            st.append(P(f'{n}. {a.get("team", "")}: {a["action"]}'))
    else:
        st.append(P("AI analysis unavailable — figures are unaffected.", sm))
    secs = {s["key"]: s for s in r["sections"]}
    for key in ORDER:
        s = secs.get(key)
        if not s:
            continue
        st += [Spacer(1, 6), P(s["title"], h2)]
        rows = [["Metric", "Period", "Prev", "Week", "Prev wk", "MTD", "Prev MTD", "Now"]]
        for k in s["kpis"]:
            rows.append([P(k["label"])] + [fmt(k.get(f), k["unit"]) if f in k else "" for f in ("day", "day_prev", "week", "week_prev", "mtd", "mtd_prev", "now")])
        st.append(Table(rows, colWidths=[58 * mm] + [18 * mm] * 7, style=ts_, repeatRows=1))
        for t in s["tables"]:
            if not t["rows"]:
                continue
            st += [Spacer(1, 4), P(t["title"], bd)]
            st.append(Table([t["columns"]] + [[P(x, sm) for x in row] for row in t["rows"]], style=ts_, repeatRows=1))
        for n in s["warnings"] + s["unavailable"] + s["notes"]:
            st.append(P(f"• {n}", sm))
    st += [Spacer(1, 6), P("Critical alerts", h2)] + [P(f'{a["value"]} · {a["label"]}') for a in r["alerts"]]
    st += [Spacer(1, 6), P("KPI definitions", h2)] + [P(f"{k}: {v}", sm) for k, v in (r.get("definitions") or {}).items()]
    doc.build(st)
    return buf.getvalue()
