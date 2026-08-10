import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { toast } from "sonner";
import { MePageTitle, MeSection, MeStagger } from "./MeUI";
import {
  BellRinging, ShieldCheck, DeviceMobile, EnvelopeSimple,
  Palette, Globe, CaretRight, SignOut, MapPin,
} from "@phosphor-icons/react";
import { useCustAuth } from "../../lib/customerAuth";

/**
 * /me/settings — Customer app settings
 * Best-effort — some toggles just persist to /me/preferences if the endpoint
 * exists; otherwise they're kept in local storage.
 */
export default function MeSettings() {
  const { logout } = useCustAuth();
  const [prefs, setPrefs] = useState(() => {
    try { return JSON.parse(localStorage.getItem("me:prefs") || "{}"); }
    catch { return {}; }
  });

  useEffect(() => {
    custApi.get("/me/preferences").then(r => {
      if (r.data) setPrefs(p => ({ ...p, ...r.data }));
    }).catch(() => {});
  }, []);

  const patch = async (k, v) => {
    const next = { ...prefs, [k]: v };
    setPrefs(next);
    try { localStorage.setItem("me:prefs", JSON.stringify(next)); } catch {}
    try { await custApi.patch("/me/preferences", { [k]: v }); } catch {}
  };

  const doLogout = () => {
    if (!window.confirm("Sign out of Rescigo Health?")) return;
    logout?.();
    toast.success("Signed out");
    window.location.href = "/me/login";
  };

  return (
    <div className="font-body pb-6" data-testid="me-settings">
      <MePageTitle
        eyebrow="Settings"
        title={<>Your app,<br/><span className="text-[#DC2626]">your way</span></>}
        subtitle="Control notifications, privacy and appearance."
      />

      <MeStagger stagger={40}>
        <MeSection className="mt-2">
          <Group title="Notifications">
            <Toggle label="Push notifications" desc="Reminders, orders and health alerts"
                    checked={prefs.push !== false}
                    onChange={(v) => patch("push", v)}
                    icon={BellRinging} testid="pref-push"/>
            <Toggle label="Email digests" desc="Weekly summary in your inbox"
                    checked={prefs.email_digest === true}
                    onChange={(v) => patch("email_digest", v)}
                    icon={EnvelopeSimple} testid="pref-email"/>
            <Toggle label="SMS reminders" desc="Only for critical health/pickup alerts"
                    checked={prefs.sms !== false}
                    onChange={(v) => patch("sms", v)}
                    icon={DeviceMobile} testid="pref-sms"/>
          </Group>

          <Group title="Privacy" className="mt-4">
            <Toggle label="Share location for services" desc="Speeds up pickup & ambulance"
                    checked={prefs.geo !== false}
                    onChange={(v) => patch("geo", v)}
                    icon={MapPin} testid="pref-geo"/>
            <Toggle label="Two-step passcode" desc="Ask a 6-digit code on every login"
                    checked={prefs.two_step === true}
                    onChange={(v) => patch("two_step", v)}
                    icon={ShieldCheck} testid="pref-2fa"/>
          </Group>

          <Group title="Appearance" className="mt-4">
            <Toggle label="Reduced motion" desc="Turn off subtle animations"
                    checked={prefs.reduced_motion === true}
                    onChange={(v) => patch("reduced_motion", v)}
                    icon={Palette} testid="pref-motion"/>
            <NavRow icon={Globe} label="Language" desc="English (India)" to="#" testid="pref-lang"/>
          </Group>

          <div className="mt-6">
            <button
              onClick={doLogout}
              data-testid="me-settings-signout"
              className="w-full inline-flex items-center justify-center gap-2 h-12 rounded-2xl bg-white border border-[#F4C7B9] text-[#DC2626] font-bold text-sm active:scale-[0.99] transition"
            >
              <SignOut size={16} weight="fill"/> Sign out
            </button>
          </div>

          <div className="mt-6 text-center text-[10px] uppercase tracking-[0.2em] text-gray-400">
            Rescigo Health · v2026.02
          </div>
        </MeSection>
      </MeStagger>
    </div>
  );
}

const Group = ({ title, children, className = "" }) => (
  <div className={className}>
    <div className="text-[10px] uppercase tracking-[0.2em] text-gray-500 font-bold px-1 mb-2">{title}</div>
    <div className="rounded-2xl bg-white border border-gray-100 shadow-[0_4px_14px_rgba(0,0,0,0.03)] divide-y divide-gray-50 overflow-hidden">
      {children}
    </div>
  </div>
);

const Toggle = ({ label, desc, checked, onChange, icon: Icon, testid }) => (
  <label className="flex items-center gap-3 px-3 py-3 cursor-pointer" data-testid={testid}>
    <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
      <Icon size={18} weight="fill"/>
    </div>
    <div className="min-w-0 flex-1">
      <div className="text-[13px] font-bold text-[#111827] leading-tight">{label}</div>
      <div className="text-[11px] text-gray-500 mt-0.5 truncate">{desc}</div>
    </div>
    <div className={`relative w-10 h-6 rounded-full transition-colors ${checked ? "bg-[#DC2626]" : "bg-gray-200"}`}>
      <input type="checkbox" className="sr-only" checked={checked}
             onChange={(e) => onChange(e.target.checked)} />
      <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-4" : ""}`}/>
    </div>
  </label>
);

const NavRow = ({ icon: Icon, label, desc, to, testid }) => (
  <Link to={to} data-testid={testid}
        className="flex items-center gap-3 px-3 py-3 hover:bg-[#FEF2F2] transition">
    <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
      <Icon size={18} weight="fill"/>
    </div>
    <div className="min-w-0 flex-1">
      <div className="text-[13px] font-bold text-[#111827] leading-tight">{label}</div>
      <div className="text-[11px] text-gray-500 mt-0.5">{desc}</div>
    </div>
    <CaretRight size={12} className="text-gray-400"/>
  </Link>
);
