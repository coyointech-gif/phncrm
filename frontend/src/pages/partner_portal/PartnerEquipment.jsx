import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Wheelchair, Plus, X } from "@phosphor-icons/react";
import { AutoShell, Panel, Stat } from "../../components/partner/PartnerShell";
import { partnerApi } from "../../lib/partnerApi";
import { formatApiError } from "../../lib/api";
import { Btn, Field, StatusBadge, Countdown, inputCls, label } from "../../components/mdb/MdbKit";
import { MasterSearch, SuggestDialog } from "./PartnerStock";

const BLANK = { serial_no: "", condition: "good", maintenance_status: "ok", last_service_date: "", calibration_due: "", availability: "available", mode: "rent", rent_day: "", rent_week: "", rent_month: "",
  deposit: "", delivery_charge: "", installation_charge: "", service_area_km: "", sale_price: "", notes: "" };
const NUM = ["rent_day", "rent_week", "rent_month", "deposit", "delivery_charge", "installation_charge", "service_area_km", "sale_price"];
const EQ_FIELDS = [["name", "Model name"], ["category_id", "Category", "ref1", "equipment_categories"], ["manufacturer", "Manufacturer"], ["brand", "Brand"], ["model", "Model no."],
  ["risk_class", "CDSCO risk class", "select", ["A", "B", "C", "D", "not_notified"]], ["intended_use", "Intended use"], ["power", "Power"]];

export default function PartnerEquipment() {
  const [rows, setRows] = useState([]);
  const [m, setM] = useState(null);
  const [f, setF] = useState(BLANK);
  const [suggest, setSuggest] = useState(false);
  const load = () => partnerApi.get("/service-partners/me/mdb/equipment").then((r) => setRows(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const body = () => Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v === "" ? null : NUM.includes(k) ? Number(v) : v]));
  const add = async () => {
    try { await partnerApi.post("/service-partners/me/mdb/equipment", { ...body(), model_id: m.id }); toast.success("Unit added"); setM(null); setF(BLANK); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const setAvail = async (u, availability) => { try { await partnerApi.put(`/service-partners/me/mdb/equipment/${u.id}`, { availability }); load(); } catch (e) { toast.error(formatApiError(e)); } };
  const sel = (k, l, opts) => <Field label={l}><select value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} data-testid={`eq-${k}`}>{opts.map((o) => <option key={o} value={o}>{label(o)}</option>)}</select></Field>;
  const inp = (k, l, type = "number") => <Field label={l}><input type={type} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} data-testid={`eq-${k}`} /></Field>;
  const rent = f.mode !== "sale", sale = f.mode !== "rent";
  const count = (a) => rows.filter((r) => r.availability === a).length;
  return (
    <AutoShell title="Equipment units" subtitle="Pick a model from the Rescigo equipment master, then add each unit you own" testid="partner-equipment">
      <div className="grid grid-cols-3 gap-3 mb-5">
        <Stat icon={Wheelchair} label="Available" value={count("available")} tone="green" testid="eq-stat-available" />
        <Stat icon={Wheelchair} label="Rented" value={count("rented")} tone="blue" testid="eq-stat-rented" />
        <Stat icon={Wheelchair} label="In repair" value={count("repair")} tone="red" testid="eq-stat-repair" />
      </div>
      <Panel title="Add a unit" icon={Plus} extra={<Btn tone="ghost" onClick={() => setSuggest(true)} data-testid="eq-suggest">Model not listed?</Btn>}>
        {!m ? <MasterSearch cat="equipment" onPick={(x) => x.status === "active" ? setM(x) : toast.error("This model is waiting for approval")} testid="eq-model-search" placeholder="Search model, brand or code" /> : (
          <div>
            <div className="rounded-xl bg-[#F8FAFC] p-3 mb-3 flex items-start gap-3" data-testid="eq-picked">
              <div className="flex-1 text-[13px]"><div className="font-bold">{m.name}</div>
                <div className="text-[#6B7280]">{[m.brand, m.model, m.risk_class && `Risk class ${label(m.risk_class)}`, m.calibration_required && "Calibration required", m.sterilisation_required && "Sterilisation required"].filter(Boolean).join(" · ")}</div>
                {m.ref_rental_day && <div className="text-[11px] text-[#9CA3AF]">Reference rental ₹{m.ref_rental_day}/day</div>}</div>
              <button type="button" onClick={() => setM(null)} aria-label="Change model" data-testid="eq-unpick"><X size={16} /></button>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {inp("serial_no", "Serial no.", "text")}{sel("condition", "Condition", ["new", "good", "fair", "refurbished"])}{sel("maintenance_status", "Maintenance", ["ok", "due", "overdue"])}
              {inp("last_service_date", "Last serviced", "date")}{inp("calibration_due", m.calibration_required ? "Calibration due *" : "Calibration due", "date")}
              {sel("availability", "Availability", ["available", "rented", "repair"])}{sel("mode", "List for", ["rent", "sale", "both"])}
              {rent && <>{inp("rent_day", "Rent / day ₹")}{inp("rent_week", "Rent / week ₹")}{inp("rent_month", "Rent / month ₹")}{inp("deposit", "Deposit ₹")}{inp("delivery_charge", "Delivery ₹")}{inp("installation_charge", "Installation ₹")}{inp("service_area_km", "Service area (km)")}</>}
              {sale && inp("sale_price", "Sale price ₹")}
            </div>
            <Btn className="mt-3" onClick={add} disabled={!f.serial_no} data-testid="eq-add">Add unit</Btn>
          </div>
        )}
      </Panel>
      <Panel title="My units" icon={Wheelchair} className="mt-5">
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="text-[11px] uppercase text-[#6B7280]"><tr>{["Model", "Serial", "Condition", "Calibration", "Listing", "Availability"].map((h) => <th key={h} className="text-left py-2 pr-3">{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.id} className="border-t border-[#F3F4F6]" data-testid={`eq-row-${u.serial_no}`}>
                  <td className="py-2 pr-3 font-semibold">{u.model_name}</td><td className="pr-3 font-mono text-[12px]">{u.serial_no}</td>
                  <td className="pr-3">{label(u.condition)} · <span className={u.maintenance_status !== "ok" ? "text-[#C2410C]" : ""}>{label(u.maintenance_status)}</span></td>
                  <td className="pr-3"><Countdown date={u.calibration_due} /></td>
                  <td className="pr-3">{u.mode !== "sale" && `₹${u.rent_day ?? "—"}/day`}{u.mode === "both" && " · "}{u.mode !== "rent" && `Sale ₹${u.sale_price}`}</td>
                  <td><div className="flex items-center gap-1"><StatusBadge s={u.availability} testid={`eq-status-${u.serial_no}`} />
                    <select value={u.availability} onChange={(e) => setAvail(u, e.target.value)} className="h-7 text-[12px] border border-[#E5E7EB] rounded-md" aria-label="Change availability" data-testid={`eq-avail-${u.serial_no}`}>
                      {["available", "rented", "repair"].map((a) => <option key={a} value={a}>{label(a)}</option>)}</select></div></td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={6} className="py-6 text-center text-[#6B7280]">No units yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </Panel>
      {suggest && <SuggestDialog cat="equipment" fields={EQ_FIELDS} onClose={() => setSuggest(false)} />}
    </AutoShell>
  );
}
