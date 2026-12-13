import React, { useEffect, useMemo, useState } from "react";
import { SheetSelect } from "../../components/me/SheetSelect";
import { LIGHT_TILES } from "../../lib/mapStyle";
import { useNavigate, Link, useSearchParams } from "react-router-dom";
import { api, formatApiError } from "../../lib/api";
import { custApi, CUST_TOKEN_KEY, CUST_USER_KEY } from "../../lib/customerApi";
import { toast } from "sonner";
import { MapContainer, TileLayer, Marker, useMapEvents, useMap } from "react-leaflet";
import L from "leaflet";
import { Leaf, CheckCircle, ArrowRight, Target, ArrowLeft, Phone, EnvelopeSimple, LockKey, Plus, Minus } from "@phosphor-icons/react";
import { AuthShell, AuthCard, AuthField, PrimaryBtn, CodeBoxes, DevCode, Stepper, ChoiceRow, SectionTitle, MASCOT_SIGNUP } from "../me/auth/AuthUI";
import { fetchGps, reverseGeocode } from "../../lib/gps";

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});
function Click({ onPick }) { useMapEvents({ click(e) { onPick(e.latlng.lat, e.latlng.lng); } }); return null; }
function ZoomBtns() {
  const m = useMap();
  const b = "w-10 h-10 bg-white flex items-center justify-center text-[#0B1340]";
  return (
    <div className="absolute z-[500] right-3 top-3 rounded-xl overflow-hidden shadow-md divide-y divide-[#E5E7EB]">
      <button type="button" className={b} onClick={() => m.zoomIn()} data-testid="reg-zoom-in"><Plus size={18} weight="bold"/></button>
      <button type="button" className={b} onClick={() => m.zoomOut()} data-testid="reg-zoom-out"><Minus size={18} weight="bold"/></button>
    </div>
  );
}
const REG_PIN = L.divIcon({
  className: "", iconSize: [36, 46], iconAnchor: [18, 44],
  html: `<div style="width:36px;height:36px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:#E11D2E;box-shadow:0 6px 16px rgba(225,29,46,.45);display:flex;align-items:center;justify-content:center"><div style="transform:rotate(45deg);width:12px;height:12px;border-radius:50%;background:#fff"></div></div>`,
});
function Recenter({ lat, lng }) { const m = useMap(); useEffect(() => { if (lat && lng) m.setView([lat, lng], Math.max(m.getZoom(), 13)); }, [lat, lng, m]); return null; }

const STEPS = ["Verify & Secure", "Location & Address", "About You"];

