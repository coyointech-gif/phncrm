/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";

const Card = ({ title, children, testid }) => (
  <div className="rounded-xl border border-[#E5E2D9] bg-white p-4" data-testid={testid}>
    <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] font-semibold mb-3">{title}</div>{children}
  </div>
);
const Tog = ({ k, s, set, label }) => (
  <label className="flex items-center justify-between text-sm py-1.5 border-b border-[#F0ECE3]">
    <span>{label}</span>
    <input type="checkbox" checked={!!s[k]} onChange={(e) => set({ ...s, [k]: e.target.checked })} data-testid={`care-set-${k}`} />
  </label>
);
const Num = ({ k, s, set, label, sub }) => (
  <label className="flex items-center justify-between text-sm py-1.5 border-b border-[#F0ECE3]">
    <span>{label}{sub && <span className="block text-[11px] text-[#8A8780]">{sub}</span>}</span>
    <input type="number" value={s[k] ?? ""} onChange={(e) => set({ ...s, [k]: +e.target.value })} className="w-20 h-8 px-2 border rounded text-right" data-testid={`care-set-${k}`} />
  </label>
);

function Settings() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/crm/care/settings").then((r) => setS(r.data)).catch((e) => toast.error(formatApiError(e))); }, []);
  if (!s) return null;
  const save = async () => {
    try { const { data } = await api.put("/crm/care/settings", s); setS(data); toast.success("Care settings saved"); } catch (e) { toast.error(formatApiError(e)); }
  };
  const list = (k) => (s[k] || []).join(", ");
  const setList = (k, v) => setS({ ...s, [k]: v.split(",").map((x) => x.trim()).filter(Boolean) });
  return (
    <div className="grid lg:grid-cols-3 gap-4">
      <Card title="Services" testid="care-settings-services">
        <Tog k="op_enabled" s={s} set={setS} label="Clinic OP booking" />
        <Tog k="tele_enabled" s={s} set={setS} label="Teleconsult (video)" />
        <Tog k="instant_enabled" s={s} set={setS} label="Consult now (instant)" />
        <Tog k="pay_at_clinic" s={s} set={setS} label="Allow pay at clinic" />
        <Tog k="tv_enabled" s={s} set={setS} label="Waiting-room TV displays" />
        <Tog k="refill_enabled" s={s} set={setS} label="Refill reminders" />
        <Tog k="op_whatsapp" s={s} set={setS} label="WhatsApp for OP alerts" />
        <div className="text-xs mt-3">Consult-now specialties</div>
        <input value={list("instant_specialties")} onChange={(e) => setList("instant_specialties", e.target.value)} className="w-full mt-1 p-2 border rounded text-xs" data-testid="care-set-instant_specialties" />
      </Card>
      <Card title="Timings & rules" testid="care-settings-rules">
        <Num k="instant_wait_min" s={s} set={setS} label="Max instant wait (min)" sub="Auto-refund after this" />
        <Num k="followup_days" s={s} set={setS} label="Free follow-up chat (days)" />
        <Num k="call_limit_min" s={s} set={setS} label="Call length limit (min)" />
        <Num k="refill_days_before" s={s} set={setS} label="Refill reminder (days before)" />
        <div className="text-xs mt-3">Blocked medicine categories for teleconsults</div>
        <input value={list("blocked_tele_categories")} onChange={(e) => setList("blocked_tele_categories", e.target.value)} className="w-full mt-1 p-2 border rounded text-xs" data-testid="care-set-blocked" />
        <div className="text-xs mt-3">Video provider</div>
        <select value={s.video_provider} onChange={(e) => setS({ ...s, video_provider: e.target.value })} className="w-full mt-1 p-2 border rounded text-sm" data-testid="care-set-video_provider">
          <option value="builtin">Built-in browser video (no account)</option>
          <option value="paid">Paid video service (needs Rescigo account — not connected yet)</option>
        </select>
        {s.video_provider === "paid" && <div className="text-[11px] text-amber-700 mt-1">The paid provider isn't connected yet; calls keep using built-in video.</div>}
      </Card>
      <Card title="Commission & GST" testid="care-settings-money">
        {["pharmacy", "lab", "doctor"].map((k) => (
          <label key={k} className="flex items-center justify-between text-sm py-1.5 border-b border-[#F0ECE3] capitalize">{k} commission %
            <input type="number" value={s.commission?.[k] ?? 0} onChange={(e) => setS({ ...s, commission: { ...s.commission, [k]: +e.target.value } })} className="w-20 h-8 px-2 border rounded text-right" data-testid={`care-set-commission-${k}`} />
          </label>
        ))}
        <Tog k="gst_enabled" s={s} set={setS} label="GST on commission" />
        <Num k="gst_rate" s={s} set={setS} label="GST rate %" />
        <Num k="gateway_fee_pct" s={s} set={setS} label="Payment gateway fee %" sub="Deducted from app (online) payments before settlement" />
        <div className="text-[11px] text-[#8A8780] mt-2">GST applies to the commission amount only.</div>
      </Card>
      <Card title="Emergency OP" testid="care-settings-emergency">
        <Tog k="walkin_enabled" s={s} set={setS} label="Walk-in OP" />
        <Tog k="emergency_enabled" s={s} set={setS} label="Enable Emergency OP" />
        <Tog k="clinical_override" s={s} set={setS} label="Clinical priority override" />
        <Tog k="emergency_fee_enabled" s={s} set={setS} label="Optional fast-track fee" />
        <Num k="emergency_fee" s={s} set={setS} label="Default fast-track fee (₹)" sub="Doctors can request their own; you approve" />
        <Num k="emergency_limit" s={s} set={setS} label="Emergency tickets / doctor / day" sub="0 = no limit" />
        <label className="flex items-center justify-between text-sm py-1.5 opacity-60" data-testid="paid-queue-jump"><span>Paid queue jump<span className="block text-[11px]">Always OFF — emergency priority is clinical, never purchased</span></span><input type="checkbox" checked={false} disabled readOnly /></label>
      </Card>
      <div className="lg:col-span-3"><button onClick={save} className="h-10 px-5 rounded bg-[#B91C1C] text-white text-sm font-medium" data-testid="care-settings-save">Save care settings</button></div>
    </div>
  );
}

