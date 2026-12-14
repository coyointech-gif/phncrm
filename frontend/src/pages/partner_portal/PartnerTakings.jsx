import React, { useEffect, useState } from "react";
import { format, subDays, parseISO } from "date-fns";
import { Money, Storefront, DeviceMobile, Bank, Receipt, Scales, FileArrowDown } from "@phosphor-icons/react";
import { AutoShell, Panel, Stat } from "../../components/partner/PartnerShell";
import { DatePick, istToday } from "../../components/partner/DatePick";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const rs = (n) => `₹${(+n || 0).toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`;
const RANGES = [[1, "Day"], [7, "7 days"], [30, "30 days"]];
const LABEL = { cash: "Cash", upi: "UPI", card: "Card", wallet: "Rescigo wallet", netbanking: "Net banking", online: "Online (other)", other_online: "Other online" };

const Lines = ({ data, keys, testid }) => (
  <div className="px-5 pb-4 space-y-2 text-sm" data-testid={testid}>
    {keys.filter((k) => k === "total" || data[k] || ["cash", "upi", "card"].includes(k)).map((k) => (
      <div key={k} className={`flex justify-between ${k === "total" ? "border-t pt-2 font-bold" : ""}`} data-testid={`${testid}-${k}`}>
        <span className={k === "total" ? "" : "text-[#4B5563]"}>{k === "total" ? "Total" : LABEL[k]}</span><span className="font-semibold">{rs(data[k])}</span>
      </div>))}
  </div>
);

