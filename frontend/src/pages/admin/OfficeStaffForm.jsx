import React, { useEffect, useState } from "react";
import { useNavigate, useParams, useLocation } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { ArrowLeft } from "@phosphor-icons/react";

export default function OfficeStaffForm() {
  const { id } = useParams();
  const loc = useLocation();
  const isEdit = Boolean(id) && loc.pathname.includes("/edit");
  const nav = useNavigate();
  const [form, setForm] = useState({
    name: "", email: "", phone: "", role: "office",
    hourly_rate: 0, base_salary: 0, daily_hours: 8,
    address: "", emergency_contact: "", date_of_joining: "",
    password: "", zone_id: "", district_id: "",
  });
  const [zones, setZones] = useState([]);
  const [districts, setDistricts] = useState([]);
  const [busy, setBusy] = useState(false);
  const [roles, setRoles] = useState([]);   // [{key, label, builtin}]

  // Load the full assignable-role list (built-in + tenant custom roles).
  useEffect(() => {
    api.get("/office-staff/available-roles")
      .then(r => setRoles(r.data.roles || []))
      .catch(() => {
        // Fallback so the form still works if the endpoint is unreachable.
        setRoles([
          { key: "office",  label: "Office Staff", builtin: true },
          { key: "manager", label: "Manager",      builtin: true },
          { key: "hr",      label: "HR",           builtin: true },
        ]);
      });
  }, []);

  useEffect(() => {
    api.get("/zones").then(r => setZones(r.data || [])).catch(() => {});
    api.get("/locations", { params: { type: "district" } }).then(r => setDistricts(r.data || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (isEdit) {
      api.get(`/office-staff/${id}`).then(r => {
        setForm({
          name: r.data.name || "",
          email: r.data.email || "",
          phone: r.data.phone || "",
          role: r.data.role || "office",
          hourly_rate: r.data.hourly_rate || 0,
          base_salary: r.data.base_salary || 0,
          daily_hours: r.data.daily_hours ?? 8,
          address: r.data.address || "",
          emergency_contact: r.data.emergency_contact || "",
          date_of_joining: r.data.date_of_joining || "",
          password: "", zone_id: r.data.zone_id || "", district_id: r.data.district_id || "",
        });
      }).catch(e => toast.error(formatApiError(e)));
    }
  }, [isEdit, id]);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const payload = {
        name: form.name, phone: form.phone || null, role: form.role,
        hourly_rate: Number(form.hourly_rate) || 0,
        base_salary: Number(form.base_salary) || 0,
        daily_hours: form.daily_hours === "" ? null : Number(form.daily_hours),
        address: form.address || null,
        emergency_contact: form.emergency_contact || null,
        date_of_joining: form.date_of_joining || null,
        zone_id: form.zone_id, district_id: form.district_id,
      };
      if (isEdit) {
        if (form.password) payload.password = form.password;
        await api.put(`/office-staff/${id}`, payload);
      } else {
        payload.email = form.email;
        payload.password = form.password || "ChangeMe@123";
        await api.post("/office-staff", payload);
      }
      toast.success(isEdit ? "Updated" : "Created");
      nav("/admin/staff-mgmt");
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <AppShell title={isEdit ? "Edit Staff" : "Create Staff"} subtitle="Staff Management"
      actions={
        <button onClick={() => nav("/admin/staff-mgmt")}
                className="inline-flex items-center gap-2 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm">
          <ArrowLeft size={14}/>Back
        </button>
      }>
      <form onSubmit={submit} className="max-w-2xl bg-white border border-[#E5E2D9] rounded-md p-6 grid grid-cols-2 gap-4" data-testid="office-staff-form">
        <F label="Name" value={form.name} onChange={v => setForm(f => ({...f, name: v}))} required testid="of-name"/>
        <F label="Email" type="email" value={form.email} onChange={v => setForm(f => ({...f, email: v}))} required disabled={isEdit} testid="of-email"/>
        <F label="Phone" value={form.phone} onChange={v => setForm(f => ({...f, phone: v}))} testid="of-phone"/>
        <div>
          <L>Role</L>
          <select data-testid="of-role" value={form.role} onChange={e => setForm(f => ({...f, role: e.target.value}))}
                  className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
            {(() => {
              const built = roles.filter(r => r.builtin);
              const custom = roles.filter(r => !r.builtin);
              return (
                <>
                  {built.length > 0 && (
                    <optgroup label="Built-in roles">
                      {built.map(r => (
                        <option key={r.key} value={r.key}>{r.label}</option>
                      ))}
                    </optgroup>
                  )}
                  {custom.length > 0 && (
                    <optgroup label="Custom roles">
                      {custom.map(r => (
                        <option key={r.key} value={r.key}>{r.label}</option>
                      ))}
                    </optgroup>
                  )}
                </>
              );
            })()}
          </select>
        </div>
        <F label={isEdit ? "New Password (optional)" : "Password"} type="password" value={form.password}
           onChange={v => setForm(f => ({...f, password: v}))} required={!isEdit} testid="of-password"/>
        <F label="Hourly Rate (₹)" value={form.hourly_rate} onChange={v => setForm(f => ({...f, hourly_rate: v}))} testid="of-hourly"/>
        <F label="Base Salary (₹)" value={form.base_salary} onChange={v => setForm(f => ({...f, base_salary: v}))}/>
        <F label="Daily Duty Hours" value={form.daily_hours} onChange={v => setForm(f => ({...f, daily_hours: v}))} testid="of-daily"/>
        <F label="Date of Joining" value={form.date_of_joining} onChange={v => setForm(f => ({...f, date_of_joining: v}))}/>
        <F label="Emergency Contact" value={form.emergency_contact} onChange={v => setForm(f => ({...f, emergency_contact: v}))}/>
        {form.role === "manager" && <>
          <div>
            <L>Assigned Zone</L>
            <select data-testid="of-zone" value={form.zone_id} onChange={e => setForm(f => ({...f, zone_id: e.target.value}))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
              <option value="">— None —</option>{zones.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}
            </select>
          </div>
          <div>
            <L>Assigned District</L>
            <select data-testid="of-district" value={form.district_id} onChange={e => setForm(f => ({...f, district_id: e.target.value}))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
              <option value="">— None —</option>{districts.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <p className="col-span-2 text-[11px] text-[#5C5A55] -mt-2">Managers see customer AI analytics only for customers in this zone and district. With neither set, they see none.</p>
        </>}
        <div className="col-span-2">
          <L>Address</L>
          <textarea value={form.address} onChange={e => setForm(f => ({...f, address: e.target.value}))} rows={2}
                    className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>
        <button type="submit" disabled={busy} data-testid="of-save"
                className="col-span-2 h-10 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium">
          {busy ? "Saving…" : isEdit ? "Update" : "Create staff"}
        </button>
      </form>
    </AppShell>
  );
}

const L = ({ children }) => (
  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{children}</label>
);
const F = ({ label, value, onChange, required, disabled, type = "text", testid }) => (
  <div>
    <L>{label}</L>
    <input data-testid={testid} type={type} required={required} disabled={disabled} value={value}
           onChange={e => onChange(e.target.value)}
           className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md disabled:bg-[#F7F6F2]"/>
  </div>
);
