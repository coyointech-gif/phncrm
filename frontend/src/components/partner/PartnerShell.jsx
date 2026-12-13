import React, { useEffect, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { Bell, List, X, Headset, SignOut } from "@phosphor-icons/react";
import { clearPartnerToken, partnerApi } from "../../lib/partnerApi";
import { navFor, subFor } from "./partnerNavs";

let _who = null;
export const Logo = ({ sub }) => (
  <div className="flex items-center gap-2.5">
    <div className="w-9 h-9 rounded-xl bg-[#E11D2A] text-white font-black text-xl flex items-center justify-center -skew-x-6">R</div>
    <div className="leading-tight">
      <div className="text-[19px] font-extrabold tracking-tight text-[#111827]">rescigo<span className="text-[#E11D2A]">health</span></div>
      <div className="text-[12px] text-[#374151]">{sub}</div>
    </div>
  </div>
);

/** Navy sidebar shell for service-provider portals (doctor, OP desk, pharmacy, lab). nav: [{to, label, icon, badge, end}] */
export function PartnerShell({ sub, nav, title, subtitle, right, children, testid }) {
  const [open, setOpen] = useState(false);
  const navi = useNavigate();
  const side = (
    <aside className="flex flex-col h-full bg-[#14213D] text-white/85">
      <div className="bg-white px-5 h-[84px] flex items-center"><Logo sub={sub} /></div>
      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
        {nav.map((n) => (
          <NavLink key={n.to + n.label} to={n.to} end={n.end} onClick={() => setOpen(false)} data-testid={`pnav-${n.label.toLowerCase().replace(/\W+/g, "-")}`}
                   className={({ isActive }) => `flex items-center gap-3 px-4 py-2.5 rounded-xl text-[14.5px] transition-colors ${isActive && !n.noActive ? "bg-[#E11D2A] text-white font-semibold shadow-lg shadow-red-900/30" : "hover:bg-white/10"}`}>
            <n.icon size={20} />
            <span className="flex-1">{n.label}</span>
            {n.badge ? <span className="min-w-5 h-5 px-1.5 rounded-full bg-[#E11D2A] text-white text-[11px] font-bold flex items-center justify-center">{n.badge}</span> : null}
          </NavLink>
        ))}
      </nav>
      <div className="p-3 space-y-2">
        <a href="mailto:support@rescigo.in" className="flex items-center gap-3 px-4 py-3 rounded-xl bg-white/10 hover:bg-white/15 text-sm" data-testid="pnav-help"><Headset size={20} /> Help & Support</a>
        <button onClick={() => { clearPartnerToken(); _who = null; navi("/service-partner/login"); }} className="w-full flex items-center gap-3 px-4 py-2 rounded-xl text-sm text-white/60 hover:text-white" data-testid="pnav-logout"><SignOut size={18} /> Log out</button>
      </div>
    </aside>
  );
  return (
    <div className="min-h-screen bg-[#F7F7F9] font-body" data-testid={testid}>
      <div className="hidden lg:block fixed inset-y-0 left-0 w-[270px] z-30">{side}</div>
      {open && <div className="lg:hidden fixed inset-0 z-50 flex"><div className="w-[270px] relative">{side}<button onClick={() => setOpen(false)} className="absolute top-3 right-3 p-2 rounded-full bg-[#F3F4F6]" aria-label="Close menu" data-testid="pnav-close"><X size={16} /></button></div><button className="flex-1 bg-black/40" onClick={() => setOpen(false)} aria-label="Close menu" /></div>}
      <div className="lg:pl-[270px]">
        <header className="sticky top-0 z-20 bg-white/90 backdrop-blur border-b border-[#EEE] px-4 lg:px-8 min-h-[84px] flex items-center gap-4">
          <button className="lg:hidden p-2 -ml-2" onClick={() => setOpen(true)} data-testid="pnav-open"><List size={24} /></button>
          <div className="flex-1 min-w-0">
            <h1 className="text-xl lg:text-[26px] font-bold text-[#111827] truncate" data-testid="pshell-title">{title}</h1>
            {subtitle && <div className="text-sm text-[#4B5563] truncate">{subtitle}</div>}
          </div>
          {right}
          <Link to="/service-partner/orders" className="relative p-2 hidden sm:block" data-testid="pshell-bell"><Bell size={24} /><span className="absolute top-1.5 right-1.5 w-2.5 h-2.5 rounded-full bg-[#E11D2A]" /></Link>
        </header>
        <main className="p-4 lg:p-8">{children}</main>
      </div>
    </div>
  );
}

const TONES = { red: ["#FFF1F2", "#E11D2A"], blue: ["#EFF6FF", "#2563EB"], amber: ["#FFFBEB", "#F59E0B"], green: ["#F0FDF4", "#16A34A"], violet: ["#F5F3FF", "#6D28D9"], pink: ["#FDF2F8", "#DB2777"] };
export const Stat = ({ icon: I, label, value, tone = "red", testid, onClick }) => {
  const [bg, fg] = TONES[tone];
  return (
    <button type="button" onClick={onClick} className="rounded-2xl p-4 flex items-center gap-4 text-left border border-black/[0.03] shadow-sm transition-transform hover:-translate-y-0.5" style={{ background: bg }} data-testid={testid}>
      <I size={36} weight="duotone" style={{ color: fg }} />
      <div><div className="text-[13.5px] font-semibold text-[#1F2937] leading-tight">{label}</div><div className="text-3xl font-extrabold text-[#111827] mt-0.5">{value ?? "—"}</div></div>
    </button>
  );
};

export const Panel = ({ title, icon: I, extra, children, className = "", testid }) => (
  <section className={`bg-white rounded-2xl border border-[#EEE] shadow-sm ${className}`} data-testid={testid}>
    {title && <div className="flex items-center gap-2 px-5 pt-4 pb-3"><I size={22} className="text-[#111827]" /><h2 className="text-[17px] font-bold text-[#111827] flex-1">{title}</h2>{extra}</div>}
    <div className="px-5 pb-5">{children}</div>
  </section>
);

export const QuickAction = ({ icon: I, label, onClick, to, testid }) => {
  const cls = "rounded-xl border border-[#EEE] bg-white p-3 flex flex-col items-center gap-1.5 text-center text-[13px] font-medium text-[#111827] hover:border-[#E11D2A] hover:shadow transition-all";
  const inner = <><I size={28} className="text-[#E11D2A]" />{label}</>;
  return to ? <Link to={to} className={cls} data-testid={testid}>{inner}</Link> : <button type="button" onClick={onClick} className={cls} data-testid={testid}>{inner}</button>;
};

export const Money = ({ e, testid }) => (
  <div className="text-sm" data-testid={testid}>
    {[["Gross", e?.gross], [`Rescigo Commission (${e?.commission_pct ?? 0}%)`, -(e?.commission || 0)], ["GST on Commission (18%)", -(e?.gst || 0)]].map(([l, v]) => (
      <div key={l} className="flex justify-between py-2 border-b border-[#F3F4F6]"><span>{l}</span><span className={v < 0 ? "text-[#E11D2A] font-semibold" : "font-semibold"}>{v < 0 ? "- " : ""}₹{Math.abs(v || 0).toLocaleString("en-IN")}</span></div>
    ))}
    <div className="flex justify-between mt-2 px-3 py-2.5 rounded-xl bg-[#F0FDF4] font-bold text-[15px]"><span>Net Payable</span><span className="text-[#15803D]">₹{(e?.net || 0).toLocaleString("en-IN")}</span></div>
  </div>
);

export const Close = X;

/** Shell that resolves the partner's own sidebar (used by shared pages: orders, listings, deliveries, health). */
export function AutoShell({ title, subtitle, children, testid, right }) {
  const [who, setWho] = useState(_who);
  useEffect(() => {
    const tok = localStorage.getItem("rescigo_partner_token") || "";
    if (_who && _who.tok === tok) { setWho(_who); return; }
    partnerApi.get("/service-partners/me/dashboard").then((r) => { _who = { p: r.data.partner, role: r.data.user?.role, tok }; setWho(_who); }).catch(() => {});
  }, []);
  return <PartnerShell sub={subFor(who?.p, who?.role)} nav={navFor(who?.p, who?.role)} title={title} subtitle={subtitle || who?.p?.business_name || who?.p?.name} right={right} testid={testid}>{children}</PartnerShell>;
}
