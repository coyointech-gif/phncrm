import React, { useEffect, useState } from "react";
import { custApi, formatErr } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { toast } from "sonner";
import {
  User, Phone, Envelope, House, MapPin, IdentificationCard, Truck,
  CheckCircle, PencilSimple, FloppyDisk, X, Leaf, ArrowSquareOut,
  Calendar, Tag, Buildings,
} from "@phosphor-icons/react";

const VEHICLE_TYPES = ["", "two_wheeler", "three_wheeler", "four_wheeler", "tempo", "truck", "other"];

export default function MeProfile() {
  const [me, setMe] = useState(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const { logout } = useCustAuth();

  const load = async () => {
    try {
      const r = await custApi.get("/me");
      setMe(r.data);
      setForm({
        name: r.data.name || "",
        alternate_phone: r.data.alternate_phone || "",
        email: r.data.email || "",
        address: r.data.address || "",
        landmark: r.data.landmark || "",
        house_no: r.data.house_no || "",
        house_name: r.data.house_name || "",
        haritha_mithram_id: r.data.haritha_mithram_id || "",
        latitude: r.data.latitude || "",
        longitude: r.data.longitude || "",
        vehicle_access: r.data.vehicle_access || false,
        vehicle_type: r.data.vehicle_type || "",
        primary_waste_types: r.data.primary_waste_types || [],
        auto_schedule_frequency: r.data.auto_schedule_frequency || "on_demand",
      });
    } catch (e) { toast.error(formatErr(e)); }
  };
  useEffect(() => { load(); }, []);

  // Iter 73 — D-BMW waste-type catalogue for the "primary waste" chips.
  // Uses the customer-scoped `/me/waste-categories` endpoint so we
  // respect tenant isolation. Falls back silently if unreachable.
  const [primaryOptions, setPrimaryOptions] = useState([]);
  useEffect(() => {
    custApi.get("/me/waste-categories")
      .then(r => {
        const bmw = (r.data || []).find(c => c.category === "D-BMW");
        setPrimaryOptions(bmw?.types || []);
      })
      .catch(() => {});
  }, []);
  const togglePrimaryWaste = (id) => setForm(s => ({
    ...s,
    primary_waste_types: (s.primary_waste_types || []).includes(id)
      ? s.primary_waste_types.filter(x => x !== id)
      : [...(s.primary_waste_types || []), id],
  }));

  const save = async () => {
    setBusy(true);
    try {
      const payload = { ...form };
      payload.latitude = payload.latitude === "" ? null : Number(payload.latitude);
      payload.longitude = payload.longitude === "" ? null : Number(payload.longitude);
      await custApi.put("/me", payload);
      toast.success("Profile updated");
      setEditing(false);
      load();
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  const useGps = () => {
    if (!navigator.geolocation) return toast.error("GPS not supported");
    navigator.geolocation.getCurrentPosition(
      pos => {
        setForm(s => ({ ...s, latitude: pos.coords.latitude.toFixed(6), longitude: pos.coords.longitude.toFixed(6) }));
        toast.success("Location captured");
      },
      err => toast.error("GPS denied: " + err.message),
    );
  };

  if (!me) return <div className="p-8 text-center text-sm text-[#5C5A55]" data-testid="mp-loading">Loading…</div>;

  return (
    <div className="space-y-4 pb-4" data-testid="me-profile">
      {/* Hero card */}
      <div className="bg-gradient-to-br from-[#2D5A27] to-[#3F7A37] text-white rounded-md p-5">
        <div className="flex items-center gap-2 text-[10px] uppercase tracking-[0.2em] opacity-80">
          <User size={11} weight="fill"/> My Profile
        </div>
        <h1 className="font-heading text-2xl mt-1">{me.name}</h1>
        <div className="text-xs opacity-90 mt-1 inline-flex items-center gap-2">
          <span className="font-mono">{me.customer_code || "—"}</span>
          {me.status === "active" && <span className="inline-flex items-center gap-1 bg-white/15 rounded px-1.5 py-0.5"><CheckCircle size={10} weight="fill"/>{me.status}</span>}
        </div>
      </div>

      {/* Action bar */}
      <div className="flex items-center gap-2">
        {!editing ? (
          <button onClick={() => setEditing(true)} data-testid="mp-edit"
                  className="h-10 px-3 inline-flex items-center gap-2 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
            <PencilSimple size={14}/>Edit profile
          </button>
        ) : (
          <>
            <button onClick={save} disabled={busy} data-testid="mp-save"
                    className="h-10 px-3 inline-flex items-center gap-2 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium">
              <FloppyDisk size={14}/>{busy ? "Saving…" : "Save"}
            </button>
            <button onClick={() => { setEditing(false); load(); }} data-testid="mp-cancel"
                    className="h-10 px-3 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm">
              <X size={14}/>Cancel
            </button>
          </>
        )}
        <button onClick={logout} data-testid="mp-logout"
                className="ml-auto h-10 px-3 text-xs text-[#7A2E18] hover:underline">
          Logout
        </button>
      </div>

      {/* Iter 73 — Your primary waste (D-BMW) — sits above Personal so
          the customer can update their declared waste in one tap. */}
      <div className="bg-[#EFF3EE] border border-[#D4E0D1] rounded-md p-4"
            data-testid="mp-primary-waste-section">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#2D5A27] font-semibold">
          Your primary waste
        </div>
        <div className="text-[12px] text-[#5C5A55] mt-0.5">
          {editing
            ? "Tap the items you regularly dispose of. Multi-select."
            : "Items you regularly dispose of."}
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {primaryOptions.length === 0 && (
            <div className="text-[11px] text-[#8A8780] italic">
              {editing ? "Loading options…" : "No selection yet."}
            </div>
          )}
          {primaryOptions.map(o => {
            const arr = (editing ? form.primary_waste_types : me.primary_waste_types) || [];
            const on = arr.includes(o.id);
            if (!editing && !on) return null;  // read-only: show only selected chips
            return editing ? (
              <button key={o.id} type="button"
                      onClick={() => togglePrimaryWaste(o.id)}
                      data-testid={`mp-primary-waste-${o.id}`}
                      aria-pressed={on}
                      className={`h-9 px-3 rounded-full border text-xs font-medium transition-colors ${
                        on
                          ? "bg-[#2D5A27] text-white border-[#2D5A27]"
                          : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:border-[#2D5A27]"
                      }`}>
                {on ? "✓ " : ""}{o.name}
              </button>
            ) : (
              <span key={o.id}
                    data-testid={`mp-primary-waste-chip-${o.id}`}
                    className="h-9 px-3 inline-flex items-center rounded-full bg-white border border-[#D4E0D1] text-xs text-[#2D5A27] font-medium">
                ✓ {o.name}
              </span>
            );
          })}
          {!editing && (me.primary_waste_types || []).length === 0 && primaryOptions.length > 0 && (
            <button type="button"
                    onClick={() => setEditing(true)}
                    data-testid="mp-primary-waste-add"
                    className="h-9 px-3 rounded-full border border-dashed border-[#2D5A27] text-xs text-[#2D5A27] font-medium hover:bg-white">
              + Add your primary waste
            </button>
          )}
        </div>
      </div>

      {/* Iter 75 — Pickup schedule preference. Customer picks how often
          they want us to auto-book the next SR after each one completes.
          Ad-hoc / on-demand is the safe default (nothing recurring). */}
      <div className="bg-[#F0F4F8] border border-[#BBDEFB] rounded-md p-4"
            data-testid="mp-auto-schedule-section">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#0D47A1] font-semibold">
          Pickup schedule
        </div>
        <div className="text-[12px] text-[#5C5A55] mt-0.5">
          {editing
            ? "How often should we auto-book your next pickup?"
            : "Your pickup preference."}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          {[
            { id: "on_demand", label: "On-demand only", hint: "I'll request when I need it" },
            { id: "weekly", label: "Every week", hint: "Auto-book every 7 days" },
            { id: "alt_weekly", label: "Alternate week", hint: "Auto-book every 14 days" },
            { id: "monthly", label: "Monthly once", hint: "Auto-book every 30 days" },
          ].map(o => {
            const current = (editing ? form.auto_schedule_frequency : me.auto_schedule_frequency) || "on_demand";
            const on = current === o.id;
            if (!editing && !on) return null;
            return editing ? (
              <button key={o.id} type="button"
                      onClick={() => setForm(s => ({ ...s, auto_schedule_frequency: o.id }))}
                      data-testid={`mp-auto-schedule-${o.id}`}
                      aria-pressed={on}
                      className={`text-left rounded-md border p-3 transition-colors ${
                        on
                          ? "bg-[#0D47A1] text-white border-[#0D47A1]"
                          : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:border-[#0D47A1]"
                      }`}>
                <div className="text-sm font-semibold flex items-center gap-1.5">
                  {on ? "✓ " : ""}{o.label}
                </div>
                <div className={`text-[10px] mt-0.5 ${on ? "opacity-80" : "text-[#8A8780]"}`}>
                  {o.hint}
                </div>
              </button>
            ) : (
              <div key={o.id}
                    data-testid={`mp-auto-schedule-chip-${o.id}`}
                    className="text-left rounded-md border border-[#BBDEFB] bg-white p-3">
                <div className="text-sm font-semibold text-[#0D47A1]">✓ {o.label}</div>
                <div className="text-[10px] mt-0.5 text-[#5C5A55]">{o.hint}</div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Personal */}
      <Section title="Personal" icon={User}>
        <Field label="Full name" icon={User}>
          {editing ? (
            <input value={form.name} onChange={e => setForm(s => ({ ...s, name: e.target.value }))}
                   data-testid="mp-name" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
          ) : me.name}
        </Field>
        <Field label="Phone (login)" icon={Phone} hint="Contact admin to change">
          <span className="font-mono text-sm text-[#5C5A55]">{me.phone}</span>
        </Field>
        <Field label="Alternate phone" icon={Phone}>
          {editing ? (
            <input value={form.alternate_phone} onChange={e => setForm(s => ({ ...s, alternate_phone: e.target.value }))}
                   data-testid="mp-alt-phone" placeholder="Optional"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
          ) : (me.alternate_phone || "—")}
        </Field>
        <Field label="Email" icon={Envelope}>
          {editing ? (
            <input type="email" value={form.email} onChange={e => setForm(s => ({ ...s, email: e.target.value }))}
                   data-testid="mp-email"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
          ) : (me.email || "—")}
        </Field>
      </Section>

      {/* Address */}
      <Section title="Address" icon={House}>
        <Field label="Address" icon={MapPin}>
          {editing ? (
            <textarea rows={2} value={form.address} onChange={e => setForm(s => ({ ...s, address: e.target.value }))}
                      data-testid="mp-address"
                      className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
          ) : (me.address || "—")}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="House #">
            {editing ? (
              <input value={form.house_no} onChange={e => setForm(s => ({ ...s, house_no: e.target.value }))}
                     data-testid="mp-house-no"
                     className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
            ) : (me.house_no || "—")}
          </Field>
          <Field label="House name">
            {editing ? (
              <input value={form.house_name} onChange={e => setForm(s => ({ ...s, house_name: e.target.value }))}
                     data-testid="mp-house-name"
                     className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
            ) : (me.house_name || "—")}
          </Field>
        </div>
        <Field label="Landmark">
          {editing ? (
            <input value={form.landmark} onChange={e => setForm(s => ({ ...s, landmark: e.target.value }))}
                   data-testid="mp-landmark"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
          ) : (me.landmark || "—")}
        </Field>
        <Field label="GPS location">
          {editing ? (
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <input value={form.latitude} onChange={e => setForm(s => ({ ...s, latitude: e.target.value }))}
                       placeholder="Latitude" data-testid="mp-lat"
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
                <input value={form.longitude} onChange={e => setForm(s => ({ ...s, longitude: e.target.value }))}
                       placeholder="Longitude" data-testid="mp-lng"
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
              </div>
              <button onClick={useGps} type="button" data-testid="mp-gps"
                      className="text-xs text-[#2D5A27] hover:underline inline-flex items-center gap-1">
                <MapPin size={12}/>Use my current location
              </button>
            </div>
          ) : (me.latitude && me.longitude
              ? <a href={`https://www.google.com/maps?q=${me.latitude},${me.longitude}`}
                    target="_blank" rel="noopener" className="text-[#2D5A27] hover:underline font-mono text-xs inline-flex items-center gap-1">
                  {Number(me.latitude).toFixed(5)}, {Number(me.longitude).toFixed(5)} <ArrowSquareOut size={11}/>
                </a>
              : "—")}
        </Field>
      </Section>

      {/* Service zone (read-only — admin controls) */}
      <Section title="Health Zone & LSGD" icon={Buildings} subtitle="Managed by admin — contact support to change">
        <Field label="State"><span>{me.state_name || "—"}</span></Field>
        <Field label="District"><span>{me.district_name || "—"}</span></Field>
        <Field label="LSGD"><span>{me.lsgd_name || "—"}</span></Field>
        <Field label="Ward"><span>{me.ward_name || "—"}</span></Field>
        <Field label="Health zone">
          {me.zone_name ? (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[10px] uppercase tracking-[0.18em] bg-[#D4E0D1] text-[#2D5A27]">
              {me.zone_name}
            </span>
          ) : <span className="text-[10px] text-[#7A2E18] bg-[#F4C7B9] px-2 py-0.5 rounded uppercase tracking-wider">No zone mapped</span>}
        </Field>
      </Section>

      {/* Service preferences */}
      <Section title="Service" icon={Calendar}>
        <Field label="Customer type" icon={Tag}>
          <span className="capitalize">{me.customer_type?.replace(/_/g, " ") || "—"}</span>
        </Field>
        <Field label="Pickup frequency">
          <span className="capitalize">{me.service_frequency?.replace(/_/g, " ") || "—"}</span>
        </Field>
        <Field label="Service status">
          <span className={`text-[10px] px-2 py-0.5 rounded uppercase tracking-wider ${
            me.service_status === "active" ? "bg-[#D4E0D1] text-[#2D5A27]" :
            me.service_status === "stopped" ? "bg-[#F4C7B9] text-[#7A2E18]" :
            "bg-[#F9E4B7] text-[#7A5A11]"
          }`}>{(me.service_status || "active").replace(/_/g, " ")}</span>
        </Field>
        <Field label="Vehicle access" icon={Truck}>
          {editing ? (
            <label className="inline-flex items-center gap-2">
              <input type="checkbox" checked={form.vehicle_access}
                     onChange={e => setForm(s => ({ ...s, vehicle_access: e.target.checked }))}
                     data-testid="mp-veh-acc" className="accent-[#2D5A27]"/>
              <span className="text-sm">Yes, vehicle can reach my address</span>
            </label>
          ) : (me.vehicle_access ? "Yes" : "No")}
        </Field>
        {(editing || me.vehicle_type) && (
          <Field label="Vehicle type">
            {editing ? (
              <select value={form.vehicle_type}
                       onChange={e => setForm(s => ({ ...s, vehicle_type: e.target.value }))}
                       data-testid="mp-veh-type"
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white">
                {VEHICLE_TYPES.map(v => <option key={v} value={v}>{v ? v.replace(/_/g, " ") : "Select…"}</option>)}
              </select>
            ) : (me.vehicle_type ? me.vehicle_type.replace(/_/g, " ") : "—")}
          </Field>
        )}
      </Section>

      {/* Compliance */}
      <Section title="Compliance" icon={IdentificationCard}>
        <Field label="Haritha Mithram ID">
          {editing ? (
            <input value={form.haritha_mithram_id} onChange={e => setForm(s => ({ ...s, haritha_mithram_id: e.target.value }))}
                   data-testid="mp-hm-id" placeholder="Optional"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
          ) : (me.haritha_mithram_id || "—")}
        </Field>
        <Field label="Member since" icon={Leaf}>
          <span className="text-[#5C5A55]">{me.created_at ? new Date(me.created_at).toLocaleDateString(undefined, {year:'numeric', month:'long', day:'numeric'}) : "—"}</span>
        </Field>
      </Section>
    </div>
  );
}

const Section = ({ title, subtitle, icon: I, children }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
    <div className="px-4 py-2.5 border-b border-[#E5E2D9] flex items-center gap-2">
      {I && <I size={13} className="text-[#2D5A27]"/>}
      <div>
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">{title}</div>
        {subtitle && <div className="text-[10px] text-[#8A8780]">{subtitle}</div>}
      </div>
    </div>
    <div className="divide-y divide-[#F0ECE3]">{children}</div>
  </div>
);

const Field = ({ label, icon: I, hint, children }) => (
  <div className="px-4 py-3">
    <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] inline-flex items-center gap-1 mb-1">
      {I && <I size={10}/>}{label}
      {hint && <span className="ml-auto text-[9px] text-[#8A8780] opacity-70">{hint}</span>}
    </div>
    <div className="text-sm">{children}</div>
  </div>
);
