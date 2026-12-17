import React, { useMemo } from "react";
import { Link } from "react-router-dom";
import { CheckCircle, DownloadSimple, X } from "@phosphor-icons/react";
import { DelayChip, DelayFilter, delayDays, fmtDelayDate } from "../../components/ServiceDelay";
import { DueChip } from "../../components/CustomerDue";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const VEHICLE_ALIASES = {
  two_wheeler: "2_wheeler", "2_wheeler": "2_wheeler",
  three_wheeler: "3_wheeler", "3_wheeler": "3_wheeler",
  four_wheeler: "4_wheeler", "4_wheeler": "4_wheeler", pickup: "4_wheeler",
  "6_wheeler_truck": "6_wheeler", truck: "6_wheeler", tempo: "4_wheeler",
};
export const vehicleKey = (t) => VEHICLE_ALIASES[(t || "").toLowerCase()] || (t || "");
export const vehicleLabel = (r) => {
  if (r.vehicle_access === false) return "No vehicle access";
  const k = vehicleKey(r.vehicle_type);
  return k ? k.replace("_wheeler", "-wheeler").replace("_", " ") : "";
};
export const EMPTY_FILTERS = {
  weekdays: [], package: "", prepaid: "", vehicle: "", district: "", lsgd: "", zone: "",
  pending: false, fieldStaff: "", officeStaff: "", status: "open", delay: "", q: "", source: "all",
};

const srDay = (r) => {
  const d = r.scheduled_date || r.preferred_date || r._day;
  if (!d) return null;
  return (new Date(`${d}T00:00:00`).getDay() + 6) % 7;
};
const isPending = (r) => r.status === "NEW" && !r.assigned_staff_id && !r.scheduled_date;

const normQ = (v) => String(v || "").toLowerCase().replace(/\s+/g, "");
const normPhone = (v) => String(v || "").replace(/\D/g, "").replace(/^(91)(\d{10})$/, "$2").replace(/^0(\d{10})$/, "$1");
export function matchCustomerQ(r, q) {
  const t = normQ(q);
  if (!t) return true;
  if ([r.customer_name, r.customer_code, r.customer_id, r.request_no].some((v) => normQ(v).includes(t))) return true;
  const digits = normPhone(q);
  return /^[+\d\s-]+$/.test(q.trim()) && digits.length >= 3 && normPhone(r.customer_phone).includes(digits);
}

export function applySrFilters(rows, f) {
  return rows.filter((r) =>
    (!f.source || f.source === "all" || (f.source === "customer") === (r.source === "customer_app"))
    && (!f.weekdays.length || f.weekdays.includes(srDay(r)))
    && (!f.package || r.package_id === f.package)
    && (!f.prepaid || (f.prepaid === "yes" ? r.prepaid : !r.prepaid))
    && (!f.vehicle || (f.vehicle === "none" ? r.vehicle_access === false : vehicleKey(r.vehicle_type) === f.vehicle))
    && (!f.district || r.district_id === f.district)
    && (!f.lsgd || r.lsgd_id === f.lsgd)
    && (!f.zone || r.zone_id === f.zone)
    && (!f.pending || isPending(r))
    && (!f.fieldStaff || r.responsible_field_staff_id === f.fieldStaff || r.assigned_staff_id === f.fieldStaff)
    && (!f.officeStaff || r.responsible_office_staff_id === f.officeStaff)
    && (!f.delay || (r.service_delay?.band || "never") === f.delay)
    && (!f.q || matchCustomerQ(r, f.q))
    && (!f.status || (f.status === "open" ? !["COMPLETED", "CANCELLED", "REJECTED", "DELETED"].includes(r.status) : r.status === f.status)));
}

const opts = (rows, id, name) => {
  const m = new Map();
  rows.forEach((r) => { if (r[id]) m.set(r[id], r[name] || r[id].slice(0, 6)); });
  return [...m.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1])));
};

function Sel({ value, onChange, label, items, testid }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} data-testid={testid}
            className="h-8 px-2 border border-[#E5E2D9] rounded-md text-[11px] bg-white max-w-[170px]">
      <option value="">{label}</option>
      {items.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}

