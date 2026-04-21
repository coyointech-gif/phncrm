import React, { useEffect, useState } from "react";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { MapContainer, TileLayer, Marker, useMapEvents, useMap } from "react-leaflet";
import L from "leaflet";
import { X, Target, MapPin } from "@phosphor-icons/react";

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

function Click({ onPick }) {
  useMapEvents({ click(e) { onPick(e.latlng.lat, e.latlng.lng); } });
  return null;
}
function Recenter({ lat, lng }) {
  const map = useMap();
  useEffect(() => { if (lat && lng) map.setView([lat, lng], Math.max(map.getZoom(), 13)); }, [lat, lng, map]);
  return null;
}

export default function CustomerForm({ onClose, onSaved, initial }) {
  const [wards, setWards] = useState([]);
  const [lsgds, setLsgds] = useState([]);
  const [form, setForm] = useState(initial || {
    name: "", phone: "", alternate_phone: "", email: "",
    latitude: 10.0, longitude: 76.3,
    address: "", landmark: "", house_no: "", house_name: "",
    ward_id: "", lsgd_id: "",
    vehicle_access: true, customer_type: "residential",
    service_frequency: "weekly",
  });

  useEffect(() => {
    Promise.all([api.get("/locations?type=ward"), api.get("/locations?type=lsgd")])
      .then(([w, l]) => { setWards(w.data); setLsgds(l.data); });
  }, []);

  const useGps = () => {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      (p) => setForm(f => ({ ...f, latitude: p.coords.latitude, longitude: p.coords.longitude })),
      () => toast.error("Location permission denied"),
    );
  };

  const submit = async (e) => {
    e.preventDefault();
    try {
      const payload = {
        ...form,
        latitude: Number(form.latitude), longitude: Number(form.longitude),
        ward_id: form.ward_id || null, lsgd_id: form.lsgd_id || null,
        alternate_phone: form.alternate_phone || null,
        email: form.email || null,
        waste_types: [],
      };
      await api.post("/customers", payload);
      toast.success("Customer created");
      onSaved?.();
      onClose?.();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E5E2D9] rounded-md w-full max-w-3xl max-h-[92vh] overflow-auto" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between p-6 border-b border-[#E5E2D9] sticky top-0 bg-white">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Customer Mgmt</div>
            <div className="font-heading text-lg">New customer</div>
          </div>
          <button onClick={onClose} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16} /></button>
        </div>
        <form onSubmit={submit} className="p-6 space-y-5" data-testid="customer-form">
          <div className="grid grid-cols-2 gap-4">
            <Field label="Name" data-testid="cf-name" value={form.name} onChange={(v) => setForm(f => ({ ...f, name: v }))} required />
            <Field label="Phone" data-testid="cf-phone" value={form.phone} onChange={(v) => setForm(f => ({ ...f, phone: v }))} required />
            <Field label="Alternate phone" value={form.alternate_phone} onChange={(v) => setForm(f => ({ ...f, alternate_phone: v }))} />
            <Field label="Email" type="email" value={form.email} onChange={(v) => setForm(f => ({ ...f, email: v }))} />
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2 flex items-center gap-2">
              <MapPin size={12} /> GPS Location (click map to pick)
            </div>
            <div className="h-64 border border-[#E5E2D9] rounded-md overflow-hidden">
              <MapContainer center={[form.latitude, form.longitude]} zoom={12} style={{ height: "100%", width: "100%" }}>
                <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; OSM'/>
                <Click onPick={(lat, lng) => setForm(f => ({ ...f, latitude: lat, longitude: lng }))} />
                <Recenter lat={form.latitude} lng={form.longitude} />
                <Marker position={[form.latitude, form.longitude]} />
              </MapContainer>
            </div>
            <div className="flex items-center gap-2 mt-2">
              <input type="number" step="any" required value={form.latitude}
                     onChange={(e) => setForm(f => ({ ...f, latitude: e.target.value }))}
                     className="h-9 px-2 border border-[#E5E2D9] rounded-md font-mono text-sm flex-1" />
              <input type="number" step="any" required value={form.longitude}
                     onChange={(e) => setForm(f => ({ ...f, longitude: e.target.value }))}
                     className="h-9 px-2 border border-[#E5E2D9] rounded-md font-mono text-sm flex-1" />
              <button type="button" onClick={useGps}
                      className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1.5">
                <Target size={12} /> My location
              </button>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Address" value={form.address} onChange={(v) => setForm(f => ({ ...f, address: v }))} />
            <Field label="Landmark" value={form.landmark} onChange={(v) => setForm(f => ({ ...f, landmark: v }))} />
            <Field label="House no" value={form.house_no} onChange={(v) => setForm(f => ({ ...f, house_no: v }))} />
            <Field label="House name" value={form.house_name} onChange={(v) => setForm(f => ({ ...f, house_name: v }))} />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <SelectField label="Ward" value={form.ward_id} onChange={(v) => setForm(f => ({ ...f, ward_id: v }))}
                         options={[{ value: "", label: "— none —" }, ...wards.map(w => ({ value: w.id, label: w.name }))]} />
            <SelectField label="LSGD" value={form.lsgd_id} onChange={(v) => setForm(f => ({ ...f, lsgd_id: v }))}
                         options={[{ value: "", label: "— none —" }, ...lsgds.map(w => ({ value: w.id, label: w.name }))]} />
            <SelectField label="Type" value={form.customer_type} onChange={(v) => setForm(f => ({ ...f, customer_type: v }))}
                         options={[{ value: "residential", label: "Residential" }, { value: "commercial", label: "Commercial" }]} />
            <SelectField label="Service frequency" value={form.service_frequency} onChange={(v) => setForm(f => ({ ...f, service_frequency: v }))}
                         options={[{ value: "weekly", label: "Weekly" }, { value: "bi-weekly", label: "Bi-weekly" }, { value: "monthly", label: "Monthly" }]} />
          </div>
          <div className="pt-4 flex gap-3">
            <button type="submit" data-testid="cf-save"
                    className="flex-1 h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
              Save customer
            </button>
            <button type="button" onClick={onClose}
                    className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
          </div>
        </form>
      </div>
    </div>
  );
}

function Field({ label, value, onChange, type = "text", required, ...rest }) {
  return (
    <div>
      <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{label}</label>
      <input {...rest} type={type} value={value || ""}
             required={required}
             onChange={(e) => onChange(e.target.value)}
             className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md" />
    </div>
  );
}
function SelectField({ label, value, onChange, options }) {
  return (
    <div>
      <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{label}</label>
      <select value={value || ""} onChange={(e) => onChange(e.target.value)}
              className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
        {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}
