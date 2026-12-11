import React, { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { MapContainer, TileLayer, Marker, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  User, Phone, EnvelopeSimple, LockKey, ArrowRight, Crosshair, House, Buildings, Briefcase, FirstAidKit,
  Storefront, PencilSimple, CheckCircle,
} from "@phosphor-icons/react";
import { custApi, formatErr, CUST_TOKEN_KEY, CUST_USER_KEY } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { fetchGps, reverseGeocode } from "../../lib/gps";
import { LIGHT_TILES, LIGHT_ATTR } from "../../lib/mapStyle";
import { AuthShell, AuthCard, AuthField, PrimaryBtn, CodeBoxes, DevCode, MASCOT_SIGNUP } from "./auth/AuthUI";

const STEPS = ["Personal Details", "Verify & Secure", "Confirmation"];
const PLACES = [
  { key: "home", label: "Home", icon: House }, { key: "hostel", label: "Hostel", icon: Buildings },
  { key: "office", label: "Office", icon: Briefcase }, { key: "clinic", label: "Clinic", icon: FirstAidKit },
  { key: "commercial", label: "Commercial", icon: Storefront }, { key: "custom", label: "Custom", icon: PencilSimple },
];
const weakPin = (p) => /^(\d)\1{5}$/.test(p) || p === "123456" || p === "654321";
const pinIcon = L.divIcon({
  className: "", iconSize: [36, 46], iconAnchor: [18, 44],
  html: `<div style="width:36px;height:36px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:#E11D2E;box-shadow:0 6px 16px rgba(225,29,46,.45);display:flex;align-items:center;justify-content:center"><div style="transform:rotate(45deg);width:12px;height:12px;border-radius:50%;background:#fff"></div></div>`,
});

function Stepper({ step }) {
  return (
    <div className="flex items-start justify-between px-1 mb-5" data-testid="signup-stepper">
      {STEPS.map((s, i) => (
        <React.Fragment key={s}>
          <div className="flex flex-col items-center gap-1.5 w-[86px]">
            <div className={`w-9 h-9 rounded-full flex items-center justify-center font-bold text-[15px] transition-colors ${
              i < step ? "bg-[#16A34A] text-white" : i === step ? "bg-[#E11D2E] text-white shadow-[0_6px_14px_rgba(225,29,46,.35)]" : "border-2 border-[#D1D5DB] text-[#4B5563] bg-white"}`}>
              {i < step ? <CheckCircle size={18} weight="bold"/> : i + 1}
            </div>
            <div className={`text-[11px] text-center leading-tight ${i === step ? "font-bold text-[#0B1340]" : "text-[#4B5563]"}`}>{s}</div>
          </div>
          {i < STEPS.length - 1 && <div className={`flex-1 h-[2px] mt-[18px] ${i < step ? "bg-[#E11D2E]" : "bg-[#E5E7EB]"}`}/>}
        </React.Fragment>
      ))}
    </div>
  );
}

function Recenter({ pos }) {
  const map = useMap();
  useEffect(() => { if (pos) map.setView(pos, 17, { animate: true }); }, [pos?.[0], pos?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
function TapToMove({ onPick }) { useMapEvents({ click: (e) => onPick([e.latlng.lat, e.latlng.lng]) }); return null; }

function PlaceStep({ onDone }) {
  const [pos, setPos] = useState(null);
  const [center, setCenter] = useState(null);
  const [address, setAddress] = useState("");
  const [label, setLabel] = useState("home");
  const [custom, setCustom] = useState("");
  const [busy, setBusy] = useState(false);
  const [locating, setLocating] = useState(false);

  const lookup = async (p) => {
    try {
      const g = await reverseGeocode(p[0], p[1]);
      setAddress(g.display_name || [g.house_number, g.road, g.neighbourhood, g.city].filter(Boolean).join(", "));
    } catch { /* address stays editable */ }
  };
  const locate = async () => {
    setLocating(true);
    try {
      const g = await fetchGps();
      const p = [g.latitude, g.longitude];
      setPos(p); setCenter(p); lookup(p);
    } catch (e) {
      toast.error(e.message || "Couldn't get your location — tap the map to place your pin");
      if (!pos) setCenter([10.0, 76.3]);
    }
    setLocating(false);
  };
  useEffect(() => { locate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const move = (p) => { setPos(p); lookup(p); };

  const save = async () => {
    if (!pos) return toast.error("Allow location or tap the map to place your pin");
    if (label === "custom" && !custom.trim()) return toast.error("Type a name for this place");
    setBusy(true);
    try {
      const r = await custApi.post("/me/saved-places", { latitude: pos[0], longitude: pos[1], address, label,
        custom_label: label === "custom" ? custom.trim() : null });
      onDone(r.data.customer);
    } catch (e) { toast.error(formatErr(e)); setBusy(false); }
  };

  return (
    <div className="space-y-4" data-testid="signup-step-location">
      <div>
        <h2 className="font-display font-black text-[24px] text-[#0B1340]">Save your location</h2>
        <p className="text-[14px] text-[#4B5563]">So doctors, labs and ambulances can reach you fast.</p>
      </div>
      <div className="relative h-56 rounded-2xl overflow-hidden border border-[#E5E7EB]" data-testid="signup-map">
        {center ? (
          <MapContainer center={center} zoom={17} style={{ height: "100%", width: "100%" }} zoomControl={false} attributionControl={false}>
            <TileLayer url={LIGHT_TILES} attribution={LIGHT_ATTR}/>
            <Recenter pos={center}/>
            <TapToMove onPick={move}/>
            {pos && <Marker position={pos} icon={pinIcon} draggable
                            eventHandlers={{ dragend: (e) => { const l = e.target.getLatLng(); move([l.lat, l.lng]); } }}/>}
          </MapContainer>
        ) : (
          <div className="h-full flex items-center justify-center text-[13px] text-[#6B7280] bg-[#F9FAFB]">Finding you…</div>
        )}
        <button type="button" onClick={locate} disabled={locating} data-testid="signup-locate"
                className="absolute z-[500] right-3 bottom-3 h-10 px-3 rounded-full bg-white shadow-md text-[13px] font-semibold text-[#E11D2E] inline-flex items-center gap-1.5">
          <Crosshair size={16} weight="bold" className={locating ? "animate-spin" : ""}/>{locating ? "Locating…" : "My location"}
        </button>
      </div>
      <div className="text-[11px] text-[#6B7280] -mt-2">Drag the pin or tap the map to adjust.</div>
      <textarea value={address} onChange={(e) => setAddress(e.target.value)} rows={2} placeholder="Address (auto-filled)"
                data-testid="signup-address"
                className="w-full rounded-2xl border border-[#E5E7EB] px-4 py-3 text-[14px] outline-none focus:border-[#E11D2E] resize-none"/>
      <div>
        <div className="text-[14px] font-bold text-[#0B1340] mb-2">Save as</div>
        <div className="grid grid-cols-3 gap-2">
          {PLACES.map(({ key, label: l, icon: Icon }) => (
            <button key={key} type="button" onClick={() => setLabel(key)} data-testid={`signup-place-${key}`}
                    className={`h-11 rounded-xl border text-[13px] font-semibold inline-flex items-center justify-center gap-1.5 transition-colors ${
                      label === key ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#E5E7EB] text-[#374151] bg-white"}`}>
              <Icon size={16} weight={label === key ? "fill" : "regular"}/>{l}
            </button>
          ))}
        </div>
        {label === "custom" && (
          <input value={custom} onChange={(e) => setCustom(e.target.value)} maxLength={40} placeholder="e.g. Mom's house"
                 data-testid="signup-place-custom-name" autoFocus
                 className="mt-2 w-full h-11 rounded-xl border border-[#E5E7EB] px-4 text-[14px] outline-none focus:border-[#E11D2E]"/>
        )}
      </div>
      <PrimaryBtn onClick={save} disabled={busy || !pos} data-testid="signup-save-location">
        {busy ? "Saving…" : <>Save &amp; Start <ArrowRight size={20} weight="bold"/></>}
      </PrimaryBtn>
    </div>
  );
}

// Quick health sign-up: details → phone OTP → location. Waste-management services need the full profile later.
export default function MeSignup() {
  const { customer } = useCustAuth();
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ name: "", phone: "", email: "", pin: "", pin2: "" });
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [sentTo, setSentTo] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [loading, setLoading] = useState(false);
  const [dup, setDup] = useState(false);
  const created = useRef(null);
  const lastSent = useRef("");

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  if (customer && !created.current) return <Navigate to="/me" replace/>;
  const set = (k) => (e) => setF({ ...f, [k]: k === "phone" || k.startsWith("pin") ? e.target.value.replace(/\D/g, "").slice(0, k === "phone" ? 10 : 6) : e.target.value });
  const body = () => ({ name: f.name.trim(), phone: f.phone, email: f.email.trim() || null, pin: f.pin });

  const sendCode = async () => {
    setLoading(true); setDup(false);
    try {
      const r = await custApi.post("/public/quick-signup/otp", body());
      setDevOtp(r.data.dev_otp || ""); setOtp(""); setCooldown(30);
      lastSent.current = `${f.phone}|${f.email.trim()}`;
      toast.dismiss();
      setSentTo(r.data.sent_via?.includes("sms") ? `by SMS to ${r.data.masked_phone}` : r.data.sent_via?.includes("email") ? "to your email" : `to ${r.data.masked_phone}`);
      setStep(1);
    } catch (e) {
      const d = e?.response?.data?.detail;
      if (d && typeof d === "object" && d.code === "phone_already_registered") setDup(true);
      else toast.error(formatErr(e));
    }
    setLoading(false);
  };

  const submitDetails = (e) => {
    e.preventDefault();
    if (f.name.trim().length < 2) return toast.error("Enter your full name");
    if (!/^[6-9]\d{9}$/.test(f.phone)) return toast.error("Enter a valid 10-digit mobile number");
    if (f.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) return toast.error("Enter a valid email or leave it empty");
    if (f.pin.length !== 6) return toast.error("Passcode must be 6 digits");
    if (weakPin(f.pin)) return toast.error("Please pick a less predictable passcode");
    if (f.pin !== f.pin2) return toast.error("Both passcodes must match");
    // Same number and a code already on its way → go straight back to the code screen.
    if (cooldown > 0 && lastSent.current === `${f.phone}|${f.email.trim()}`) { toast.dismiss(); setStep(1); return; }
    sendCode();
  };

  const verify = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const r = await custApi.post("/public/quick-signup/verify", { ...body(), otp });
      localStorage.setItem(CUST_TOKEN_KEY, r.data.token);
      created.current = r.data.customer;
      toast.dismiss();
      toast.success("Phone verified");
      setStep(2);
    } catch (e2) { toast.error(formatErr(e2)); }
    setLoading(false);
  };

  const finish = (c) => {
    localStorage.setItem(CUST_USER_KEY, JSON.stringify(c || created.current));
    toast.success("Welcome to Rescigo Health");
    window.location.assign("/me/health");
  };

  return (
    <AuthShell testid="me-signup" mascot={MASCOT_SIGNUP} backTo={step === 0 ? "/me/login" : undefined}
               title1="Create Your" title2="Account" subtitle="Your journey to better healthcare starts here.">
      <Stepper step={step}/>
      <AuthCard>
        {step === 0 && (
          <form onSubmit={submitDetails} noValidate className="space-y-3" data-testid="signup-step-details">
            <h2 className="font-display font-black text-[24px] text-[#0B1340]">Personal Details</h2>
            <p className="text-[14px] text-[#4B5563] -mt-2 mb-1">Tell us a little about yourself.</p>
            <AuthField icon={User} testid="signup-name" placeholder="Full Name" value={f.name} onChange={set("name")} autoComplete="name"/>
            <AuthField icon={Phone} prefix="+91" testid="signup-phone" placeholder="Mobile Number" inputMode="numeric" value={f.phone} onChange={set("phone")}/>
            <AuthField icon={EnvelopeSimple} testid="signup-email" type="email" placeholder="Email Address (optional)" value={f.email} onChange={set("email")} autoComplete="email"/>
            <AuthField icon={LockKey} secret testid="signup-pin" placeholder="Create Passcode (6 digits)" inputMode="numeric" value={f.pin} onChange={set("pin")}/>
            <AuthField icon={LockKey} secret testid="signup-pin2" placeholder="Confirm Passcode (6 digits)" inputMode="numeric" value={f.pin2} onChange={set("pin2")}/>
            {f.pin && f.pin2 && f.pin !== f.pin2 && <div className="text-[12px] text-[#E11D2E]">Passcodes don&apos;t match yet</div>}
            {dup && (
              <div className="rounded-2xl bg-[#FFF1F2] border border-[#FECDD3] p-3 text-[13px] text-[#9F1239]" data-testid="signup-dup">
                This number already has an account. <Link to="/me/login" className="font-bold underline">Log in instead</Link>
              </div>
            )}
            <PrimaryBtn type="submit" disabled={loading} className="!mt-5" data-testid="signup-continue">
              {loading ? "Sending code…" : <>Continue <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
          </form>
        )}
        {step === 1 && (
          <form onSubmit={verify} className="space-y-4" data-testid="signup-step-otp">
            <div>
              <h2 className="font-display font-black text-[24px] text-[#0B1340]">Verify your phone</h2>
              <p className="text-[14px] text-[#4B5563]">Enter the 6-digit code sent {sentTo}.
                <button type="button" onClick={() => setStep(0)} className="ml-1 text-[#E11D2E] font-semibold" data-testid="signup-edit-details">Edit</button></p>
            </div>
            <DevCode code={devOtp} label="your code"/>
            <CodeBoxes value={otp} onChange={setOtp} testid="signup-otp"/>
            <PrimaryBtn type="submit" disabled={loading || otp.length !== 6} data-testid="signup-verify">
              {loading ? "Verifying…" : <>Verify &amp; Continue <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
            <button type="button" onClick={sendCode} disabled={cooldown > 0 || loading} data-testid="signup-resend"
                    className="w-full text-[14px] font-semibold text-[#E11D2E] disabled:text-[#9CA3AF]">
              {cooldown > 0 ? `Resend code in ${cooldown}s` : "Resend code"}
            </button>
          </form>
        )}
        {step === 2 && <PlaceStep onDone={finish}/>}
      </AuthCard>

      {step === 0 && (
        <>
          <div className="mt-6 text-center text-[15px] text-[#0B1340]">
            Already have an account?{" "}
            <Link to="/me/login" className="text-[#E11D2E] font-bold inline-flex items-center gap-1" data-testid="signup-login-link">
              Login Now <ArrowRight size={16} weight="bold"/></Link>
          </div>
          <div className="mt-3 text-center text-[12px] text-[#6B7280]">
            Need waste-management pickups? <Link to="/register" className="underline font-semibold text-[#0B1340]" data-testid="signup-full-register">Full registration</Link>
          </div>
        </>
      )}
    </AuthShell>
  );
}