function Board() {
  const [b, setB] = useState(null), [rp, setRp] = useState(null);
  useEffect(() => {
    const t = () => api.get("/crm/care/board").then((r) => setB(r.data)).catch(() => {});
    t(); api.get("/crm/care/reports").then((r) => setRp(r.data)).catch(() => {});
    const id = setInterval(t, 15000); return () => clearInterval(id);
  }, []);
  if (!b) return null;
  const K = [["Doctors online", b.doctors_online], ["Instant waiting", b.instant_waiting.length], ["Calls in progress", b.calls_in_progress], ["Clinic sessions", b.clinic_sessions],
    ["No-shows today", b.no_shows_today], ["Pending quotes", b.pending_quotes], ["E-Rx issued", b.erx_total], ["Refunds", b.refunds]];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="care-board">
        {K.map(([l, v]) => <div key={l} className="rounded-xl border bg-white p-3"><div className="text-[11px] text-[#8A8780]">{l}</div><div className="text-2xl font-semibold" data-testid={`board-${l.toLowerCase().replace(/\W+/g, "-")}`}>{v}</div></div>)}
      </div>
      {rp && (
        <Card title="Reports" testid="care-reports">
          <div className="grid md:grid-cols-3 gap-3 text-sm">
            <div><b>By type:</b> {Object.entries(rp.by_type).map(([k, v]) => `${k} ${v}`).join(" · ") || "—"}</div>
            <div><b>No-show rate:</b> {rp.no_show_rate}% · <b>Avg instant wait:</b> {rp.avg_instant_wait_min ?? "—"} min</div>
            <div><b>E-Rx:</b> {rp.erx_issued} issued · {rp.erx_converted} converted to orders</div>
          </div>
          {rp.ratings.length > 0 && <div className="mt-2 text-xs">Ratings: {rp.ratings.map((r) => <span key={r.doctor} className={`mr-3 ${r.low ? "text-red-700 font-semibold" : ""}`}>{r.doctor} {r.avg}★ ({r.count})</span>)}</div>}
        </Card>
      )}
    </div>
  );
}