export function SrInboxFilters({ rows, f, setF, shown, onCsv }) {
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const o = useMemo(() => ({
    pkg: opts(rows, "package_id", "package_name"),
    dist: opts(rows, "district_id", "district_name"),
    lsgd: opts(rows.filter((r) => !f.district || r.district_id === f.district), "lsgd_id", "lsgd_name"),
    zone: opts(rows, "zone_id", "zone_name"),
    fs: [...new Map([...opts(rows, "responsible_field_staff_id", "responsible_field_staff_name"),
                     ...opts(rows, "assigned_staff_id", "assigned_staff_name")]).entries()]
      .sort((a, b) => String(a[1]).localeCompare(String(b[1]))),
    os: opts(rows, "responsible_office_staff_id", "responsible_office_staff_name"),
    veh: [...new Set(rows.map((r) => vehicleKey(r.vehicle_type)).filter(Boolean))].map((k) => [k, k.replace("_wheeler", "-wheeler")]),
  }), [rows, f.district]);
  const active = Object.entries(f).some(([k, v]) => (Array.isArray(v) ? v.length : v) && v !== EMPTY_FILTERS[k]);
  return (
    <div className="mb-3 p-2.5 rounded-md border border-[#E5E2D9] bg-[#FAFAF7] space-y-2" data-testid="sr-inbox-filters">
      <input value={f.q} onChange={(e) => set("q")(e.target.value)} data-testid="sr-inbox-search"
             placeholder="Search customer name, ID / code or phone…"
             className="w-full h-8 px-3 border border-[#E5E2D9] rounded-md text-xs bg-white"/>
      <div className="flex flex-wrap items-center gap-1">
        {WEEKDAYS.map((d, i) => {
          const on = f.weekdays.includes(i);
          return (
            <button key={d} onClick={() => set("weekdays")(on ? f.weekdays.filter((x) => x !== i) : [...f.weekdays, i])}
                    data-testid={`sr-filter-day-${d.toLowerCase()}`}
                    className={`h-7 px-2.5 rounded-full text-[11px] font-medium border transition-colors ${
                      on ? "bg-[#7A2E18] text-white border-[#7A2E18]" : "bg-white text-[#5C5A55] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
              {d}
            </button>
          );
        })}
        <label className="ml-2 inline-flex items-center gap-1 text-[11px] text-[#5C5A55]">
          <input type="checkbox" checked={f.pending} onChange={(e) => set("pending")(e.target.checked)}
                 className="accent-[#7A2E18]" data-testid="sr-filter-pending"/>Pending (not scheduled)
        </label>
        <span className="ml-auto text-[11px] text-[#5C5A55]" data-testid="sr-filter-count">{shown} shown</span>
        <button onClick={onCsv} data-testid="sr-inbox-csv"
                className="h-8 px-2.5 rounded-md border border-[#E5E2D9] bg-white text-[11px] font-medium inline-flex items-center gap-1 hover:bg-[#F0F7EE]">
          <DownloadSimple size={13}/>CSV
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <select value={f.source || "all"} onChange={(e) => set("source")(e.target.value)} data-testid="sr-filter-source"
                className="h-8 px-2 border-2 border-[#0B2B66] rounded-md text-[12px] font-semibold text-[#0B2B66] bg-white">
          <option value="all">All SR lists</option>
          <option value="customer">Customer-made SRs</option>
          <option value="staff">Staff-made SRs</option>
        </select>
        <Sel value={f.status} onChange={set("status")} label="All statuses" testid="sr-filter-status"
             items={[["open", "Open (not finished)"], ["NEW", "New"], ["SCHEDULED", "Scheduled"], ["IN_PROGRESS", "In progress"], ["COMPLETED", "Completed"], ["CANCELLED", "Cancelled"]]}/>
        <Sel value={f.package} onChange={set("package")} label="All packages" items={o.pkg} testid="sr-filter-package"/>
        <Sel value={f.prepaid} onChange={set("prepaid")} label="Prepaid: any" testid="sr-filter-prepaid"
             items={[["yes", "Prepaid only"], ["no", "Not prepaid"]]}/>
        <Sel value={f.vehicle} onChange={set("vehicle")} label="Any vehicle access" testid="sr-filter-vehicle"
             items={[...o.veh, ["none", "No vehicle access"]]}/>
        <Sel value={f.district} onChange={(v) => setF((p) => ({ ...p, district: v, lsgd: "" }))} label="All districts" items={o.dist} testid="sr-filter-district"/>
        <Sel value={f.lsgd} onChange={set("lsgd")} label="All LSGDs" items={o.lsgd} testid="sr-filter-lsgd"/>
        <Sel value={f.zone} onChange={set("zone")} label="All health zones" items={o.zone} testid="sr-filter-zone"/>
        <Sel value={f.fieldStaff} onChange={set("fieldStaff")} label="Any field staff" items={o.fs} testid="sr-filter-field-staff"/>
        <Sel value={f.officeStaff} onChange={set("officeStaff")} label="Any office staff" items={o.os} testid="sr-filter-office-staff"/>
        <DelayFilter value={f.delay} onChange={set("delay")} testid="sr-filter-delay" label="Any service delay"/>
        {active && (
          <button onClick={() => setF(EMPTY_FILTERS)} data-testid="sr-filter-clear"
                  className="h-8 px-2 rounded-md text-[11px] text-[#7A2E18] hover:bg-[#FBEBE5] inline-flex items-center gap-1">
            <X size={11}/>Clear filters
          </button>
        )}
      </div>
    </div>
  );
}

const CSV_COLS = [
  ["SR no", "request_no"], ["Status", "status"], ["Priority", "priority"], ["Customer", "customer_name"],
  ["Phone", "customer_phone"], ["Customer code", "customer_code"], ["Package", "package_name"],
  ["Prepaid", (r) => (r.prepaid ? "Yes" : "No")], ["Vehicle access", vehicleLabel],
  ["District", "district_name"], ["LSGD", "lsgd_name"], ["Health zone", "zone_name"], ["Ward", "ward_name"],
  ["Preferred date", "preferred_date"], ["Scheduled date", "scheduled_date"],
  ["Slot", (r) => r.scheduled_slot || r.preferred_slot], ["Assigned staff", "assigned_staff_name"],
  ["Vehicle", "assigned_vehicle_no"], ["Responsible field staff", "responsible_field_staff_name"],
  ["Responsible office staff", "responsible_office_staff_name"], ["Service", "service_category"],
  ["Created", "created_at"], ["Completed", "completed_at"], ["Invoice", "invoice_no"],
  ["Service delay (days)", (r) => delayDays(r.service_delay)],
  ["Last service date", (r) => fmtDelayDate(r.service_delay?.last_date)],
  ["Customer due (INR)", (r) => r.customer_due?.amount || 0],
  ["Due since (days)", (r) => r.customer_due?.days ?? ""],
];

export function downloadSrCsv(rows) {
  const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [CSV_COLS.map(([h]) => esc(h)).join(",")].concat(rows.map((r) =>
    CSV_COLS.map(([, k]) => esc(typeof k === "function" ? k(r) : r[k])).join(",")));
  const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `customer-srs-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

export function CompletedSrRow({ r }) {
  return (
    <div data-testid={`sr-inbox-row-${r.id}`}
         className="px-3 py-1.5 flex items-center gap-2 text-[11px] bg-[#EEF6EC] border-l-4 border-l-[#2D5A27]">
      <CheckCircle size={14} weight="fill" className="text-[#2D5A27] shrink-0"/>
      <span className="font-mono text-[10px] text-[#2D5A27]">{r.request_no}</span>
      <Link to={`/operations/service-requests/${r.id}`} className="font-medium text-[#1A3317] truncate hover:underline"
            data-testid={`sr-inbox-view-${r.id}`}>{r.customer_name || "—"}</Link>
      <span className="text-[#3C6B35] truncate">
        Completed{r.assigned_staff_name ? ` · ${r.assigned_staff_name}` : ""}
        {r.completed_at ? ` · ${new Date(r.completed_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}` : ""}
        {r.invoice_no ? ` · ${r.invoice_no}` : ""}
      </span>
      <DelayChip info={r.service_delay} faded testid={`sr-delay-chip-${r.id}`}/>
      <span className="ml-auto px-1.5 py-0.5 rounded bg-[#2D5A27] text-white text-[9px] font-bold uppercase tracking-wider"
            data-testid={`sr-completed-${r.id}`}>Done</span>
    </div>
  );
}

export function ScheduledInfo({ r }) {
  const veh = vehicleLabel(r);
  return (
    <div className="mt-1 flex flex-wrap items-start gap-1 text-[10px]">
      <DelayChip info={r.service_delay} faded={["CANCELLED", "REJECTED"].includes(r.status)} testid={`sr-delay-chip-${r.id}`}/>
      <DueChip due={r.customer_due} testid={`sr-due-chip-${r.id}`}/>
      {veh && (
        <span data-testid={`sr-vehicle-access-${r.id}`}
              className={`px-1.5 py-0.5 rounded font-semibold ${r.vehicle_access === false ? "bg-[#FEF3F2] text-[#B42318]" : "bg-[#E8EEF8] text-[#0B2B66]"}`}>
          Access: {veh}
        </span>
      )}
      {(r.scheduled_date || r.assigned_staff_name) && (
        <span data-testid={`sr-scheduled-info-${r.id}`}
              className="px-1.5 py-0.5 rounded font-semibold bg-[#DCEEDC] text-[#1A3317]">
          Scheduled{r.scheduled_date ? ` ${new Date(`${r.scheduled_date}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}` : ""}
          {r.scheduled_slot ? ` · ${r.scheduled_slot}` : ""}
          {r.assigned_staff_name ? ` · ${r.assigned_staff_name}` : " · no staff yet"}
          {r.assigned_vehicle_no ? ` · ${r.assigned_vehicle_no}` : ""}
        </span>
      )}
    </div>
  );
}
