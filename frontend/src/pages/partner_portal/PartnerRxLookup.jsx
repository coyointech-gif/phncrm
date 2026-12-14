import React, { useState } from "react";
import { toast } from "sonner";
import { MagnifyingGlass, Pill, Flask, UserCircle } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { FillDialog } from "../../components/partner/FillDialog";
import { LabBookDialog } from "../../components/partner/LabBookDialog";

export default function PartnerRxLookup() {
  const [q, setQ] = useState("");
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [fill, setFill] = useState(null);
  const [book, setBook] = useState(null);
  const find = async (e) => {
    e?.preventDefault();
    setBusy(true);
    try { setD((await partnerApi.post("/service-partners/me/rx-lookup", { query: q })).data); } catch (err) { setD(null); toast.error(fmtPartnerErr(err)); } finally { setBusy(false); }
  };
  const I = d?.kind === "lab" ? Flask : Pill;
  return (
    <AutoShell title="Patient Prescriptions" subtitle="Ask the patient for their mobile or MR number to see prescriptions meant for you." testid="partner-rx-lookup">
      <Panel>
        <form onSubmit={find} className="p-5 flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[240px]"><MagnifyingGlass size={18} className="absolute left-3 top-3.5 text-[#9CA3AF]" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Mobile number or MR number (e.g. MR0000123)" className="w-full h-12 pl-10 pr-3 rounded-xl border border-[#E5E7EB] text-[15px]" data-testid="rxl-input" /></div>
          <button type="submit" disabled={q.trim().length < 4 || busy} className="h-12 px-6 rounded-xl bg-[#E11D2A] text-white font-semibold disabled:opacity-50" data-testid="rxl-search">{busy ? "Searching…" : "Find prescriptions"}</button>
        </form>
        <p className="px-5 pb-4 text-xs text-[#6B7280]">{"Pharmacies see only medicines and labs see only tests, from the last 6 months. Every lookup is recorded."}</p>
      </Panel>
      {d && (
        <div className="mt-4 space-y-3" data-testid="rxl-result">
          <div className="flex items-center gap-3 bg-white rounded-2xl border p-4"><UserCircle size={40} className="text-[#E11D2A]" />
            <div><div className="font-bold text-lg" data-testid="rxl-patient">{d.patient.name}</div><div className="text-sm text-[#6B7280]">MR {d.patient.mr_no} · {d.patient.phone}</div></div></div>
          {d.prescriptions.length === 0 && <div className="bg-white rounded-2xl border p-6 text-center text-sm text-[#6B7280]" data-testid="rxl-empty">No {d.kind === "lab" ? "test" : "medicine"} prescriptions in the last 6 months.</div>}
          {d.prescriptions.map((r) => (
            <Panel key={r.id} title={`${r.rx_no} · ${new Date(r.date).toLocaleDateString("en-IN")}`} icon={I} testid={`rxl-rx-${r.rx_no}`}
              extra={<div className="flex items-center gap-3"><span className="text-sm text-[#6B7280]">Dr. {(r.doctor_name || "").replace(/^Dr\.?\s*/i, "")}{r.registration_no ? ` · Reg ${r.registration_no}` : ""}</span>
                {d.kind === "lab" && (r.lab_booking
                  ? <span className="px-2 py-1 rounded-md bg-[#DCFCE7] text-[#15803D] text-xs font-bold" data-testid={`rxl-booked-${r.rx_no}`}>Booked · {r.lab_booking.no} · {r.lab_booking.paid ? "Paid" : "Awaiting payment"}{r.lab_booking.here ? "" : " (other lab)"}</span>
                  : <button type="button" onClick={() => setBook(r)} className="h-9 px-4 rounded-xl bg-[#E11D2A] text-white text-sm font-semibold" data-testid={`rxl-book-${r.rx_no}`}>Book test slot</button>)}
                {d.kind === "pharmacy" && (r.fill_status === "ordered"
                  ? <span className="px-2 py-1 rounded-md bg-[#DCFCE7] text-[#15803D] text-xs font-bold" data-testid={`rxl-filled-${r.rx_no}`}>Filled · {r.order_no}</span>
                  : <>{r.fill_status === "quoted" && r.filled_here && <span className="px-2 py-1 rounded-md bg-[#FEF3C7] text-[#B45309] text-xs font-bold" data-testid={`rxl-quoted-${r.rx_no}`}>Price sent ₹{r.quote_amount} · awaiting patient</span>}
                  <button type="button" onClick={() => setFill(r)} className="h-9 px-4 rounded-xl bg-[#E11D2A] text-white text-sm font-semibold" data-testid={`rxl-fill-${r.rx_no}`}>{r.fill_status === "quoted" && r.filled_here ? "Update price" : "Fill"}</button></>)}</div>}>
              <table className="w-full text-sm mx-2 mb-3"><tbody>
                {r.items.map((m, i) => <tr key={i} className="border-t"><td className="px-3 py-2 font-semibold">{m.strength && !m.name.toLowerCase().includes(m.strength.split(" ")[0].toLowerCase()) ? `${m.name} ${m.strength}` : m.name}</td>
                  {d.kind === "pharmacy" && <><td className="px-3">{m.dose || "—"}</td><td className="px-3">{m.food ? `${m.food} food` : ""}</td><td className="px-3">{m.days ? `${m.days} days` : ""}</td><td className="px-3">{m.qty ? `Qty ${m.qty}` : ""}</td><td className="px-3 text-[#6B7280]">{m.unit_price ? `₹${m.unit_price}` : ""}</td></>}
                  {d.kind === "lab" && <td className="px-3 text-[#6B7280]">{m.test_id ? `₹${m.price}` : <span className="text-[#B45309]">Not in your test list</span>}</td>}</tr>)}
              </tbody></table>
            </Panel>
          ))}
        </div>
      )}
      {book && <LabBookDialog rx={book} onClose={() => setBook(null)} onDone={() => { setBook(null); find(); }} />}
      {fill && <FillDialog rx={fill} onClose={() => setFill(null)} onDone={() => { setFill(null); find(); }} />}
    </AutoShell>
  );
}