const months = () => { const out = []; const [y, m] = istToday().split("-").map(Number); for (let i = 0; i < 12; i++) { const d = new Date(y, m - 1 - i, 1); out.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`); } return out; };

const Statement = () => {
  const [month, setMonth] = useState(istToday().slice(0, 7));
  const [s, setS] = useState(null);
  useEffect(() => { partnerApi.get("/service-partners/me/statement", { params: { month } }).then((r) => setS(r.data)).catch(() => setS(null)); }, [month]);
  const pdf = async () => {
    try { const { data } = await partnerApi.get("/service-partners/me/statement.pdf", { params: { month }, responseType: "blob" });
      const a = document.createElement("a"); a.href = URL.createObjectURL(data); a.download = `Rescigo-statement-${month}.pdf`; a.click(); } catch { /* shown below */ }
  };
  return (
    <Panel title="Monthly payout statement" icon={FileArrowDown} testid="tk-statement" className="mt-4"
      extra={<div className="flex gap-2"><select value={month} onChange={(e) => setMonth(e.target.value)} className="h-10 px-3 rounded-xl border text-sm" data-testid="tk-st-month">
        {months().map((m) => <option key={m} value={m}>{format(parseISO(`${m}-01`), "MMMM yyyy")}</option>)}</select>
        <button type="button" onClick={pdf} className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white text-sm font-semibold inline-flex items-center gap-1" data-testid="tk-st-download"><FileArrowDown size={16} />Download PDF</button></div>}>
      {s && <div className="px-5 pb-4 grid sm:grid-cols-3 lg:grid-cols-6 gap-3 text-sm">
        {[["Collected", rs(s.totals.gross)], ["Fees", rs(s.totals.commission + s.totals.gst + s.totals.gateway_fee)], ["Your earnings", rs(s.totals.partner_net)],
          ["Settlement", `${s.settlement < 0 ? "− " : ""}${rs(Math.abs(s.settlement))}`], ["Settled", rs(s.settled)], [s.balance < 0 ? "Balance you owe" : "Balance due to you", rs(Math.abs(s.balance))]].map(([l, v]) => (
          <div key={l} className="rounded-xl bg-[#F9FAFB] p-3" data-testid={`tk-st-${l.toLowerCase().replace(/\W+/g, "-")}`}><div className="text-xs text-[#6B7280]">{l}</div><div className="font-bold text-base">{v}</div></div>))}
      </div>}
    </Panel>
  );
};

export default function PartnerTakings() {
  const [day, setDay] = useState(istToday());
  const [err, setErr] = useState(null);
  const [days, setDays] = useState(1);
  const [d, setD] = useState(null);
  useEffect(() => {
    const start = days === 1 ? day : format(subDays(parseISO(day), days - 1), "yyyy-MM-dd");
    partnerApi.get("/service-partners/me/takings", { params: { day: start, days } }).then((r) => { setD(r.data); setErr(null); }).catch((e) => setErr(fmtPartnerErr(e)));
  }, [day, days]);
  const t = d?.totals || {};
  const owe = d && d.settlement < 0;
  return (
    <AutoShell title="Daily Takings" subtitle="Money collected at your counter and through the Rescigo app, with commission and settlement." testid="partner-takings">
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <DatePick value={day} onChange={(v) => v && setDay(v)} testid="tk-date" past />
        {RANGES.map(([n, l]) => <button key={n} type="button" onClick={() => setDays(n)} className={`h-10 px-4 rounded-xl border text-sm font-semibold transition-colors ${days === n ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-white"}`} data-testid={`tk-range-${n}`}>{l}</button>)}
        {days > 1 && <span className="text-xs text-[#6B7280]">ending {format(parseISO(day), "d MMM yyyy")}</span>}
      </div>
      {err ? <div className="bg-white rounded-2xl border p-8 text-center text-sm text-[#6B7280]" data-testid="tk-error">{err}</div> : !d ? <div className="text-sm text-[#6B7280]">Loading…</div> : <>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
          <Stat icon={Money} label="Total collected" value={rs(t.gross)} tone="red" testid="tk-gross" />
          <Stat icon={Storefront} label="At counter" value={rs(d.counter.total)} tone="amber" testid="tk-counter" />
          <Stat icon={DeviceMobile} label="Paid in app" value={rs(d.app.total)} tone="blue" testid="tk-app" />
          <Stat icon={Receipt} label="Transactions" value={d.count} tone="green" testid="tk-count" />
        </div>
        <div className="grid lg:grid-cols-3 gap-4 mb-4">
          <Panel title="By payment method" icon={Bank} testid="tk-methods"><Lines data={{ ...d.by_method, total: t.gross }} keys={["cash", "upi", "card", "wallet", "other_online", "total"]} testid="tk-m" /></Panel>
          <Panel title="At your counter" icon={Storefront} testid="tk-counter-panel"><Lines data={d.counter} keys={["cash", "upi", "card", "total"]} testid="tk-c" /></Panel>
          <Panel title="Paid in the app" icon={DeviceMobile} testid="tk-app-panel"><Lines data={d.app} keys={["upi", "card", "wallet", "netbanking", "online", "total"]} testid="tk-a" /></Panel>
        </div>
        <Panel title="Commission & settlement" icon={Scales} testid="tk-settlement">
          <div className="px-5 pb-5 grid md:grid-cols-2 gap-6 text-sm">
            <div className="space-y-2">
              <div className="flex justify-between"><span>Gross collected</span><b>{rs(t.gross)}</b></div>
              <div className="flex justify-between text-[#4B5563]"><span>Rescigo commission ({d.rates.commission_pct}%)</span><span data-testid="tk-commission">− {rs(t.commission)}</span></div>
              <div className="flex justify-between text-[#4B5563]"><span>GST on commission</span><span data-testid="tk-gst">− {rs(t.gst)}</span></div>
              <div className="flex justify-between text-[#4B5563]"><span>Payment gateway fee ({d.rates.gateway_fee_pct}% on app payments)</span><span data-testid="tk-gateway">− {rs(t.gateway_fee)}</span></div>
              <div className="flex justify-between border-t pt-2 font-bold"><span>Your earnings</span><span data-testid="tk-net">{rs(t.partner_net)}</span></div>
            </div>
            <div className="space-y-2">
              <div className="flex justify-between"><span>Rescigo holds for you (app payments, after fees)</span><b data-testid="tk-owed-to">{rs(t.owed_to_partner)}</b></div>
              <div className="flex justify-between"><span>You owe Rescigo (commission + GST on counter money)</span><b data-testid="tk-owed-by">{rs(t.owed_by_partner)}</b></div>
              <div className={`rounded-xl p-4 mt-2 ${owe ? "bg-[#FEF2F2] text-[#B91C1C]" : "bg-[#F0FDF4] text-[#15803D]"}`} data-testid="tk-net-settlement">
                <div className="text-xs font-semibold uppercase tracking-wide">Net settlement</div>
                <div className="text-2xl font-extrabold">{rs(Math.abs(d.settlement))}</div>
                <div className="text-xs">{owe ? "You pay Rescigo — adjusted against your next payout" : "Rescigo pays you in the next settlement"}</div>
              </div>
            </div>
          </div>
        </Panel>
        <Statement />
        <Panel title={`Transactions (${d.rows.length})`} icon={Receipt} testid="tk-rows" className="mt-4">
          <div className="overflow-x-auto px-2 pb-3">
            <table className="w-full text-sm"><thead className="text-xs text-[#6B7280]"><tr>{["Time", "Ref", "Patient", "Where", "Method", "Amount", "Fees", "Your share"].map((h) => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr></thead>
              <tbody>
                {d.rows.map((r) => (
                  <tr key={r.ref} className="border-t" data-testid={`tk-row-${r.ref}`}>
                    <td className="px-3 py-2 whitespace-nowrap">{new Date(r.at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                    <td className="px-3 font-semibold">{r.ref}{r.rx_no && <div className="text-xs text-[#6B7280] font-normal">{r.rx_no}</div>}</td>
                    <td className="px-3">{r.who || "—"}</td>
                    <td className="px-3"><span className={`px-2 py-0.5 rounded-md text-xs font-semibold ${r.channel === "app" ? "bg-[#EFF6FF] text-[#2563EB]" : "bg-[#FFFBEB] text-[#B45309]"}`}>{r.channel === "app" ? "App" : "Counter"}</span></td>
                    <td className="px-3">{LABEL[r.method] || r.method}</td><td className="px-3 font-semibold">{rs(r.amount)}</td>
                    <td className="px-3 text-[#6B7280]" title={`Commission ${rs(r.commission)} · GST ${rs(r.gst)} · Gateway ${rs(r.gateway_fee)}`}>{rs(r.commission + r.gst + r.gateway_fee)}</td><td className="px-3 font-semibold">{rs(r.partner_net)}</td>
                  </tr>))}
                {!d.rows.length && <tr><td colSpan={8} className="text-center py-8 text-[#9CA3AF]" data-testid="tk-empty">No payments in this period.</td></tr>}
              </tbody></table>
          </div>
        </Panel>
      </>}
    </AutoShell>
  );
}
