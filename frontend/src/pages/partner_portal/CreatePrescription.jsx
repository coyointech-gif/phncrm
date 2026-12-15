import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Prescription, MagnifyingGlass, UserPlus } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const inp = "w-full h-10 px-3 rounded-xl border text-sm";

/** /service-partner/care/prescribe — write a prescription for any patient, found or added by mobile number. */
export default function CreatePrescription() {
  const nav = useNavigate();
  const [phone, setPhone] = useState("");
  const [found, setFound] = useState(null);
  const [p, setP] = useState({ name: "", age: "", gender: "" });
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(null);
  useEffect(() => { partnerApi.get("/service-partners/me").then(r => setDenied(r.data.user?.role === "op_desk" || r.data.partner?.subcategory !== "doctor")).catch(() => setDenied(false)); }, []);
  useEffect(() => {
    const d = phone.replace(/\D/g, "");
    if (d.length !== 10) { setFound(null); return undefined; }
    const t = setTimeout(() => partnerApi.get("/service-partners/me/care/queue/patient", { params: { phone: d } }).then(r => setFound(r.data.patients || [])).catch(() => setFound([])), 300);
    return () => clearTimeout(t);
  }, [phone]);
  const start = async () => {
    setBusy(true);
    try {
      const r = await partnerApi.post("/service-partners/me/care/quick-rx", { phone, name: p.name, age: p.age === "" ? null : Number(p.age), gender: p.gender || null });
      nav(`/service-partner/care/rx/${r.data.booking_id}`);
    } catch (e) { toast.error(fmtPartnerErr(e)); setBusy(false); }
  };
  if (denied === null) return <AutoShell title="Create Prescription" testid="create-prescription"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  if (denied) return <AutoShell title="Create Prescription" testid="create-prescription"><div className="max-w-md rounded-2xl border bg-white p-6" data-testid="rx-access-denied"><div className="font-semibold">Doctors only</div><p className="text-sm text-[#6B7280] mt-1">Only the doctor can write prescriptions. OP desk staff can manage the queue and check-ins.</p></div></AutoShell>;
  return (
    <AutoShell title="Create Prescription" subtitle="Write a prescription for any patient — no booking needed" testid="create-prescription">
      <div className="grid lg:grid-cols-[1fr_360px] gap-4 max-w-5xl">
        <Panel title="Find or add the patient" icon={MagnifyingGlass}>
          <label className="text-sm font-semibold">Patient mobile number
            <input value={phone} onChange={e => setPhone(e.target.value)} placeholder="10-digit mobile" inputMode="numeric" className={inp + " mt-1"} data-testid="qrx-phone"/></label>
          {found && found.length > 0 && <div className="mt-3 space-y-1.5" data-testid="qrx-found">
            <div className="text-xs text-[#6B7280]">Pick the patient</div>
            {found.map((x, i) => <button key={i} type="button" onClick={() => setP({ name: x.name || "", age: x.age ?? "", gender: x.gender || "" })} data-testid={`qrx-pick-${i}`}
              className={`w-full text-left px-3 py-2 rounded-xl border text-sm transition-colors ${p.name === x.name ? "border-[#E11D2A] bg-[#FFF1F2]" : "hover:border-[#14213D]"}`}>
              <b>{x.name}</b> <span className="text-xs text-[#6B7280]">· {x.source}{x.age ? ` · ${x.age}y` : ""}</span></button>)}
          </div>}
          {found && found.length === 0 && <div className="mt-3 text-xs text-[#6B7280] inline-flex items-center gap-1" data-testid="qrx-new"><UserPlus size={14}/>New patient — a health profile and MR number are created automatically.</div>}
          <div className="grid sm:grid-cols-3 gap-2 mt-4">
            <input value={p.name} onChange={e => setP({ ...p, name: e.target.value })} placeholder="Patient name" className={inp} data-testid="qrx-name"/>
            <input value={p.age} onChange={e => setP({ ...p, age: e.target.value.replace(/\D/g, "").slice(0, 3) })} placeholder="Age" className={inp} data-testid="qrx-age"/>
            <select value={p.gender} onChange={e => setP({ ...p, gender: e.target.value })} className={inp} data-testid="qrx-gender"><option value="">Gender</option><option value="male">Male</option><option value="female">Female</option><option value="other">Other</option></select>
          </div>
          <button disabled={busy || phone.replace(/\D/g, "").length !== 10 || !p.name.trim()} onClick={start} data-testid="qrx-start"
            className="mt-4 h-11 px-5 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center gap-2 disabled:opacity-50 hover:bg-[#C81623] transition-colors"><Prescription size={18}/>{busy ? "Opening…" : "Start prescription"}</button>
        </Panel>
        <Panel title="What you get" icon={Prescription}>
          <ul className="text-sm text-[#374151] space-y-2 list-disc pl-4">
            <li>Medicine search with auto-suggest from the Rescigo master</li>
            <li>Pin medicines and tests you use often, and one-tap add your frequent ones</li>
            <li>Separate medicine prescription and lab test order PDFs once you sign</li>
            <li>The patient sees it in their app; pharmacies and labs find it by mobile or MR number</li>
          </ul>
        </Panel>
      </div>
    </AutoShell>
  );
}
