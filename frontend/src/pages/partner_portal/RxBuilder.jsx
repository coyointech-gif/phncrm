import React, { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Prescription, Heartbeat, Flask, ClipboardText, Plus, Trash, FloppyDisk, SealCheck, FilePdf, ClockCounterClockwise, ArrowLeft, Warning } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { MasterSearch } from "./PartnerStock";
import { VisitHistory } from "../../components/partner/VisitHistory";
import { DatePick } from "../../components/partner/DatePick";
import { RxDocuments } from "../../components/partner/RxDocuments";
import { useRxFavs, FavChips, TestSuggest } from "../../components/partner/RxFavs";
import { PushPin } from "@phosphor-icons/react";

const TESTS = ["Complete Blood Count (CBC)", "Fasting Blood Sugar (FBS)", "HbA1c", "Lipid Profile", "Serum Creatinine", "Thyroid Profile (T3, T4, TSH)", "Liver Function Test", "Urine Routine", "ECG (Resting)", "Chest X-Ray (PA View)"];
const FREQ = ["1-0-0", "0-0-1", "1-0-1", "1-1-1", "0-1-0", "SOS"];
const ROUTES = ["oral", "topical", "inhalation", "iv", "im", "sc", "ophthalmic", "nasal"];
const inp = "w-full h-9 px-2.5 rounded-lg border border-[#E5E7EB] bg-white text-[13px]";
const area = "w-full px-3 py-2 rounded-xl border border-[#E5E7EB] text-[13px]";
const EMPTY = { complaints: "", symptoms: [], findings: "", diagnosis: "", history: "", allergies: [], medicines: [], tests: [], advice: "", lifestyle: "", diet: "", precautions: "", followup_date: "", request_pharmacy: true, request_lab: true };

const Chips = ({ list, onChange, testid, tone = "#F3F4F6", placeholder }) => {
  const [v, setV] = useState("");
  return (
    <div className="flex flex-wrap gap-1.5 items-center rounded-xl border border-[#E5E7EB] p-1.5" data-testid={testid}>
      {list.map((x) => <span key={x} className="px-2 py-0.5 rounded-md text-[12px] inline-flex items-center gap-1" style={{ background: tone }}>{x}
        <button type="button" onClick={() => onChange(list.filter((y) => y !== x))} aria-label={`Remove ${x}`}>×</button></span>)}
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder} className="flex-1 min-w-[100px] text-[13px] outline-none px-1" data-testid={`${testid}-input`}
        onKeyDown={(e) => { if (e.key === "Enter" && v.trim()) { e.preventDefault(); if (!list.includes(v.trim())) onChange([...list, v.trim()]); setV(""); } }} />
    </div>
  );
};

