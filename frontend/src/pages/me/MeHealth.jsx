/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { custApi, formatErr } from "../../lib/customerApi";
import {
  Stethoscope, TestTube, ArrowLeft, Calendar, Clock, MapPin, Phone,
  ArrowRight, ShieldCheck, Hourglass, CheckCircle, XCircle,
  ArrowsClockwise, MagnifyingGlass, House, Star, CurrencyInr,
  Ambulance as AmbulanceIcon, Lightning, FileText, Download,
} from "@phosphor-icons/react";

const STATUS_META = {
  requested:   { Icon: Hourglass,        color: "#C9A227", lbl: "Awaiting" },
  confirmed:   { Icon: CheckCircle,      color: "#0B2B66", lbl: "Confirmed" },
  in_progress: { Icon: ArrowsClockwise,  color: "#C25D38", lbl: "In progress" },
  completed:   { Icon: ShieldCheck,      color: "#DC2626", lbl: "Completed" },
  cancelled:   { Icon: XCircle,          color: "#8A8780", lbl: "Cancelled" },
  no_show:     { Icon: XCircle,          color: "#7A2E18", lbl: "No-show" },
};

// =====================================================================
// Hub: /me/health  — three primary tiles
// =====================================================================
export function MeHealthHub() {
  return (
    <div className="font-body px-5 py-5" data-testid="me-health-hub">
      <div className="mb-5">
        <div className="text-[10px] uppercase tracking-[0.22em] text-gray-400 font-bold">Rescigo · Health</div>
        <h1 className="font-display font-black text-[26px] leading-tight tracking-tight text-[#111827] mt-1">
          Doctors, labs &amp; ambulances <span className="text-[#DC2626]">on demand.</span>
        </h1>
        <p className="text-[13px] text-gray-500 mt-1.5 leading-relaxed max-w-xl">
          Book teleconsult, schedule a home lab visit or call an ambulance —
          all from your unified Rescigo account.
        </p>
      </div>

      <section className="grid grid-cols-1 gap-3">
        <Tile to="/me/health/doctors" Icon={Stethoscope} color="#0B2B66"
              title="Doctor consultation" blurb="Teleconsult · clinic · home visits"/>
        <Tile to="/me/health/labs" Icon={TestTube} color="#DC2626"
              title="Lab tests" blurb="Home collection · digital reports"/>
        <Tile to="/me/health/ambulance" Icon={AmbulanceIcon} color="#7A2E18"
              title="Ambulance" blurb="Emergency · scheduled · ICU transport" red/>
      </section>

      <Link to="/me/health/bookings" data-testid="link-my-bookings"
             className="inline-flex items-center gap-1.5 text-xs text-[#0B2B66] hover:underline mt-2">
        <Calendar size={12}/> My health bookings <ArrowRight size={11}/>
      </Link>
    </div>
  );
}

function Tile({ to, Icon, color, title, blurb, red = false }) {
  return (
    <Link to={to} className="bg-white border border-[#E5E2D9] rounded-xl p-5 hover:shadow-sm hover:border-[#DC2626] transition-all relative overflow-hidden">
      {red && <span className="absolute top-2 right-2 text-[9px] uppercase tracking-[0.15em] text-[#7A2E18] bg-[#FCEEEA] px-1.5 py-0.5 rounded">SOS</span>}
      <Icon size={24} weight="duotone" color={color}/>
      <div className="font-heading text-lg mt-2.5" style={{ color }}>{title}</div>
      <div className="text-xs text-[#5C5A55] mt-1">{blurb}</div>
      <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mt-3 inline-flex items-center gap-1">
        Open <ArrowRight size={9}/>
      </div>
    </Link>
  );
}

// =====================================================================
// Doctor list /me/health/doctors
// =====================================================================
export function DoctorList() {
  const [doctors, setDoctors] = useState([]);
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("");
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const r = await custApi.get("/me/health/doctors", { params: { q: q || undefined, mode: mode || undefined } });
      setDoctors(r.data.doctors || []);
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };
  useEffect(() => { load(); }, [mode]);

  return (
    <div className="space-y-4 px-4 py-4" data-testid="doctor-list">
      <BackHeader to="/me/health" title="Doctor consultation"/>
      <div className="flex gap-2 flex-wrap">
        <div className="relative flex-1 min-w-[200px]">
          <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
          <input value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => e.key === "Enter" && load()}
                  placeholder="Search by name or specialty"
                  className="h-9 w-full pl-7 pr-3 border border-[#E5E2D9] rounded text-sm"/>
        </div>
        <select value={mode} onChange={e => setMode(e.target.value)}
                 className="h-9 border border-[#E5E2D9] rounded px-2 text-sm">
          <option value="">All modes</option>
          <option value="teleconsult">Teleconsult</option>
          <option value="clinic">Clinic visit</option>
          <option value="home">Home visit</option>
        </select>
      </div>

      {loading && <Skeleton/>}
      {!loading && doctors.length === 0 && (
        <div className="bg-white border border-dashed border-[#E5E2D9] rounded-xl p-10 text-center">
          <Stethoscope size={28} color="#8A8780"/>
          <div className="font-heading text-lg mt-2">No doctors yet</div>
          <p className="text-xs text-[#8A8780] mt-1">Check back soon — partners are onboarding.</p>
        </div>
      )}

      <div className="grid md:grid-cols-2 gap-3">
        {doctors.map(d => <DoctorCard key={d.id} doctor={d}/>)}
      </div>
    </div>
  );
}