export default function PublicRegister() {
  const [step, setStep] = useState(0);
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [devOtp, setDevOtp] = useState("");
  const [otpVerified, setOtpVerified] = useState(false);
  const [otpChannels, setOtpChannels] = useState({ mobile_enabled: true, email_enabled: false, dual_enabled: false });
  const [emailForOtp, setEmailForOtp] = useState("");
  // Iter 138 — 6-digit passcode (PIN) captured at registration.
  // Login after registration uses this PIN; OTP is only for account
  // creation + PIN reset.
  const [pin, setPin] = useState("");
  const [pinConfirm, setPinConfirm] = useState("");
  const [pinSaved, setPinSaved] = useState(false);
  useEffect(() => {
    api.get("/public/otp-settings").then(r => setOtpChannels(r.data)).catch(() => {});
  }, []);
  const [loc, setLoc] = useState({ latitude: 10.0, longitude: 76.3 });
  const [details, setDetails] = useState({
    name: "", alternate_phone: "", email: "",
    address: "", landmark: "", house_no: "", house_name: "",
    state_id: "", district_id: "", lsgd_id: "", ward_id: "",
    haritha_mithram_id: "",
    property_ownership: "rented",       // Iter 220g — default RENTED
    registration_cert_required: false,  // Iter 220g — default NO
    vehicle_access: true, vehicle_type: "",
    customer_type: "residential", service_frequency: "weekly",
    primary_waste_types: [],  // Iter 73 — declared primary waste (D-BMW)
  });
  const [primaryWasteOptions, setPrimaryWasteOptions] = useState([]);
  useEffect(() => {
    // Pull D-BMW catalogue (public endpoint, no auth) so the customer
    // can tick their primary waste before filling out the rest of the
    // form. Failure is non-fatal — the section just stays empty.
    api.get("/public/waste-types?category=D-BMW")
      .then(r => setPrimaryWasteOptions(r.data || []))
      .catch(() => {});
  }, []);
  const togglePrimaryWaste = (id) => setDetails(d => ({
    ...d,
    primary_waste_types: d.primary_waste_types.includes(id)
      ? d.primary_waste_types.filter(x => x !== id)
      : [...d.primary_waste_types, id],
  }));
  const [locations, setLocations] = useState([]);
  const [done, setDone] = useState(false);
  const nav = useNavigate();
  const [searchParams] = useSearchParams();
  // Capture referral context once on first render — never change after mount.
  const refContext = useMemo(() => ({
    referred_by_code: searchParams.get("ref") || null,
    partner_id: searchParams.get("partner") || null,
  }), []);  // eslint-disable-line react-hooks/exhaustive-deps
  // Optional: fetch a friendly label for the URL so the user sees who invited them.
  const [refLabel, setRefLabel] = useState(null);
  useEffect(() => {
    if (refContext.referred_by_code) {
      api.get(`/public/customer-name/${refContext.referred_by_code}`)
        .then(r => setRefLabel({ kind: "affiliate", name: r.data.name }))
        .catch(() => setRefLabel({ kind: "affiliate", name: "a Rescigo customer" }));
    } else if (refContext.partner_id) {
      api.get(`/public/partners/${refContext.partner_id}`)
        .then(r => setRefLabel({ kind: "partner", name: r.data.partner.name, type: r.data.partner.type }))
        .catch(() => setRefLabel({ kind: "partner", name: "a Rescigo partner" }));
    }
  }, [refContext]);

  useEffect(() => {
    api.get("/public/locations").then((r) => setLocations(r.data)).catch(() => {});
  }, []);

  // Quick health sign-up customers complete this same form (phone already verified) → office approval.
  const completeMode = searchParams.get("complete") === "1" && !!localStorage.getItem(CUST_TOKEN_KEY);
  useEffect(() => {
    if (!completeMode) return;
    custApi.get("/me").then((r) => {
      const c = r.data || {};
      setPhone(c.phone || "");
      setOtpVerified(true); setPinSaved(true);
      setDetails((d) => ({ ...d, name: c.name || "", email: c.email || "", address: c.address || "" }));
      if (typeof c.latitude === "number" && typeof c.longitude === "number") {
        setLoc({ latitude: c.latitude, longitude: c.longitude });
        setGpsFixed(true); setGpsAutoRan(true);
      }
      setStep(1);
    }).catch(() => toast.error("Please log in again"));
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps

  const states = locations.filter((x) => x.type === "state");
  const districts = locations.filter((x) => x.type === "district" && (!details.state_id || x.parent_id === details.state_id));
  const lsgds = locations.filter((x) => x.type === "lsgd" && (!details.district_id || x.parent_id === details.district_id));
  const wards = locations.filter((x) => x.type === "ward" && (!details.lsgd_id || x.parent_id === details.lsgd_id));

  // Auto-resolve Health Zone from ward → master mapping
  const [zoneInfo, setZoneInfo] = useState({ status: "idle", name: null, error: null });
  useEffect(() => {
    if (!details.ward_id) { setZoneInfo({ status: "idle", name: null, error: null }); return; }
    setZoneInfo({ status: "loading", name: null, error: null });
    api.get(`/public/ward-zone/${details.ward_id}`)
      .then(r => setZoneInfo({ status: "ok", name: r.data.zone_name, error: null, id: r.data.zone_id }))
      .catch(e => setZoneInfo({ status: "missing", name: null, error: e?.response?.data?.detail || "Not mapped" }));
  }, [details.ward_id]);

  const [dupModal, setDupModal] = useState(null);   // { message, login_url }

  const sendOtp = async () => {
    if (!phone) return toast.error("Phone required");
    try {
      const payload = { phone };
      // If email field is shown (because email or dual OTP is enabled), send it
      if (otpChannels?.email_enabled || otpChannels?.dual_enabled) {
        if (!emailForOtp) return toast.error("Email required");
        payload.email = emailForOtp;
      }
      const r = await api.post("/public/otp/request", payload);
      setOtpSent(true);
      setDevOtp(r.data.dev_otp || "");
      const ch = r.data.channels || {};
      const msg = r.data.dev_otp
        ? `OTP sent · DEV: ${r.data.dev_otp}`
        : (ch.email && ch.mobile)
          ? "OTP sent to your phone and email"
          : ch.email ? "OTP sent to your email"
          : "OTP sent";
      toast.success(msg);
    } catch (e) {
      const d = e?.response?.data?.detail;
      // Backend returns structured duplicate-phone payload
      if (d && typeof d === "object" && d.code === "phone_already_registered") {
        setDupModal({ message: d.message, login_url: d.login_url || "/me/login" });
        return;
      }
      toast.error(formatApiError(e));
    }
  };
  const verifyOtp = async () => {
    try {
      await api.post("/public/otp/verify", { phone, otp });
      setOtpVerified(true);
      toast.success("Phone verified — now create your passcode");
      // Stay on step 0; PIN form appears below. Step 1 advance
      // happens only after PIN is saved.
    } catch (e) { toast.error(formatApiError(e)); }
  };

  // Iter 138 — Save (locally hold) the 6-digit PIN before proceeding.
  // The PIN is submitted to the backend along with the rest of the
  // registration on the final Review step.
  const savePin = () => {
    if (!/^\d{6}$/.test(pin)) {
      toast.error("Passcode must be exactly 6 digits"); return;
    }
    if (pin !== pinConfirm) {
      toast.error("Both passcodes must match"); return;
    }
    // Reject trivially weak PINs (all same digit / straight sequences).
    if (/^(\d)\1{5}$/.test(pin) || pin === "123456" || pin === "654321") {
      toast.error("Please pick a less predictable passcode"); return;
    }
    setPinSaved(true);
    toast.success("Passcode saved — remember it, you'll use it to log in");
    setStep(1);
  };
  const [gpsBusy, setGpsBusy] = useState(false);
  // Iter 138 — Track whether we've successfully fetched a real GPS
  // fix. The "Continue" button on Step 1 is gated on this: user
  // MUST allow GPS to proceed. Any failure surfaces an inline
  // error + "Try again" — no manual override.
  const [gpsFixed, setGpsFixed] = useState(false);
  const [gpsError, setGpsError] = useState("");
  const grabGps = async () => {
    setGpsBusy(true);
    setGpsError("");
    try {
      const pos = await fetchGps();
      setLoc({ latitude: pos.latitude, longitude: pos.longitude });
      setGpsFixed(true);
      try {
        const g = await reverseGeocode(pos.latitude, pos.longitude);
        setDetails(d => ({
          ...d,
          address: d.address || [g.road, g.neighbourhood].filter(Boolean).join(", "),
          landmark: d.landmark || g.neighbourhood || "",
          house_no: d.house_no || g.house_number || "",
        }));
        toast.success(`Address auto-filled${g.display_name ? ` · ${g.display_name.slice(0, 40)}…` : ""}`);
      } catch {
        toast.success(`Location set${pos.accuracy ? ` · ±${Math.round(pos.accuracy)} m` : ""}`);
      }
    } catch (e) {
      setGpsError(e.message || "Could not fetch GPS");
      toast.error(e.message || "Could not fetch GPS");
    } finally {
      setGpsBusy(false);
    }
  };

  // Auto-fetch GPS + reverse-geocode the moment the user reaches Step 1 (Location).
  const [gpsAutoRan, setGpsAutoRan] = useState(false);
  useEffect(() => {
    if (step !== 1 || gpsAutoRan) return;
    setGpsAutoRan(true);
    grabGps();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  // Iter 138 — Step 2 (Details) also re-attempts reverse-geocode using
  // the coordinates locked in Step 1, and auto-selects state / district
  // / LSGD in the location dropdowns based on the returned admin
  // names. Fields the user has already typed are NOT overwritten.
  const [detailsAutoRan, setDetailsAutoRan] = useState(false);
  useEffect(() => {
    if (step !== 1 || !gpsFixed || detailsAutoRan) return;
    setDetailsAutoRan(true);
    if (!loc.latitude || !loc.longitude) return;
    (async () => {
      try {
        const g = await reverseGeocode(loc.latitude, loc.longitude);
        // Utility: find a location row (state/district/lsgd) by fuzzy
        // name match within its parent scope.
        const findLoc = (type, needle, parentId = null) => {
          if (!needle) return null;
          const nk = needle.toLowerCase().replace(/[^a-z]/g, "");
          const pool = locations.filter(x =>
            x.type === type && (parentId ? x.parent_id === parentId : true));
          // Exact (case-insensitive) match first, then contains.
          return (
            pool.find(x => x.name.toLowerCase() === needle.toLowerCase()) ||
            pool.find(x => x.name.toLowerCase().replace(/[^a-z]/g, "") === nk) ||
            pool.find(x => x.name.toLowerCase().includes(needle.toLowerCase())) ||
            null
          );
        };
        const stateRow = findLoc("state", g.state);
        const districtRow = stateRow
          ? findLoc("district", g.city || g.state, stateRow.id) ||
            findLoc("district", g.county, stateRow.id)
          : null;
        // LSGD is trickier — try city/town/village first.
        const lsgdCandidate = g.city || g.neighbourhood;
        const hasWards = (row) => row && locations.some(x => x.type === "ward" && x.parent_id === row.id);
        const lsgdMatch = districtRow && lsgdCandidate ? findLoc("lsgd", lsgdCandidate, districtRow.id) : null;
        const lsgdRow = hasWards(lsgdMatch) ? lsgdMatch : null;
        setDetails(d => ({
          ...d,
          address: d.address || [g.road, g.neighbourhood].filter(Boolean).join(", "),
          landmark: d.landmark || g.neighbourhood || "",
          house_no: d.house_no || g.house_number || "",
          state_id: d.state_id || stateRow?.id || "",
          district_id: d.district_id || districtRow?.id || "",
          lsgd_id: d.lsgd_id || lsgdRow?.id || "",
        }));
        const hit = [
          stateRow ? "state" : null,
          districtRow ? "district" : null,
          lsgdRow ? "LSGD" : null,
        ].filter(Boolean);
        if (hit.length) {
          toast.success(`Auto-selected ${hit.join(", ")} from your location`);
        }
      } catch {
        // Silent — user can still fill manually.
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, locations, gpsFixed]);
  const submit = async () => {
    if (!details.lsgd_id) return toast.error("LSGD is required");
    if (!details.ward_id) return toast.error("Ward is required");
    // Iter 220 — Haritha Mithram ID + Health Zone mapping are no longer
    // hard blockers. Admin fills / maps them during verification. The
    // Hygiene module stays locked until the account is verified.
    if (details.registration_cert_required === null) {
      return toast.error("Please indicate whether you need a registration certificate for licence");
    }
    try {
      if (completeMode) {
        const r = await custApi.post("/me/complete-profile", {
          phone, name: details.name, alternate_phone: details.alternate_phone || null, email: details.email || null,
          latitude: Number(loc.latitude), longitude: Number(loc.longitude),
          address: details.address, landmark: details.landmark, house_no: details.house_no, house_name: details.house_name,
          state_id: details.state_id || null, district_id: details.district_id || null,
          lsgd_id: details.lsgd_id || null, ward_id: details.ward_id || null,
          haritha_mithram_id: (details.haritha_mithram_id || "").trim() || null,
          property_ownership: details.property_ownership || "owner",
          registration_cert_required: details.registration_cert_required,
          vehicle_access: !!details.vehicle_access, vehicle_type: details.vehicle_type || null,
          waste_types: [], primary_waste_types: details.primary_waste_types,
          customer_type: details.customer_type, service_frequency: details.service_frequency,
        });
        const prev = JSON.parse(localStorage.getItem(CUST_USER_KEY) || "{}");
        localStorage.setItem(CUST_USER_KEY, JSON.stringify({ ...prev, ...r.data.customer }));
        setDone(true);
        return;
      }
      await api.post("/public/register", {
        phone, otp,
        pin: pin || null,  // Iter 138 — customer passcode for later logins
        name: details.name,
        alternate_phone: details.alternate_phone || null,
        email: details.email || null,
        latitude: Number(loc.latitude), longitude: Number(loc.longitude),
        address: details.address, landmark: details.landmark,
        house_no: details.house_no, house_name: details.house_name,
        state_id: details.state_id || null,
        district_id: details.district_id || null,
        lsgd_id: details.lsgd_id || null,
        ward_id: details.ward_id || null,
        haritha_mithram_id: (details.haritha_mithram_id || "").trim() || null,
        property_ownership: details.property_ownership || "owner",
        registration_cert_required: details.registration_cert_required,
        vehicle_access: !!details.vehicle_access,
        vehicle_type: details.vehicle_type || null,
        waste_types: [],
        primary_waste_types: details.primary_waste_types,
        customer_type: details.customer_type,
        service_frequency: details.service_frequency,
        // Referral / Partner attribution from URL query
        referred_by_code: refContext.referred_by_code,
        partner_id: refContext.partner_id,
      });
      setDone(true);
    } catch (e) { toast.error(formatApiError(e)); }
  };

  if (done) {
    return (
      <AuthShell testid="reg-done" mascot={MASCOT_SIGNUP} title1={completeMode ? "Profile" : "Registration"} title2="Received!"
                 subtitle="Our office will verify your details, usually within a day.">
        <Stepper steps={STEPS} step={STEPS.length}/>
        <AuthCard className="text-center">
          <div className="w-16 h-16 rounded-full bg-[#ECFDF5] mx-auto flex items-center justify-center">
            <CheckCircle size={34} color="#16A34A" weight="fill"/>
          </div>
          <div className="font-display font-black text-[22px] text-[#0B1340] mt-4">Pending approval</div>
          <p className="text-[14px] text-[#4B5563] mt-2">
            We&apos;ll notify you on <b className="font-mono text-[#0B1340]">+91 {phone}</b> once your account is verified.
            {completeMode ? " Health services stay open meanwhile." : ""}
          </p>
          <Link to={completeMode ? "/me/health" : "/me/login"} onClick={completeMode ? (e) => { e.preventDefault(); window.location.assign("/me/health"); } : undefined}
                data-testid="reg-done-link"
                className="mt-6 w-full h-[54px] rounded-full bg-[#E11D2E] text-white font-bold text-[17px] inline-flex items-center justify-center gap-2 shadow-[0_10px_24px_rgba(225,29,46,0.28)]">
            {completeMode ? "Back to the app" : "Go to login"} <ArrowRight size={20} weight="bold"/>
          </Link>
        </AuthCard>
      </AuthShell>
    );
  }

  const goLocation = () => {
    if (!details.lsgd_id) return toast.error("Select your LSGD");
    if (!details.ward_id) return toast.error("Select your ward");
    setStep(2);
  };

  return (
    <AuthShell testid="public-register" mascot={MASCOT_SIGNUP} backTo={step === 0 ? "/me/signup" : undefined}
               title1={completeMode ? "Complete" : "Register for"} title2={completeMode ? "Your Profile" : "Pickups"}
               subtitle={completeMode ? "Unlock waste-management services in two quick steps." : "Biomedical waste & hygiene services at your doorstep."}>
      <Stepper steps={STEPS} step={step}/>
      {refLabel && (
        <div className="mb-3 p-3 rounded-2xl bg-[#FFF1F2] border border-[#FECDD3] flex items-start gap-2" data-testid="ref-banner">
          <Leaf size={14} weight="fill" className="text-[#E11D2E] shrink-0 mt-0.5"/>
          <div className="text-[12px] flex-1">
            <div className="font-semibold text-[#0B1340]">
              {refLabel.kind === "partner"
                ? <>Via <span className="text-[#E11D2E]">{refLabel.name}</span>{refLabel.type ? ` (${refLabel.type})` : ""}</>
                : <>Invited by <span className="text-[#E11D2E]">{refLabel.name}</span></>}
            </div>
            <div className="text-[11px] text-[#6B7280] mt-0.5">Referral will be tagged automatically.</div>
          </div>
        </div>
      )}
      <AuthCard>
        {step === 0 && (
          <div className="space-y-4" data-testid="reg-step-otp">
            <SectionTitle title="Verify & Secure" sub="Verify your mobile, then create your login passcode."/>
            <AuthField icon={Phone} prefix="+91" testid="reg-phone" placeholder="Mobile Number" inputMode="numeric"
                       value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))} disabled={otpVerified || otpSent}/>
            {(otpChannels.email_enabled || otpChannels.dual_enabled) && (
              <AuthField icon={EnvelopeSimple} testid="reg-email" type="email" disabled={otpVerified}
                         placeholder={`Email${otpChannels.dual_enabled ? " (code also sent here)" : ""}`}
                         value={emailForOtp} onChange={(e) => setEmailForOtp(e.target.value)}/>
            )}
            {!otpSent ? (
              <PrimaryBtn type="button" onClick={sendOtp} data-testid="reg-send-otp">Send OTP <ArrowRight size={20} weight="bold"/></PrimaryBtn>
            ) : !otpVerified ? (
              <>
                <div className="text-[13px] text-[#4B5563]">Enter the 6-digit code we sent.
                  <button type="button" onClick={() => { setOtpSent(false); setOtp(""); }} className="ml-1 text-[#E11D2E] font-semibold" data-testid="reg-change-phone">Change number</button></div>
                {devOtp && <div data-testid="reg-dev-otp-wrap"><DevCode code={devOtp} label="your OTP"/><span className="hidden" data-testid="reg-dev-otp">{devOtp}</span></div>}
                <CodeBoxes value={otp} onChange={setOtp} testid="reg-otp"/>
                <PrimaryBtn type="button" onClick={verifyOtp} disabled={otp.length !== 6} data-testid="reg-verify-otp">Verify OTP</PrimaryBtn>
              </>
            ) : (
              <div className="space-y-3" data-testid="reg-pin-block">
                <div className="flex items-start gap-2 rounded-2xl bg-[#ECFDF5] p-3 text-[13px] text-[#065F46]">
                  <CheckCircle size={18} weight="fill" className="shrink-0"/> Phone verified. Create a 6-digit passcode for future logins.
                </div>
                <AuthField icon={LockKey} secret testid="reg-pin" placeholder="Create Passcode (6 digits)" inputMode="numeric"
                           value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}/>
                <AuthField icon={LockKey} secret testid="reg-pin-confirm" placeholder="Confirm Passcode (6 digits)" inputMode="numeric"
                           value={pinConfirm} onChange={(e) => setPinConfirm(e.target.value.replace(/\D/g, "").slice(0, 6))}/>
                {pin && pinConfirm && pin !== pinConfirm && <div className="text-[12px] text-[#E11D2E]">Passcodes don&apos;t match yet</div>}
                <PrimaryBtn type="button" onClick={savePin} disabled={pin.length !== 6 || pin !== pinConfirm} data-testid="reg-save-pin">
                  Save & Continue <ArrowRight size={20} weight="bold"/></PrimaryBtn>
              </div>
            )}
          </div>
        )}

        {step === 1 && (
          <div className="space-y-4" data-testid="reg-step-loc">
            <SectionTitle title="Location & Address" sub="Where should we collect from?"/>
            {!gpsFixed && !gpsBusy && (
              <div className="rounded-2xl border border-[#FCD34D] bg-[#FFFBEB] p-4 space-y-3" data-testid="reg-gps-required">
                <div className="flex items-start gap-2 text-[13px] text-[#92400E]">
                  <Target size={18} weight="fill" className="shrink-0 mt-0.5"/>
                  <div><b>Turn on location.</b> {gpsError ? <>Couldn&apos;t get it: {gpsError}</> : "We use it to fill your address and plan the pickup route."}</div>
                </div>
                <PrimaryBtn type="button" onClick={grabGps} data-testid="reg-gps-retry"><Target size={18}/>{gpsError ? "Try again" : "Allow & fetch my location"}</PrimaryBtn>
              </div>
            )}
            {gpsBusy && (
              <div className="rounded-2xl bg-[#F9FAFB] p-6 text-center text-[13px] text-[#6B7280]" data-testid="reg-gps-busy">
                <Target size={22} className="animate-spin text-[#E11D2E] mx-auto mb-2"/>Locating you…
              </div>
            )}
            {gpsFixed && (
              <>
                <div className="relative h-72 rounded-2xl overflow-hidden border border-[#E5E7EB]" data-testid="reg-gps-ok">
                  <MapContainer center={[loc.latitude, loc.longitude]} zoom={17} style={{ height: "100%", width: "100%" }} zoomControl={false} attributionControl={false}>
                    <TileLayer url={LIGHT_TILES} maxZoom={19}/>
                    <Click onPick={(lat, lng) => setLoc({ latitude: lat, longitude: lng })}/>
                    <Recenter lat={loc.latitude} lng={loc.longitude}/>
                    <ZoomBtns/>
                    <Marker position={[loc.latitude, loc.longitude]} icon={REG_PIN} draggable
                            eventHandlers={{ dragend: (e) => { const l = e.target.getLatLng(); setLoc({ latitude: l.lat, longitude: l.lng }); } }}/>
                  </MapContainer>
                  <button type="button" onClick={grabGps} disabled={gpsBusy} data-testid="pr-gps-btn"
                          className="absolute z-[500] right-3 bottom-3 h-10 px-3 rounded-full bg-white shadow-md text-[12px] font-semibold text-[#E11D2E] inline-flex items-center gap-1.5">
                    <Target size={14} weight="bold"/> My location</button>
                  <div className="absolute z-[500] left-3 top-3 bg-white/95 rounded-full px-3 py-1.5 text-[11px] font-semibold shadow">Drag the pin or tap to adjust</div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <TxtField label="House no" value={details.house_no} onChange={(v) => setDetails(d => ({ ...d, house_no: v }))}/>
                  <TxtField label="House name" value={details.house_name} onChange={(v) => setDetails(d => ({ ...d, house_name: v }))}/>
                  <div className="col-span-2"><TxtField label="Address" value={details.address} onChange={(v) => setDetails(d => ({ ...d, address: v }))}/></div>
                  <div className="col-span-2"><TxtField label="Landmark" value={details.landmark} onChange={(v) => setDetails(d => ({ ...d, landmark: v }))}/></div>
                  <SelField label="State" testid="reg-state" value={details.state_id}
                            onChange={(v) => setDetails(d => ({ ...d, state_id: v, district_id: "", lsgd_id: "", ward_id: "" }))}
                            options={[{ value: "", label: "— select —" }, ...states.map(s => ({ value: s.id, label: s.name }))]}/>
                  <SelField label="District" testid="reg-district" value={details.district_id} disabled={!details.state_id}
                            onChange={(v) => setDetails(d => ({ ...d, district_id: v, lsgd_id: "", ward_id: "" }))}
                            options={[{ value: "", label: details.state_id ? "— select —" : "Select state first" }, ...districts.map(s => ({ value: s.id, label: s.name }))]}/>
                  <SelField label="LSGD *" testid="reg-lsgd" value={details.lsgd_id} disabled={!details.district_id}
                            onChange={(v) => setDetails(d => ({ ...d, lsgd_id: v, ward_id: "" }))}
                            options={[{ value: "", label: details.district_id ? "— select —" : "Select district first" }, ...lsgds.map(s => ({ value: s.id, label: `${s.name}${s.lsgd_type ? ` (${s.lsgd_type.replace("_", " ")})` : ""}` }))]}/>
                  <SelField label="Ward *" testid="reg-ward" value={details.ward_id} disabled={!details.lsgd_id}
                            onChange={(v) => setDetails(d => ({ ...d, ward_id: v }))}
                            options={[{ value: "", label: details.lsgd_id ? "— select —" : "Select LSGD first" }, ...wards.map(w => ({ value: w.id, label: `${w.ward_no ? `#${w.ward_no} · ` : ""}${w.name}` }))]}/>
                  <div className="col-span-2" data-testid="reg-zone-block">
                    <div className={`min-h-[40px] px-3 py-2 rounded-xl border text-[12px] ${
                      zoneInfo.status === "ok" ? "bg-[#ECFDF5] border-[#A7F3D0] text-[#065F46]" :
                      zoneInfo.status === "missing" ? "bg-[#FFFBEB] border-[#FCD34D] text-[#92400E]" : "bg-[#F9FAFB] border-[#E5E7EB] text-[#6B7280]"}`}
                         data-testid="reg-zone-display">
                      Health Zone: {!details.ward_id ? "select a ward first" : zoneInfo.status === "loading" ? "resolving…"
                        : zoneInfo.status === "ok" ? <b>{zoneInfo.name} (auto)</b> : "not mapped yet — the office will assign it"}
                    </div>
                  </div>
                </div>
              </>
            )}
            <div className="flex gap-2">
              <button type="button" onClick={() => (completeMode ? nav("/me/health") : setStep(0))} data-testid="reg-back-btn-1"
                      className="h-[54px] px-5 rounded-full border border-[#E5E7EB] text-[14px] font-bold text-[#4B5563] inline-flex items-center gap-1.5">
                <ArrowLeft size={16} weight="bold"/>Back</button>
              <PrimaryBtn type="button" onClick={goLocation} disabled={!gpsFixed} data-testid="reg-loc-continue" className="flex-1">
                Continue <ArrowRight size={20} weight="bold"/></PrimaryBtn>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5" data-testid="reg-step-details">
            <SectionTitle title="About you" sub="A few details so we send the right bags and team."/>
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2"><TxtField label="Full name *" value={details.name} onChange={(v) => setDetails(d => ({ ...d, name: v }))} testid="reg-name"/></div>
              <TxtField label="Alt phone" value={details.alternate_phone} onChange={(v) => setDetails(d => ({ ...d, alternate_phone: v }))}/>
              <TxtField label="Email" type="email" value={details.email} onChange={(v) => setDetails(d => ({ ...d, email: v }))}/>
              <div className="col-span-2"><TxtField label="Haritha Mithram ID (optional)" testid="reg-haritha" value={details.haritha_mithram_id}
                        onChange={(v) => setDetails(d => ({ ...d, haritha_mithram_id: v }))}/></div>
            </div>
            <div className="rounded-2xl bg-[#FFF7F7] border border-[#FDE2E2] p-4" data-testid="reg-primary-waste-section">
              <div className="text-[14px] font-bold text-[#0B1340]">Your primary waste</div>
              <div className="text-[12px] text-[#6B7280] mt-0.5">Pick all that apply — helps us bring the right bags.</div>
              <div className="mt-3 flex flex-wrap gap-2">
                {primaryWasteOptions.length === 0 && <div className="text-[11px] text-[#9CA3AF] italic">Loading options…</div>}
                {primaryWasteOptions.map(o => {
                  const on = details.primary_waste_types.includes(o.id);
                  return (
                    <button key={o.id} type="button" onClick={() => togglePrimaryWaste(o.id)} data-testid={`reg-primary-waste-${o.id}`} aria-pressed={on}
                            className={`h-9 px-3 rounded-full border text-xs font-semibold transition-colors ${on ? "bg-[#E11D2E] text-white border-[#E11D2E]" : "bg-white text-[#374151] border-[#E5E7EB]"}`}>
                      {on && <CheckCircle size={12} weight="fill" className="inline mr-1 -mt-0.5"/>}{o.name}
                    </button>
                  );
                })}
              </div>
              {details.primary_waste_types.length > 0 && <div className="mt-2 text-[11px] font-semibold text-[#E11D2E]" data-testid="reg-primary-waste-count">{details.primary_waste_types.length} selected</div>}
            </div>
            <Q label="Property ownership *"><ChoiceRow testidPrefix="reg-prop" value={details.property_ownership}
              onChange={(v) => setDetails(d => ({ ...d, property_ownership: v }))} options={[{ v: "owner", l: "Owner" }, { v: "rented", l: "Rented" }]}/></Q>
            <Q label="Need a Rescigo registration certificate for your licence? *"><ChoiceRow testidPrefix="reg-regcert" value={details.registration_cert_required}
              onChange={(v) => setDetails(d => ({ ...d, registration_cert_required: v }))} options={[{ v: true, l: "Yes", id: "yes" }, { v: false, l: "No", id: "no" }]}/></Q>
            <div className="grid grid-cols-2 gap-3">
              <SelField label="Customer type" testid="reg-ctype" value={details.customer_type} onChange={(v) => setDetails(d => ({ ...d, customer_type: v }))}
                        options={[{ value: "residential", label: "Residential" }, { value: "commercial", label: "Commercial" }]}/>
              <SelField label="Pickup frequency" value={details.service_frequency} onChange={(v) => setDetails(d => ({ ...d, service_frequency: v }))}
                        options={[{ value: "weekly", label: "Weekly" }, { value: "bi-weekly", label: "Bi-weekly" }, { value: "monthly", label: "Monthly" }]}/>
            </div>
            <Q label="Can a vehicle reach your premises?"><ChoiceRow testidPrefix="reg-vacc" value={details.vehicle_access}
              onChange={(v) => setDetails(d => ({ ...d, vehicle_access: v, vehicle_type: v ? d.vehicle_type : "" }))}
              options={[{ v: true, l: "Yes, vehicle can reach", id: "yes" }, { v: false, l: "No vehicle access", id: "no" }]}/></Q>
            {details.vehicle_access && (
              <SelField label="Vehicle type that can reach" testid="reg-vtype" value={details.vehicle_type} onChange={(v) => setDetails(d => ({ ...d, vehicle_type: v }))}
                        options={[{ value: "", label: "— select —" }, { value: "2_wheeler", label: "2 Wheeler" }, { value: "3_wheeler", label: "3 Wheeler" },
                          { value: "4_wheeler", label: "4 Wheeler" }, { value: "6_wheeler_truck", label: "6 Wheeler Truck" }]}/>
            )}
            <div className="rounded-2xl border border-[#E5E7EB] p-3 grid grid-cols-2 gap-2 text-[12px]" data-testid="reg-step-review">
              <Row k="Phone" v={phone}/><Row k="Ward" v={wards.find(w => w.id === details.ward_id)?.name}/>
              <div className="col-span-2"><Row k="Address" v={[details.house_no, details.house_name, details.address].filter(Boolean).join(", ")}/></div>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={() => setStep(1)} data-testid="reg-back-btn-2"
                      className="h-[54px] px-5 rounded-full border border-[#E5E7EB] text-[14px] font-bold text-[#4B5563] inline-flex items-center gap-1.5">
                <ArrowLeft size={16} weight="bold"/>Back</button>
              <PrimaryBtn type="button" onClick={() => { if (!details.name.trim()) return toast.error("Enter your full name"); submit(); }}
                          data-testid="reg-submit" className="flex-1">{completeMode ? "Submit profile" : "Submit"} <ArrowRight size={20} weight="bold"/></PrimaryBtn>
            </div>
          </div>
        )}
      </AuthCard>

      {!completeMode && (
        <div className="mt-6 text-center text-[15px] text-[#0B1340]">
          Already have an account?{" "}
          <Link to="/me/login" data-testid="reg-goto-login" className="text-[#E11D2E] font-bold">Login Now</Link>
        </div>
      )}

      {dupModal && (
        <div className="fixed inset-0 bg-black/50 z-[2000] flex items-end sm:items-center justify-center" data-testid="dup-phone-modal">
          <div className="bg-white rounded-t-3xl sm:rounded-3xl max-w-[460px] w-full p-6 shadow-2xl">
            <div className="font-display font-black text-[22px] text-[#0B1340]">Account already exists</div>
            <p className="text-[14px] text-[#4B5563] mt-2 leading-relaxed">{dupModal.message}</p>
            <div className="mt-5 space-y-2">
              <Link to={dupModal.login_url || "/me/login"} data-testid="dup-go-login"
                    className="w-full h-12 rounded-full bg-[#E11D2E] text-white font-bold inline-flex items-center justify-center">Go to login</Link>
              <button data-testid="dup-different-number" onClick={() => { setPhone(""); setOtp(""); setOtpSent(false); setDupModal(null); }}
                      className="w-full h-12 rounded-full border border-[#F4A9AE] text-[#E11D2E] font-bold">Use a different number</button>
            </div>
          </div>
        </div>
      )}
    </AuthShell>
  );
}

const TxtField = ({ label, value, onChange, type = "text", required, testid }) => (
  <label className="block">
    <span className="text-[12px] font-bold text-[#0B1340] block mb-1">{label}</span>
    <input type={type} required={required} value={value || ""} onChange={(e) => onChange(e.target.value)} data-testid={testid}
           className="w-full h-11 px-3 rounded-xl border border-[#E5E7EB] outline-none focus:border-[#E11D2E] focus:ring-4 focus:ring-[#E11D2E]/10 text-[14px]"/>
  </label>
);
const SelField = ({ label, value, onChange, options, disabled, testid }) => (
  <label className="block">
    <span className="text-[12px] font-bold text-[#0B1340] block mb-1">{label}</span>
    <SheetSelect value={value || ""} onChange={(e) => onChange(e.target.value)} disabled={disabled} data-testid={testid}
            className="w-full h-11 px-3 rounded-xl border border-[#E5E7EB] bg-white outline-none focus:border-[#E11D2E] text-[14px] disabled:bg-[#F9FAFB] disabled:opacity-60">
      {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
    </SheetSelect>
  </label>
);
const Q = ({ label, children }) => (
  <div><div className="text-[13px] font-bold text-[#0B1340] mb-2">{label}</div>{children}</div>
);
const Row = ({ k, v }) => (
  <div className="bg-[#F9FAFB] rounded-xl p-2.5">
    <div className="text-[10px] uppercase tracking-[0.15em] text-[#9CA3AF] font-bold">{k}</div>
    <div className="mt-0.5 text-[#0B1340] truncate">{v || "—"}</div>
  </div>
);