function Settlements() {
  const [d, setD] = useState(null);
  const load = () => api.get("/crm/care/settlements").then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const paid = async (r) => {
    try { await api.post("/crm/care/settlements/paid", { partner_id: r.partner_id, amount: r.balance, ref: "manual" }); toast.success(r.balance >= 0 ? `Marked ${r.name} paid` : `Marked commission collected from ${r.name}`); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  if (!d) return null;
  return (
    <Card title="Settlements" testid="care-settlements">
      <table className="w-full text-sm">
        <thead className="text-[11px] text-[#8A8780] text-left"><tr><th>Partner</th><th>Type</th><th>Gross</th><th>Commission</th><th>GST</th><th>Gateway</th><th>Rescigo owes</th><th>Partner owes</th><th>Settled</th><th>Balance</th><th /></tr></thead>
        <tbody>{d.rows.map((r) => (
          <tr key={r.partner_id} className="border-t" data-testid={`settle-${r.partner_id}`}>
            <td className="py-2">{r.name}</td><td className="capitalize">{r.kind}</td><td>₹{r.gross}</td><td>₹{r.commission}</td><td>₹{r.gst}</td><td>₹{r.gateway_fee || 0}</td><td>₹{r.owed_to_partner || 0}</td><td>₹{r.owed_by_partner}</td>
            <td className="text-xs text-[#8A8780]">₹{r.settled || 0}{r.payout && <div>{r.payout.paid_at?.slice(0, 10)}</div>}</td>
            <td className={`font-semibold ${r.balance < 0 ? "text-[#B91C1C]" : r.balance > 0 ? "text-green-700" : "text-[#8A8780]"}`} data-testid={`settle-amt-${r.partner_id}`}>{r.balance < 0 ? `Collect ₹${-r.balance}` : r.balance > 0 ? `Pay ₹${r.balance}` : "Nothing due"}</td>
            <td>{r.balance !== 0 && <button onClick={() => paid(r)} className="text-xs underline text-[#B91C1C]" data-testid={`settle-paid-${r.partner_id}`}>{r.balance < 0 ? "Mark collected" : "Mark paid"}</button>}</td>
          </tr>
        ))}</tbody>
      </table>
      {d.rows.length === 0 && <div className="text-xs text-[#8A8780]">No paid orders or consults yet.</div>}
    </Card>
  );
}

function Refund() {
  const [no, setNo] = useState(""), [why, setWhy] = useState("");
  const go = async () => {
    try {
      const r = await api.post(`/crm/care/bookings/${encodeURIComponent(no.trim())}/refund`, { reason: why });
      toast.success(`Refunded ₹${r.data.amount} to wallet`); setNo(""); setWhy("");
    } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Card title="Manual consult refund" testid="care-refund">
      <div className="flex gap-2">
        <input value={no} onChange={(e) => setNo(e.target.value)} placeholder="Booking no. (RSG-DOC-…)" className="flex-1 h-9 px-2 border rounded text-sm" data-testid="care-refund-no" />
        <input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Reason" className="flex-1 h-9 px-2 border rounded text-sm" data-testid="care-refund-reason" />
        <button onClick={go} className="h-9 px-4 rounded bg-[#B91C1C] text-white text-sm" data-testid="care-refund-btn">Refund</button>
      </div>
    </Card>
  );
}

/** Health Operations → Care (OP + teleconsult): settings, live board, reports, settlements, refunds. */
export default function CareOpsTab() {
  const [v, setV] = useState("board");
  return (
    <div className="space-y-4" data-testid="care-ops-tab">
      <div className="flex gap-2">
        {[["board", "Live board"], ["settings", "Settings"], ["doctors", "Doctor verification"], ["features", "Feature switches"], ["approvals", "Approvals"], ["settle", "Settlements"], ["refund", "Refunds"]].map(([k, l]) => (
          <button key={k} onClick={() => setV(k)} className={`h-8 px-3 rounded-full text-xs ${v === k ? "bg-[#B91C1C] text-white" : "bg-white border"}`} data-testid={`care-sub-${k}`}>{l}</button>
        ))}
      </div>
      {v === "board" && <Board />}{v === "settings" && <Settings />}{v === "settle" && <Settlements />}{v === "doctors" && <DoctorsVerify />}{v === "features" && <FeatureSwitches />}{v === "approvals" && <Approvals />}{v === "refund" && <Refund />}
    </div>
  );
}

const VST = ["draft", "submitted", "under_review", "info_required", "verified", "rejected", "suspended", "expired"];

export function DoctorsVerify() {
  const [rows, setRows] = useState(null);
  const [f, setF] = useState("");
  const load = () => api.get("/crm/care/doctors", { params: f ? { status: f } : {} }).then((r) => setRows(r.data.doctors)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [f]);
  const decide = async (pid, status) => {
    const reason = ["rejected", "suspended", "info_required"].includes(status) ? window.prompt("Reason") : null;
    if (["rejected", "suspended", "info_required"].includes(status) && !reason) return;
    try { await api.post(`/crm/care/doctors/${pid}/verify`, { status, reason }); toast.success(`Marked ${status.replace("_", " ")}`); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const open = async (pid, path) => {
    try { const { data } = await api.get(`/crm/care/doctors/${pid}/document`, { params: { path }, responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); }
    catch { toast.error("Couldn't open the document"); }
  };
  return (
    <Card title="Doctor verification" testid="care-doctors">
      <select value={f} onChange={(e) => setF(e.target.value)} className="h-8 px-2 border rounded text-xs mb-3" data-testid="doctors-filter"><option value="">All statuses</option>{VST.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
      {(rows || []).map((d) => (
        <div key={d.id} className="border-t py-3 text-sm" data-testid={`doc-verify-${d.id}`}>
          <div className="flex flex-wrap items-center gap-2"><b>{d.name}</b><span className="text-xs text-[#8A8780]">{d.specialty || "—"} · {d.city || ""}</span>
            <span className={`px-2 py-0.5 rounded text-[11px] ${d.verification_status === "verified" ? "bg-green-100 text-green-800" : "bg-[#F4F4F5]"}`}>{d.verification_status.replace("_", " ")}</span></div>
          <div className="text-xs mt-1">Licence: {d.licence?.council || "—"} · {d.licence?.reg_no || "—"} {d.licence?.valid_till ? `· valid till ${d.licence.valid_till}` : ""}
            {d.licence?.cert_path && <button onClick={() => open(d.id, d.licence.cert_path)} className="ml-2 underline" data-testid={`doc-cert-${d.id}`}>View certificate</button>}</div>
          <div className="text-xs">Qualifications: {(d.qualifications || []).map((q, i) => <span key={i} className="mr-2">{q.degree}{q.year ? ` (${q.year})` : ""}{q.cert_path && <button onClick={() => open(d.id, q.cert_path)} className="ml-1 underline">doc</button>}</span>)}</div>
          <div className="flex flex-wrap gap-1 mt-2">{["under_review", "verified", "info_required", "rejected", "suspended", "expired"].map((s) => (
            <button key={s} onClick={() => decide(d.id, s)} className={`h-7 px-2 rounded text-[11px] border ${s === "verified" ? "bg-[#16A34A] text-white border-[#16A34A]" : ""}`} data-testid={`doc-${s}-${d.id}`}>{s.replace("_", " ")}</button>))}</div>
        </div>
      ))}
      {rows && !rows.length && <div className="text-xs text-[#8A8780]">No doctors.</div>}
    </Card>
  );
}

export function FeatureSwitches() {
  const [g, setG] = useState(null);
  const [pid, setPid] = useState("");
  const [pf, setPf] = useState(null);
  useEffect(() => { api.get("/crm/care/features").then((r) => setG(r.data.global)).catch((e) => toast.error(formatApiError(e))); }, []);
  const setGlobal = async (k, on) => { try { const { data } = await api.put("/crm/care/features", { flags: { [k]: on } }); setG(data.global); toast.success("Saved"); } catch (e) { toast.error(formatApiError(e)); } };
  const loadP = async () => { try { const { data } = await api.get("/crm/care/features", { params: { partner_id: pid.trim() } }); setPf(data.partner); } catch (e) { toast.error(formatApiError(e)); } };
  const setPartner = async (k, on) => { try { const { data } = await api.put("/crm/care/features", { flags: { [k]: on } }, { params: { partner_id: pid.trim() } }); setPf(data.partner); toast.success("Saved"); } catch (e) { toast.error(formatApiError(e)); } };
  if (!g) return null;
  return (
    <Card title="Feature switches" testid="care-features">
      <div className="text-xs text-[#8A8780] mb-2">Global OFF disables a feature for everyone; Global ON makes it available and each partner can be switched off. Custom domain, white-label and multi-branch are off by default and can be switched on for a single partner.</div>
      <div className="flex gap-2 mb-3"><input value={pid} onChange={(e) => setPid(e.target.value)} placeholder="Partner ID for partner-level switches (optional)" className="flex-1 h-8 px-2 border rounded text-xs" data-testid="features-partner-id" />
        <button onClick={loadP} className="h-8 px-3 rounded border text-xs" data-testid="features-load-partner">Load partner</button></div>
      <table className="w-full text-sm"><thead className="text-[11px] text-[#8A8780] text-left"><tr><th>Feature</th><th>Global</th>{pf && <th>Partner</th>}{pf && <th>Effective</th>}</tr></thead>
        <tbody>{Object.entries(g).map(([k, v]) => (
          <tr key={k} className="border-t"><td className="py-1.5">{v.label}</td>
            <td><input type="checkbox" checked={v.on} onChange={(e) => setGlobal(k, e.target.checked)} data-testid={`feat-global-${k}`} /></td>
            {pf && <td><select value={pf[k].partner == null ? "" : pf[k].partner ? "on" : "off"} onChange={(e) => setPartner(k, e.target.value === "" ? null : e.target.value === "on")} className="h-7 px-1 border rounded text-xs" data-testid={`feat-partner-${k}`}>
              <option value="">Follow global</option><option value="on">On</option><option value="off">Off</option></select></td>}
            {pf && <td className={pf[k].on ? "text-green-700" : "text-[#8A8780]"}>{pf[k].on ? "ON" : "OFF"}</td>}</tr>
        ))}</tbody></table>
    </Card>
  );
}

export function Approvals() {
  const [rows, setRows] = useState(null);
  const [st, setSt] = useState("pending");
  const load = () => api.get("/crm/care/approvals", { params: st ? { status: st } : {} }).then((r) => setRows(r.data.approvals)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [st]);
  const decide = async (id, approve) => {
    const reason = approve ? null : window.prompt("Reason for rejecting");
    if (!approve && !reason) return;
    try { await api.post(`/crm/care/approvals/${id}`, { approve, reason }); toast.success(approve ? "Approved" : "Rejected"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const fmt = (v) => (v == null ? "—" : typeof v === "object" ? Object.entries(v).map(([k, x]) => `${k}:${x}`).join(", ") : String(v));
  return (
    <Card title="Approvals & audit trail" testid="care-approvals">
      <div className="flex gap-1 mb-3">{[["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]].map(([k, l]) => <button key={k} onClick={() => setSt(k)} className={`h-7 px-3 rounded-full text-xs ${st === k ? "bg-[#B91C1C] text-white" : "border"}`} data-testid={`appr-tab-${k || "all"}`}>{l}</button>)}</div>
      {(rows || []).map((a) => (
        <div key={a.id} className="border-t py-2 text-sm" data-testid={`appr-${a.id}`}>
          <div className="flex justify-between"><b className="capitalize">{a.type.replace(/_/g, " ")} · {a.partner_name}</b><span className="text-xs capitalize">{a.status}</span></div>
          <div className="text-xs text-[#555]">Before: {fmt(a.before)} → After: {fmt(a.after)}</div>
          <div className="text-[11px] text-[#8A8780]">Requested by {a.requested_by} · {a.requested_at?.slice(0, 16).replace("T", " ")}{a.decided_by ? ` · decided by ${a.decided_by} ${a.decided_at?.slice(0, 16).replace("T", " ")}` : ""}{a.reason ? ` · "${a.reason}"` : ""}</div>
          {a.status === "pending" && <div className="flex gap-2 mt-1"><button onClick={() => decide(a.id, true)} className="h-7 px-3 rounded bg-[#16A34A] text-white text-xs" data-testid={`appr-approve-${a.id}`}>Approve</button><button onClick={() => decide(a.id, false)} className="h-7 px-3 rounded border text-xs" data-testid={`appr-reject-${a.id}`}>Reject</button></div>}
        </div>
      ))}
      {rows && !rows.length && <div className="text-xs text-[#8A8780]">Nothing here.</div>}
    </Card>
  );
}