export default function RxBuilder() {
  const { bid } = useParams();
  const nav = useNavigate();
  const [d, setD] = useState(null);
  const [f, setF] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(false);
  const { favs, pin, unpin, pinnedOf } = useRxFavs();
  const load = () => partnerApi.get(`/service-partners/me/care/consults/${bid}/rx-builder`).then((r) => {
    setD(r.data);
    const src = r.data.final || r.data.draft || {};
    setF({ ...EMPTY, allergies: r.data.health.allergies || [], history: r.data.health.history || "", complaints: r.data.booking.reason || "", ...Object.fromEntries(Object.entries(src).filter(([k]) => k in EMPTY)) });
  }).catch((e) => { if (e.response?.status === 403) setDenied(true); else { setDenied("err"); toast.error(fmtPartnerErr(e)); } });
  useEffect(() => { load(); }, [bid]); // eslint-disable-line react-hooks/exhaustive-deps
  if (denied === "err") return <AutoShell title="Digital Prescription Builder" testid="rx-builder"><div className="text-sm text-[#6B7280]" data-testid="rx-load-error">This consultation could not be opened. Go back and try again.</div></AutoShell>;
  if (denied) return <AutoShell title="Digital Prescription Builder" testid="rx-builder"><div className="max-w-md rounded-2xl border bg-white p-6" data-testid="rx-access-denied"><div className="font-semibold">Doctors only</div><p className="text-sm text-[#6B7280] mt-1">Only the doctor can write prescriptions. OP desk staff can manage the queue and check-ins.</p></div></AutoShell>;
  if (!d) return <AutoShell title="Digital Prescription Builder" testid="rx-builder"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  const final = !!d.final;
  const set = (p) => setF((s) => ({ ...s, ...p }));
  const addFavMed = (m) => { if (f.medicines.some((x) => x.name === m.name)) return toast.info(`${m.name} is already added`); set({ medicines: [...f.medicines, { route: "oral", dose: "1-0-1", food: "after", days: 5, qty: 10, ...m }] }); };
  const addTest = (t) => { if (!f.tests.includes(t)) set({ tests: [...f.tests, t] }); };
  const med = (i, p) => set({ medicines: f.medicines.map((m, j) => (j === i ? { ...m, ...p } : m)) });
  const addMed = (m) => set({ medicines: [...f.medicines, { name: m.name, strength: m.strength, generic: m.generic_names || "", medicine_id: m.id, route: m.route || "oral", dose: "1-0-1", food: "after", days: 5, qty: 10, category: m.schedule || null }] });
  const body = () => ({ ...f, followup_date: f.followup_date || null, medicines: f.medicines.map((m) => ({ ...m, days: m.days === "" ? null : +m.days, qty: m.qty === "" ? null : +m.qty })) });
  const draft = async () => { setBusy(true); try { await partnerApi.put(`/service-partners/me/care/consults/${bid}/rx-draft`, f); toast.success("Draft saved"); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); } };
  const finalize = async () => {
    if (!f.diagnosis.trim()) return toast.error("Add a diagnosis first");
    if (!window.confirm("Finalise and digitally sign this prescription? It will be sent to the patient's Rescigo profile.")) return;
    setBusy(true);
    try { await partnerApi.post(`/service-partners/me/care/consults/${bid}/prescription`, body()); toast.success("Prescription signed and shared with the patient"); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  const pdf = async () => { try { const { data } = await partnerApi.get(`/service-partners/me/care/rx/${d.final.id}/pdf`, { responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); } catch { toast.error("Couldn't open the PDF"); } };
  const b = d.booking, v = b.vitals || {};
  const versions = [...d.versions, ...(final ? [{ version: "Final", action: "Digitally signed", at: d.final.created_at, by: d.final.doctor_name }] : [])];
  return (
    <AutoShell title="Digital Prescription Builder" subtitle="Create and issue secure digital prescriptions with investigations, advice and follow-up." testid="rx-builder">
      <div className="bg-white rounded-2xl border p-4 mb-4 flex flex-wrap gap-6 items-center" data-testid="rx-patient">
        <div><div className="font-bold text-lg">{b.patient_name || d.customer?.name || "Patient"}</div><div className="text-xs text-[#6B7280]">{d.customer?.mr_no ? `MR ${d.customer.mr_no}` : "Walk-in"}{d.customer?.phone ? ` · ${d.customer.phone}` : ""}</div></div>
        <div className="text-sm"><div className="text-[#6B7280] text-xs">Age / Gender</div>{b.patient_age || "—"} {b.patient_gender ? `/ ${b.patient_gender}` : ""}</div>
        <div className="text-sm"><div className="text-[#6B7280] text-xs">Consultation</div>{b.slot_date || "Today"} · {b.no}</div>
        <span className="px-3 py-1 rounded-lg bg-[#FEE2E2] text-[#B91C1C] text-xs font-bold">{b.mode === "teleconsult" ? "VIDEO" : b.mode === "instant" ? "INSTANT" : "OP"}</span>
        <button type="button" onClick={() => nav(-1)} className="ml-auto h-10 px-4 rounded-xl border text-sm font-semibold inline-flex items-center gap-1" data-testid="rx-back"><ArrowLeft size={15} />Back</button>
      </div>
      <VisitHistory bid={bid} canRepeat={!final} onRepeat={(ms) => { set({ medicines: [...f.medicines, ...ms.filter((m) => !f.medicines.some((x) => x.name === m.name)).map((m) => ({ ...m }))] }); toast.success("Medicines added — review doses before signing"); }} />
      <fieldset disabled={final} className="grid xl:grid-cols-[300px_1fr_320px] gap-4">
        <div className="space-y-4">
          <Panel title="Clinical Details" icon={ClipboardText} testid="rx-clinical">
            <div className="px-5 pb-4 space-y-2 text-[12.5px] font-semibold">
              <label>Chief complaints *<textarea rows={2} value={f.complaints} onChange={(e) => set({ complaints: e.target.value })} className={area} data-testid="rx-complaints" /></label>
              <div>Symptoms<Chips list={f.symptoms} onChange={(x) => set({ symptoms: x })} testid="rx-symptoms" placeholder="Type & press Enter" /></div>
              <label>Clinical observations<textarea rows={2} value={f.findings} onChange={(e) => set({ findings: e.target.value })} className={area} data-testid="rx-findings" /></label>
              <label>Diagnosis *<input value={f.diagnosis} onChange={(e) => set({ diagnosis: e.target.value })} className={inp} placeholder="e.g. Essential Hypertension (I10)" data-testid="rx-diagnosis" /></label>
              <label>Medical history<textarea rows={2} value={f.history} onChange={(e) => set({ history: e.target.value })} className={area} data-testid="rx-history" /></label>
              <div className="flex items-center gap-1 text-[#B91C1C]"><Warning size={14} />Allergies</div><Chips list={f.allergies} onChange={(x) => set({ allergies: x })} testid="rx-allergies" tone="#FEE2E2" placeholder="e.g. Penicillin" />
            </div>
          </Panel>
          <Panel title="Vitals" icon={Heartbeat} testid="rx-vitals">
            <div className="px-5 pb-4 grid grid-cols-3 gap-2 text-center text-xs">
              {[["BP", v.bp], ["Pulse", v.pulse], ["Temp", v.temp], ["SpO₂", v.spo2], ["Weight", v.weight], ["Height", v.height]].map(([l, x]) => <div key={l} className="rounded-xl border py-2"><div className="text-[#6B7280]">{l}</div><div className="font-bold text-base">{x || "—"}</div></div>)}
            </div>
          </Panel>
        </div>
        <div className="space-y-4">
          <Panel title="Medicine Prescription" icon={Prescription} testid="rx-medicines">
            <div className="px-5 pb-2 space-y-2"><MasterSearch cat="medicines" onPick={addMed} testid="rx-med-search" placeholder="Add medicine — search brand, generic or barcode from the Rescigo master" />
              {!final && <FavChips kind="medicine" favs={favs} onAdd={addFavMed} unpin={unpin} testid="rx-med-favs" />}</div>
            <div className="overflow-x-auto px-3 pb-3">
              <table className="w-full text-[12.5px]"><thead className="text-[11px] text-[#6B7280]"><tr>{["#", "Medicine", "Strength", "Frequency", "Route", "Food", "Days", "Qty", ""].map((h) => <th key={h} className="text-left px-1.5 py-1">{h}</th>)}</tr></thead>
                <tbody>{f.medicines.map((m, i) => (
                  <tr key={i} className="border-t" data-testid={`rx-med-row-${i}`}>
                    <td className="px-1.5">{i + 1}</td><td className="px-1.5 py-1.5 min-w-[140px]"><div className="font-semibold">{m.name}</div>{m.generic && <div className="text-[11px] text-[#6B7280]">{m.generic}</div>}</td>
                    <td className="px-1.5 w-24"><input value={m.strength || ""} onChange={(e) => med(i, { strength: e.target.value })} className={inp} aria-label="Strength" data-testid={`rx-med-strength-${i}`} /></td>
                    <td className="px-1.5 w-24"><select value={m.dose || ""} onChange={(e) => med(i, { dose: e.target.value })} className={inp} aria-label="Frequency" data-testid={`rx-med-dose-${i}`}>{FREQ.map((x) => <option key={x}>{x}</option>)}</select></td>
                    <td className="px-1.5 w-24"><select value={m.route || "oral"} onChange={(e) => med(i, { route: e.target.value })} className={inp} aria-label="Route" data-testid={`rx-med-route-${i}`}>{ROUTES.map((x) => <option key={x}>{x}</option>)}</select></td>
                    <td className="px-1.5 w-24"><select value={m.food || ""} onChange={(e) => med(i, { food: e.target.value })} className={inp} aria-label="Food" data-testid={`rx-med-food-${i}`}><option value="after">After food</option><option value="before">Before food</option><option value="">Any time</option></select></td>
                    <td className="px-1.5 w-16"><input type="number" min={0} value={m.days ?? ""} onChange={(e) => med(i, { days: e.target.value })} className={inp} aria-label="Days" data-testid={`rx-med-days-${i}`} /></td>
                    <td className="px-1.5 w-16"><input type="number" min={0} value={m.qty ?? ""} onChange={(e) => med(i, { qty: e.target.value })} className={inp} aria-label="Quantity" data-testid={`rx-med-qty-${i}`} /></td>
                    <td className="whitespace-nowrap"><button type="button" onClick={() => { const pd = pinnedOf("medicine", m.name); pd ? unpin(pd.id) : pin("medicine", m.name, m); }} aria-label="Pin medicine" title="Pin for quick use" data-testid={`rx-med-pin-${i}`} className="mr-1"><PushPin size={15} weight={pinnedOf("medicine", m.name) ? "fill" : "regular"} className="text-[#E11D2A]" /></button>
                      <button type="button" onClick={() => set({ medicines: f.medicines.filter((_, j) => j !== i) })} aria-label="Remove medicine" data-testid={`rx-med-del-${i}`}><Trash size={15} className="text-[#DC2626]" /></button></td>
                  </tr>))}
                  {!f.medicines.length && <tr><td colSpan={9} className="text-center py-5 text-[#9CA3AF]">Search above to add medicines.</td></tr>}
                </tbody></table>
            </div>
          </Panel>
          <div className="grid md:grid-cols-2 gap-4">
            <Panel title="Investigations / Tests" icon={Flask} testid="rx-tests">
              <div className="px-5 pb-4 space-y-1.5 text-[13px]">
                {[...TESTS, ...f.tests.filter((t) => !TESTS.includes(t))].map((t) => <label key={t} className="flex items-center gap-2"><input type="checkbox" checked={f.tests.includes(t)} data-testid={`rx-test-${t.replace(/\W+/g, "-").toLowerCase()}`}
                  onChange={(e) => set({ tests: e.target.checked ? [...f.tests, t] : f.tests.filter((x) => x !== t) })} /><span className="flex-1">{t}</span>
                  <button type="button" onClick={(e) => { e.preventDefault(); const pd = pinnedOf("test", t); pd ? unpin(pd.id) : pin("test", t); }} aria-label={`Pin ${t}`} data-testid={`rx-test-pin-${t.replace(/\W+/g, "-").toLowerCase()}`}><PushPin size={13} weight={pinnedOf("test", t) ? "fill" : "regular"} className="text-[#E11D2A]" /></button></label>)}
                {!final && <FavChips kind="test" favs={favs} onAdd={(x) => addTest(x.name)} unpin={unpin} testid="rx-test-favs" />}
                <div className="pt-1"><TestSuggest onAdd={addTest} inp={inp} /></div>
              </div>
            </Panel>
            <Panel title="Doctor Advice" icon={ClipboardText} testid="rx-advice-panel">
              <div className="px-5 pb-4 space-y-2 text-[12.5px] font-semibold">
                {[["lifestyle", "Lifestyle recommendations"], ["diet", "Dietary instructions"], ["precautions", "Precautions"], ["advice", "Special instructions"]].map(([k, l]) => <label key={k}>{l}<textarea rows={2} value={f[k]} onChange={(e) => set({ [k]: e.target.value })} className={area} data-testid={`rx-${k}`} /></label>)}
                <label>Follow-up date<DatePick value={f.followup_date || ""} onChange={(v) => set({ followup_date: v })} testid="rx-followup" placeholder="No follow-up" className="w-full" /></label>
              </div>
            </Panel>
          </div>
        </div>
        <div className="space-y-4">
          <Panel title="Prescription Summary" icon={Prescription} testid="rx-summary">
            <div className="px-5 pb-4 text-sm space-y-1.5">
              <div className="flex justify-between"><span>Prescription</span><b data-testid="rx-no">{d.final?.rx_no || "Not issued yet"}</b></div>
              <div className="flex justify-between"><span>Status</span><span className={`px-2 rounded-md text-xs font-bold ${final ? "bg-[#DCFCE7] text-[#166534]" : "bg-[#FEF3C7] text-[#92400E]"}`} data-testid="rx-status">{final ? "Signed" : "Draft"}</span></div>
              <div className="flex justify-between"><span>Medicines / Tests</span><b>{f.medicines.length} / {f.tests.length}</b></div>
            </div>
          </Panel>
          <Panel title="Service Requests" icon={Flask} testid="rx-requests">
            <div className="px-5 pb-4 space-y-2 text-sm">
              {[["request_pharmacy", "Request pharmacy quotation", "Pharmacies can see the medicines when the patient shares their mobile/MR number"], ["request_lab", "Request laboratory services", "Labs can see the tests the same way"]].map(([k, l, s]) => (
                <label key={k} className="flex items-start gap-2"><input type="checkbox" checked={f[k]} onChange={(e) => set({ [k]: e.target.checked })} className="mt-1" data-testid={`rx-${k}`} /><span><b>{l}</b><br /><span className="text-xs text-[#6B7280]">{s}</span></span></label>))}
            </div>
          </Panel>
          <Panel title="Version & Audit Trail" icon={ClockCounterClockwise} testid="rx-audit">
            <ol className="px-5 pb-4 space-y-2 text-[12.5px]">
              {versions.length === 0 && <li className="text-[#9CA3AF]">No drafts saved yet.</li>}
              {versions.map((x, i) => <li key={i} className="border-l-2 border-[#E11D2A] pl-2"><b>{x.version} — {x.action}</b><div className="text-[#6B7280]">{new Date(x.at).toLocaleString("en-IN")} · {x.by}</div></li>)}
            </ol>
          </Panel>
        </div>
      </fieldset>
      <div className="sticky bottom-0 mt-4 bg-white/95 backdrop-blur border rounded-2xl p-3 flex flex-wrap gap-2 justify-end">
        {!final && <button type="button" onClick={draft} disabled={busy} className="h-11 px-5 rounded-xl border font-semibold inline-flex items-center gap-2" data-testid="rx-save-draft"><FloppyDisk size={17} />Save Draft</button>}
        {!final && <button type="button" onClick={finalize} disabled={busy} className="h-11 px-5 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center gap-2" data-testid="rx-finalize"><SealCheck size={17} />Sign & Finalise</button>}
        {final && <button type="button" onClick={pdf} className="h-11 px-5 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold inline-flex items-center gap-2" data-testid="rx-pdf"><FilePdf size={17} />Download PDF</button>}
        {final && <span className="self-center text-sm text-[#166534]" data-testid="rx-shared">Shared with the patient's Rescigo profile</span>}
      </div>
      {final && <RxDocuments rx={d.final} onChanged={load} />}
    </AutoShell>
  );
}