function DoctorCard({ doctor }) {
  const p = doctor.profile || {};
  const cheapestFee = ["fee_teleconsult", "fee_clinic", "fee_home"]
    .map(k => p[k]).filter(v => v != null).sort((a, b) => a - b)[0];
  return (
    <Link to={`/me/health/doctors/${doctor.id}`} className="bg-white rounded-xl border border-[#E5E2D9] p-4 hover:border-[#DC2626] hover:shadow-sm transition-all">
      <div className="flex items-start gap-3">
        <div className="w-14 h-14 rounded-full bg-[#F0ECE3] grid place-items-center text-[#DC2626] flex-none">
          <Stethoscope size={20} weight="duotone"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-heading text-base text-[#1A1A1A] truncate">{doctor.name}</div>
          <div className="text-xs text-[#DC2626] font-medium">{p.specialty}</div>
          <div className="text-[11px] text-[#8A8780] mt-0.5 truncate">{p.qualifications || "—"}</div>
          <div className="flex items-center gap-3 mt-2 text-[11px] text-[#5C5A55]">
            {p.years_experience ? <span><Star size={10} weight="duotone"/> {p.years_experience} yrs</span> : null}
            {cheapestFee != null && <span><CurrencyInr size={10}/> from ₹{cheapestFee}</span>}
          </div>
          <div className="flex gap-1 mt-2">
            {p.fee_teleconsult != null && <Pill v="Tele" color="#0B2B66"/>}
            {p.fee_clinic != null && <Pill v="Clinic" color="#DC2626"/>}
            {p.fee_home != null && <Pill v="Home" color="#C25D38"/>}
          </div>
        </div>
      </div>
    </Link>
  );
}

function Pill({ v, color }) {
  return (
    <span className="text-[9px] uppercase tracking-[0.15em] px-1.5 py-0.5 rounded"
           style={{ color, border: `1px solid ${color}33`, background: `${color}0D` }}>
      {v}
    </span>
  );
}

// =====================================================================
// Doctor detail /me/health/doctors/:pid → pick mode + slot
// =====================================================================
export function DoctorDetail() {
  const { pid } = useParams();
  const nav = useNavigate();
  const [doctor, setDoctor] = useState(null);
  const [slotsData, setSlotsData] = useState({ days: [] });
  const [mode, setMode] = useState("");
  const [selSlot, setSelSlot] = useState(null);
  const [form, setForm] = useState({ chief_complaint: "", patient_name: "", patient_age: "", patient_gender: "", phone: "", address: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const r = await custApi.get("/me/health/doctors");
        const d = (r.data.doctors || []).find(x => x.id === pid);
        if (!d) { toast.error("Doctor not found"); nav("/me/health/doctors"); return; }
        setDoctor(d);
        // Auto-pick the first available mode
        const modes = ["teleconsult", "clinic", "home"].filter(m => d.profile[`fee_${m}`] != null);
        if (modes[0]) setMode(modes[0]);
      } catch (e) { toast.error(formatErr(e)); }
    })();
  }, [pid]);

  useEffect(() => {
    if (!doctor || !mode) return;
    custApi.get(`/me/health/doctors/${pid}/slots`, { params: { days: 7, mode } })
      .then(r => setSlotsData(r.data))
      .catch(e => toast.error(formatErr(e)));
  }, [doctor, mode]);

  if (!doctor) return <Skeleton/>;
  const p = doctor.profile;
  const fee = p[`fee_${mode}`];

  const book = async () => {
    if (!selSlot) { toast.error("Pick a slot first"); return; }
    setBusy(true);
    try {
      const r = await custApi.post("/me/health/doctors/book", {
        partner_id: pid, mode,
        slot_date: selSlot.date, slot_time: selSlot.time,
        chief_complaint: form.chief_complaint || null,
        patient_name: form.patient_name || null,
        patient_age: form.patient_age ? Number(form.patient_age) : null,
        patient_gender: form.patient_gender || null,
        phone: form.phone || null,
        address: form.address || null,
      });
      toast.success(`Booked ${r.data.no}`);
      nav("/me/health/bookings");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  return (
    <div className="space-y-4 px-4 py-4" data-testid="doctor-detail">
      <BackHeader to="/me/health/doctors" title={doctor.name}/>
      <div className="bg-white rounded-xl border border-[#E5E2D9] p-5">
        <div className="flex items-start gap-4">
          <div className="w-16 h-16 rounded-full bg-[#F0ECE3] grid place-items-center text-[#DC2626] flex-none">
            <Stethoscope size={26} weight="duotone"/>
          </div>
          <div className="flex-1">
            <div className="font-heading text-2xl">{doctor.name}</div>
            <div className="text-sm text-[#DC2626]">{p.specialty}</div>
            <div className="text-xs text-[#5C5A55] mt-0.5">{p.qualifications || "—"} {p.years_experience ? `· ${p.years_experience} yrs exp` : ""}</div>
            {p.bio && <p className="text-xs text-[#5C5A55] mt-2 max-w-prose">{p.bio}</p>}
          </div>
        </div>
        <div className="mt-4 grid grid-cols-3 gap-2">
          {["teleconsult", "clinic", "home"].map(m => (
            p[`fee_${m}`] != null && (
              <button key={m} onClick={() => { setMode(m); setSelSlot(null); }} data-testid={`mode-${m}`}
                       className={`p-3 rounded-lg border text-left ${mode === m ? "border-[#DC2626] bg-[#F4F8F2]" : "border-[#E5E2D9]"}`}>
                <div className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">{m === "teleconsult" ? "Teleconsult" : m === "clinic" ? "Clinic visit" : "Home visit"}</div>
                <div className="font-heading text-lg mt-0.5">₹{p[`fee_${m}`]}</div>
              </button>
            )
          ))}
        </div>
      </div>

      {/* Slots */}
      <div className="bg-white rounded-xl border border-[#E5E2D9] p-5">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Available slots · Next 7 days</div>
        {slotsData.days.length === 0 && (
          <div className="mt-3 text-sm text-[#8A8780]">No slots configured for this mode.</div>
        )}
        <div className="mt-3 space-y-3">
          {slotsData.days.map(day => (
            <div key={day.date}>
              <div className="text-xs font-medium text-[#1A1A1A] mb-1.5">{prettyDate(day.date)}</div>
              <div className="flex flex-wrap gap-1.5">
                {day.slots.map(s => (
                  <button key={s.time} disabled={!s.available}
                           onClick={() => setSelSlot({ date: day.date, time: s.time })}
                           data-testid={`slot-${day.date}-${s.time}`}
                           className={`h-8 px-2.5 rounded text-[11px] border ${
                             !s.available ? "border-[#F0ECE3] text-[#C0BDB5] cursor-not-allowed line-through" :
                             selSlot?.date === day.date && selSlot?.time === s.time ? "bg-[#DC2626] text-white border-[#DC2626]" :
                             "bg-white border-[#E5E2D9] text-[#1A1A1A] hover:border-[#DC2626]"
                           }`}>
                    {s.time}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Form */}
      <div className="bg-white rounded-xl border border-[#E5E2D9] p-5">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780] mb-3">Patient & visit info</div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Patient name" v={form.patient_name} onChange={v => setForm({ ...form, patient_name: v })}/>
          <Field label="Age" v={form.patient_age} onChange={v => setForm({ ...form, patient_age: v })} type="number"/>
          <div>
            <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Gender</label>
            <select value={form.patient_gender} onChange={e => setForm({ ...form, patient_gender: e.target.value })}
                     className="mt-1 h-9 w-full border border-[#E5E2D9] rounded px-2 text-sm">
              <option value="">—</option>
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other</option>
            </select>
          </div>
          <Field label="Contact phone" v={form.phone} onChange={v => setForm({ ...form, phone: v })}/>
          <Field label="Chief complaint" v={form.chief_complaint} onChange={v => setForm({ ...form, chief_complaint: v })} wide multiline/>
          {mode === "home" && (
            <Field label="Home address *" v={form.address} onChange={v => setForm({ ...form, address: v })} wide multiline/>
          )}
        </div>
        <button onClick={book} disabled={busy || !selSlot} data-testid="book-doctor"
                 className="mt-4 h-10 px-4 bg-[#DC2626] hover:bg-[#B91C1C] disabled:opacity-50 text-white rounded text-sm font-medium inline-flex items-center gap-1.5">
          Confirm booking · ₹{fee} <ArrowRight size={12}/>
        </button>
      </div>
    </div>
  );
}

// =====================================================================
// Lab list /me/health/labs
// =====================================================================
export function LabList() {
  const [partners, setPartners] = useState([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    custApi.get("/me/health/lab-partners")
      .then(r => { setPartners(r.data.partners || []); setLoading(false); })
      .catch(e => { toast.error(formatErr(e)); setLoading(false); });
  }, []);
  return (
    <div className="space-y-4 px-4 py-4" data-testid="lab-list">
      <BackHeader to="/me/health" title="Lab tests"/>
      {loading && <Skeleton/>}
      <div className="grid md:grid-cols-2 gap-3">
        {partners.map(p => (
          <Link key={p.id} to={`/me/health/labs/${p.id}`}
                 className="bg-white border border-[#E5E2D9] rounded-xl p-4 hover:border-[#DC2626] hover:shadow-sm">
            <div className="flex items-start gap-3">
              <div className="w-12 h-12 rounded-full bg-[#F0ECE3] grid place-items-center text-[#DC2626]"><TestTube size={18} weight="duotone"/></div>
              <div className="flex-1 min-w-0">
                <div className="font-heading text-base truncate">{p.name}</div>
                <div className="text-[11px] text-[#5C5A55] flex items-center gap-1"><MapPin size={9}/> {p.address || "—"}</div>
                <div className="text-[11px] text-[#DC2626] mt-1">{p.tests_count} tests offered</div>
              </div>
            </div>
          </Link>
        ))}
        {!loading && !partners.length && (
          <div className="md:col-span-2 bg-white border border-dashed border-[#E5E2D9] rounded-xl p-10 text-center text-[#8A8780] text-sm">
            No labs onboarded yet.
          </div>
        )}
      </div>
    </div>
  );
}

// =====================================================================
// Lab detail — pick tests + slot + book
// =====================================================================
export function LabDetail() {
  const { pid } = useParams();
  const nav = useNavigate();
  const [partner, setPartner] = useState(null);
  const [tests, setTests] = useState([]);
  const [sel, setSel] = useState(new Set());
  const [visitType, setVisitType] = useState("home");
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [time, setTime] = useState("09:00");
  const [form, setForm] = useState({ patient_name: "", patient_age: "", patient_gender: "", phone: "", address: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [pr, tr] = await Promise.all([
          custApi.get(`/me/partners/${pid}`),
          custApi.get(`/me/health/lab-partners/${pid}/tests`),
        ]);
        setPartner(pr.data);
        setTests(tr.data.tests || []);
      } catch (e) { toast.error(formatErr(e)); nav("/me/health/labs"); }
    })();
  }, [pid]);

  const selectedTests = tests.filter(t => sel.has(t.id));
  const testTotal = selectedTests.reduce((a, t) => a + Number(t.price || 0), 0);
  const homeFee = visitType === "home"
    ? Math.max(0, ...selectedTests.map(t => Number(t.home_collection_fee || 0)))
    : 0;
  const total = testTotal + homeFee;

  const toggle = (id) => {
    const ns = new Set(sel);
    if (ns.has(id)) ns.delete(id); else ns.add(id);
    setSel(ns);
  };

  const book = async () => {
    if (!sel.size) { toast.error("Pick at least one test"); return; }
    if (visitType === "home" && !form.address) { toast.error("Address required for home visit"); return; }
    setBusy(true);
    try {
      const r = await custApi.post("/me/health/lab/book", {
        partner_id: pid, test_ids: Array.from(sel),
        visit_type: visitType, slot_date: date, slot_time: time,
        patient_name: form.patient_name || null,
        patient_age: form.patient_age ? Number(form.patient_age) : null,
        patient_gender: form.patient_gender || null,
        phone: form.phone || null,
        address: form.address || null,
      });
      toast.success(`Booked ${r.data.no}`);
      nav("/me/health/bookings");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  if (!partner) return <Skeleton/>;
  return (
    <div className="space-y-4 px-4 py-4" data-testid="lab-detail">
      <BackHeader to="/me/health/labs" title={partner.name}/>
      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Visit type</div>
        <div className="mt-2 grid grid-cols-2 gap-2 max-w-md">
          <button onClick={() => setVisitType("home")} data-testid="visit-home"
                   className={`p-3 rounded-lg border text-left ${visitType === "home" ? "border-[#DC2626] bg-[#F4F8F2]" : "border-[#E5E2D9]"}`}>
            <House size={14} weight="duotone" color="#DC2626"/>
            <div className="text-sm font-medium mt-1">Home collection</div>
            <div className="text-[10px] text-[#8A8780]">Sample collected at your address</div>
          </button>
          <button onClick={() => setVisitType("walk_in")}
                   className={`p-3 rounded-lg border text-left ${visitType === "walk_in" ? "border-[#DC2626] bg-[#F4F8F2]" : "border-[#E5E2D9]"}`}>
            <TestTube size={14} weight="duotone" color="#0B2B66"/>
            <div className="text-sm font-medium mt-1">Walk-in</div>
            <div className="text-[10px] text-[#8A8780]">Visit the lab</div>
          </button>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780] mb-2">Tests ({tests.length})</div>
        <ul className="divide-y divide-[#F0ECE3]">
          {tests.map(t => (
            <li key={t.id} className="py-2.5 flex items-start gap-3 cursor-pointer"
                 onClick={() => toggle(t.id)} data-testid={`lab-test-${t.id}`}>
              <input type="checkbox" checked={sel.has(t.id)} onChange={() => toggle(t.id)} className="mt-1"/>
              <div className="flex-1">
                <div className="text-sm font-medium">{t.name}</div>
                <div className="text-[11px] text-[#8A8780]">{t.sample_type} · {t.report_tat_hours}h TAT {t.prep_notes ? `· ${t.prep_notes}` : ""}</div>
              </div>
              <div className="text-sm font-mono">₹{Number(t.price).toLocaleString("en-IN")}</div>
            </li>
          ))}
          {!tests.length && <li className="py-6 text-center text-[#8A8780] text-sm">No tests offered yet</li>}
        </ul>
      </div>

      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Date</label>
            <input type="date" value={date} onChange={e => setDate(e.target.value)}
                    className="mt-1 h-9 w-full border border-[#E5E2D9] rounded px-2 text-sm"/>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Time</label>
            <input type="time" value={time} onChange={e => setTime(e.target.value)}
                    className="mt-1 h-9 w-full border border-[#E5E2D9] rounded px-2 text-sm"/>
          </div>
          <Field label="Patient name" v={form.patient_name} onChange={v => setForm({ ...form, patient_name: v })}/>
          <Field label="Age" v={form.patient_age} onChange={v => setForm({ ...form, patient_age: v })} type="number"/>
          <Field label="Contact phone" v={form.phone} onChange={v => setForm({ ...form, phone: v })}/>
          {visitType === "home" && (
            <Field label="Home address *" v={form.address} onChange={v => setForm({ ...form, address: v })} wide multiline/>
          )}
        </div>
      </div>

      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="flex items-center justify-between text-sm">
          <span className="text-[#5C5A55]">Tests subtotal</span>
          <span className="font-mono">₹{testTotal.toLocaleString("en-IN")}</span>
        </div>
        {visitType === "home" && (
          <div className="flex items-center justify-between text-sm mt-1">
            <span className="text-[#5C5A55]">Home collection fee</span>
            <span className="font-mono">₹{homeFee.toLocaleString("en-IN")}</span>
          </div>
        )}
        <div className="flex items-center justify-between text-base font-heading mt-2 pt-2 border-t border-[#F0ECE3]">
          <span>Total</span>
          <span>₹{total.toLocaleString("en-IN")}</span>
        </div>
        <button onClick={book} disabled={busy || !sel.size} data-testid="book-lab"
                 className="mt-3 h-10 w-full bg-[#DC2626] hover:bg-[#B91C1C] disabled:opacity-50 text-white rounded text-sm font-medium inline-flex items-center justify-center gap-1.5">
          Confirm lab booking <ArrowRight size={12}/>
        </button>
      </div>
    </div>
  );
}

// =====================================================================
// Ambulance list + booking
// =====================================================================
export function AmbulanceList() {
  const [partners, setPartners] = useState([]);
  const [loading, setLoading] = useState(true);
  const [vehClass, setVehClass] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const r = await custApi.get("/me/health/ambulance-partners", { params: { vehicle_class: vehClass || undefined } });
      setPartners(r.data.partners || []);
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };
  useEffect(() => { load(); }, [vehClass]);

  return (
    <div className="space-y-4 px-4 py-4" data-testid="amb-list">
      <BackHeader to="/me/health" title="Ambulance"/>
      <div className="bg-[#FCEEEA] border border-[#F0DAD3] rounded-xl p-4 flex items-start gap-3">
        <Lightning size={20} weight="duotone" color="#7A2E18" className="flex-none mt-0.5"/>
        <div>
          <div className="text-sm font-heading text-[#7A2E18]">Emergency? Tap a partner below</div>
          <p className="text-xs text-[#5C5A55] mt-0.5">Emergency requests auto-confirm; the partner dispatches the nearest matching vehicle.</p>
        </div>
      </div>
      <div className="flex gap-2 flex-wrap">
        {["", "BLS", "ALS", "ICU", "private"].map(c => (
          <button key={c || "all"} onClick={() => setVehClass(c)}
                   className={`h-8 px-3 rounded text-[11px] border ${vehClass === c ? "bg-[#DC2626] text-white border-[#DC2626]" : "bg-white border-[#E5E2D9] text-[#5C5A55]"}`}>
            {c || "All classes"}
          </button>
        ))}
      </div>
      {loading && <Skeleton/>}
      <div className="grid md:grid-cols-2 gap-3">
        {partners.map(p => (
          <Link key={p.id} to={`/me/health/ambulance/${p.id}`}
                 className="bg-white border border-[#E5E2D9] rounded-xl p-4 hover:border-[#7A2E18] hover:shadow-sm">
            <div className="flex items-start gap-3">
              <div className="w-12 h-12 rounded-full bg-[#FCEEEA] grid place-items-center text-[#7A2E18]"><AmbulanceIcon size={18} weight="duotone"/></div>
              <div className="flex-1 min-w-0">
                <div className="font-heading text-base truncate">{p.name}</div>
                <div className="text-[11px] text-[#5C5A55] flex items-center gap-1"><MapPin size={9}/> {p.address || "—"}</div>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {(p.vehicle_classes || []).map(c => <Pill key={c} v={c} color="#7A2E18"/>)}
                </div>
                <div className="text-[11px] text-[#8A8780] mt-1.5">
                  {p.base_fare != null ? `From ₹${p.base_fare} base` : ""} {p.per_km_rate ? `· ₹${p.per_km_rate}/km` : ""}
                </div>
              </div>
            </div>
          </Link>
        ))}
        {!loading && !partners.length && (
          <div className="md:col-span-2 bg-white border border-dashed border-[#E5E2D9] rounded-xl p-10 text-center text-[#8A8780] text-sm">
            No ambulance providers in range
          </div>
        )}
      </div>
    </div>
  );
}

export function AmbulanceBook() {
  const { pid } = useParams();
  const nav = useNavigate();
  const [partner, setPartner] = useState(null);
  const [reqType, setReqType] = useState("emergency");
  const [vehClass, setVehClass] = useState("BLS");
  const [form, setForm] = useState({
    pickup_address: "", drop_address: "", scheduled_at: "",
    patient_name: "", patient_age: "", contact_phone: "", notes: "",
  });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    custApi.get(`/me/partners/${pid}`).then(r => {
      setPartner(r.data);
    }).catch(e => { toast.error(formatErr(e)); nav("/me/health/ambulance"); });
  }, [pid]);

  const book = async () => {
    if (!form.pickup_address) { toast.error("Pickup address is required"); return; }
    if (reqType === "scheduled" && !form.scheduled_at) { toast.error("Scheduled time required"); return; }
    setBusy(true);
    try {
      const r = await custApi.post("/me/health/ambulance/book", {
        partner_id: pid, request_type: reqType, vehicle_class: vehClass,
        pickup_address: form.pickup_address,
        drop_address: form.drop_address || null,
        scheduled_at: reqType === "scheduled" ? new Date(form.scheduled_at).toISOString() : null,
        patient_name: form.patient_name || null,
        patient_age: form.patient_age ? Number(form.patient_age) : null,
        contact_phone: form.contact_phone || null,
        notes: form.notes || null,
      });
      toast.success(`Booked ${r.data.no}`);
      nav("/me/health/bookings");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  if (!partner) return <Skeleton/>;
  return (
    <div className="space-y-4 px-4 py-4" data-testid="amb-book">
      <BackHeader to="/me/health/ambulance" title={partner.name}/>
      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="grid grid-cols-2 gap-2 max-w-md">
          <button onClick={() => setReqType("emergency")} data-testid="req-emergency"
                   className={`p-3 rounded-lg border text-left ${reqType === "emergency" ? "border-[#7A2E18] bg-[#FCEEEA]" : "border-[#E5E2D9]"}`}>
            <Lightning size={14} weight="duotone" color="#7A2E18"/>
            <div className="text-sm font-medium mt-1">Emergency · SOS</div>
            <div className="text-[10px] text-[#8A8780]">Dispatched immediately</div>
          </button>
          <button onClick={() => setReqType("scheduled")}
                   className={`p-3 rounded-lg border text-left ${reqType === "scheduled" ? "border-[#0B2B66] bg-[#F0F3FA]" : "border-[#E5E2D9]"}`}>
            <Calendar size={14} weight="duotone" color="#0B2B66"/>
            <div className="text-sm font-medium mt-1">Scheduled</div>
            <div className="text-[10px] text-[#8A8780]">Pick a date &amp; time</div>
          </button>
        </div>
        <div className="mt-3">
          <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Vehicle class</label>
          <div className="mt-1 flex gap-1.5 flex-wrap">
            {(partner.subcategory === "ambulance"
              ? ["BLS", "ALS", "ICU", "private"]
              : []).map(c => (
              <button key={c} onClick={() => setVehClass(c)} data-testid={`veh-${c}`}
                       className={`h-8 px-3 rounded text-[11px] border ${vehClass === c ? "bg-[#DC2626] text-white border-[#DC2626]" : "bg-white border-[#E5E2D9] text-[#5C5A55]"}`}>
                {c}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-[#E5E2D9] p-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Pickup address *" v={form.pickup_address} onChange={v => setForm({ ...form, pickup_address: v })} wide multiline testid="amb-pickup"/>
          <Field label="Drop address" v={form.drop_address} onChange={v => setForm({ ...form, drop_address: v })} wide multiline/>
          {reqType === "scheduled" && (
            <div className="col-span-2">
              <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Scheduled at *</label>
              <input type="datetime-local" value={form.scheduled_at} onChange={e => setForm({ ...form, scheduled_at: e.target.value })}
                      className="mt-1 h-9 w-full border border-[#E5E2D9] rounded px-2 text-sm"/>
            </div>
          )}
          <Field label="Patient name" v={form.patient_name} onChange={v => setForm({ ...form, patient_name: v })}/>
          <Field label="Patient age" v={form.patient_age} onChange={v => setForm({ ...form, patient_age: v })} type="number"/>
          <Field label="Contact phone" v={form.contact_phone} onChange={v => setForm({ ...form, contact_phone: v })}/>
          <Field label="Notes" v={form.notes} onChange={v => setForm({ ...form, notes: v })} multiline wide/>
        </div>
        <button onClick={book} disabled={busy} data-testid="book-amb"
                 className="mt-4 h-10 px-4 bg-[#7A2E18] hover:bg-[#9A3A20] disabled:opacity-50 text-white rounded text-sm font-medium inline-flex items-center gap-1.5">
          {reqType === "emergency" ? <><Lightning size={12}/> Dispatch now</> : <>Confirm scheduled booking <ArrowRight size={12}/></>}
        </button>
      </div>
    </div>
  );
}

// =====================================================================
// My bookings /me/health/bookings
// =====================================================================
export function MyHealthBookings() {
  const [bookings, setBookings] = useState([]);
  const [type, setType] = useState("");
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      const r = await custApi.get("/me/health/bookings", { params: { type: type || undefined } });
      setBookings(r.data.bookings || []);
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };
  useEffect(() => { load(); }, [type]);

  return (
    <div className="space-y-4 px-4 py-4" data-testid="my-health-bookings">
      <BackHeader to="/me/health" title="My health bookings"/>
      <div className="flex gap-2">
        {[
          ["", "All"], ["doctor", "Doctors"], ["lab", "Lab"], ["ambulance", "Ambulance"],
        ].map(([k, l]) => (
          <button key={k} onClick={() => setType(k)}
                   className={`h-8 px-3 rounded text-[11px] border ${type === k ? "bg-[#DC2626] text-white border-[#DC2626]" : "bg-white border-[#E5E2D9] text-[#5C5A55]"}`}>
            {l}
          </button>
        ))}
      </div>
      {loading && <Skeleton/>}
      <div className="space-y-2">
        {bookings.map(b => <BookingRow key={b.id} b={b} reload={load}/>)}
        {!loading && !bookings.length && (
          <div className="bg-white border border-dashed border-[#E5E2D9] rounded-xl p-10 text-center text-[#8A8780] text-sm">
            No bookings yet
          </div>
        )}
      </div>
    </div>
  );
}

function BookingRow({ b, reload }) {
  const [open, setOpen] = useState(false);
  const sm = STATUS_META[b.status] || STATUS_META.requested;
  const Icon = b.type === "doctor" ? Stethoscope : b.type === "lab" ? TestTube : AmbulanceIcon;
  const subtitle = b.type === "doctor" ? `${b.details?.specialty || ""} · ${b.details?.mode} · ${b.details?.slot_date} ${b.details?.slot_time}` :
    b.type === "lab" ? `${(b.details?.tests || []).length} tests · ${b.details?.visit_type} · ${b.details?.slot_date} ${b.details?.slot_time}` :
    `${b.details?.vehicle_class} · ${b.details?.request_type}`;

  const cancel = async () => {
    if (!window.confirm("Cancel this booking?")) return;
    try {
      await custApi.post(`/me/health/bookings/${b.id}/cancel`);
      toast.success("Booking cancelled");
      reload();
    } catch (e) { toast.error(formatErr(e)); }
  };

  const downloadReport = async (rep) => {
    try {
      const r = await custApi.get(`/me/health/bookings/${b.id}/reports/${rep.id}/file`);
      const link = document.createElement("a");
      const c = r.data.content_base64;
      link.href = c.startsWith("data:") ? c : `data:application/pdf;base64,${c}`;
      link.download = r.data.file_name || "report.pdf";
      link.click();
    } catch (e) { toast.error(formatErr(e)); }
  };

  return (
    <div className="bg-white border border-[#E5E2D9] rounded-xl">
      <button onClick={() => setOpen(!open)} className="w-full text-left p-3 flex items-start gap-3" data-testid={`booking-${b.no}`}>
        <div className="w-10 h-10 rounded-full bg-[#F7F6F2] grid place-items-center text-[#DC2626] flex-none">
          <Icon size={16} weight="duotone"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] text-[#8A8780]">{b.no}</span>
            <span className="text-[10px] uppercase tracking-[0.15em]" style={{ color: sm.color }}>
              <sm.Icon size={9} className="inline mr-0.5"/> {sm.lbl}
            </span>
          </div>
          <div className="font-medium text-sm truncate mt-0.5">{b.partner_name}</div>
          <div className="text-[11px] text-[#5C5A55] truncate">{subtitle}</div>
        </div>
        <div className="text-right text-sm font-mono flex-none">₹{Number(b.amount || 0).toLocaleString("en-IN")}</div>
      </button>
      {open && (
        <div className="border-t border-[#F0ECE3] p-3 text-xs space-y-2">
          <div className="grid grid-cols-2 gap-2">
            {Object.entries(b.details || {}).map(([k, v]) => {
              if (k === "tests" && Array.isArray(v)) {
                return (
                  <div key={k} className="col-span-2">
                    <div className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Tests</div>
                    <ul className="mt-1">
                      {v.map((t, i) => <li key={i}>· {t.name} (₹{t.price})</li>)}
                    </ul>
                  </div>
                );
              }
              if (k === "vehicle" && v) {
                return (
                  <div key={k} className="col-span-2 text-[11px]">
                    <span className="text-[#8A8780]">Vehicle: </span>
                    <b>{v.registration_no}</b> · driver {v.driver_name || "—"} ({v.driver_phone || "—"})
                  </div>
                );
              }
              if (typeof v === "object" || v == null) return null;
              return (
                <div key={k}>
                  <span className="text-[#8A8780]">{prettyKey(k)}: </span>
                  <span>{String(v)}</span>
                </div>
              );
            })}
          </div>
          {(b.reports || []).length > 0 && (
            <div className="pt-2 border-t border-[#F0ECE3]">
              <div className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780] mb-1.5">Lab reports</div>
              <ul className="space-y-1.5">
                {b.reports.map(rep => (
                  <li key={rep.id} className="flex items-center gap-2">
                    <FileText size={11} color="#DC2626"/>
                    <span>{rep.file_name}</span>
                    <button onClick={() => downloadReport(rep)} data-testid={`download-${rep.id}`}
                             className="ml-auto h-7 px-2 text-[11px] bg-[#DC2626] text-white rounded inline-flex items-center gap-1">
                      <Download size={10}/> Download
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {!["completed", "cancelled", "no_show"].includes(b.status) && (
            <button onClick={cancel} className="mt-2 h-7 px-2 text-[11px] border border-[#F0ECE3] rounded text-[#7A2E18]">
              Cancel booking
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// =====================================================================
// Primitives
// =====================================================================
function BackHeader({ to, title }) {
  return (
    <div className="flex items-center gap-3">
      <Link to={to} className="inline-flex items-center gap-1.5 text-xs text-[#5C5A55] hover:text-[#DC2626]">
        <ArrowLeft size={11}/> Back
      </Link>
      <h1 className="font-heading text-xl flex-1 truncate">{title}</h1>
    </div>
  );
}

function Field({ label, v, onChange, type = "text", placeholder = "", multiline = false, wide = false, testid }) {
  return (
    <div className={wide ? "col-span-2" : ""}>
      <label className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">{label}</label>
      {multiline ? (
        <textarea value={v ?? ""} onChange={e => onChange(e.target.value)} rows={3}
                   placeholder={placeholder} data-testid={testid}
                   className="mt-1 w-full border border-[#E5E2D9] rounded px-2 py-1.5 text-sm"/>
      ) : (
        <input value={v ?? ""} onChange={e => onChange(e.target.value)} type={type}
                placeholder={placeholder} data-testid={testid}
                className="mt-1 h-9 w-full border border-[#E5E2D9] rounded px-2 text-sm"/>
      )}
    </div>
  );
}

function Skeleton() {
  return (
    <div className="space-y-3">
      {[1, 2, 3].map(i => (
        <div key={i} className="h-16 bg-white border border-[#E5E2D9] rounded-xl animate-pulse"/>
      ))}
    </div>
  );
}

function prettyDate(iso) {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
function prettyKey(k) {
  return k.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}
