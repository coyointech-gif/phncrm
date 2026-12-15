import React, { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { UserCircle, IdentificationBadge, Key, Headset, SignOut, CaretDown, SealCheck } from "@phosphor-icons/react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "../ui/dropdown-menu";
import { partnerApi, setPartnerToken } from "../../lib/partnerApi";

const ICONS = { "Profile & Verification": SealCheck, "Verification & Documents": IdentificationBadge };

// keeps partners with force-logout off signed in while they use the app (refresh at most every 6h)
const useSessionRefresh = () => useEffect(() => {
  const last = Number(localStorage.getItem("rescigo_partner_refreshed") || 0);
  if (Date.now() - last < 6 * 3600e3) return;
  partnerApi.post("/service-partners/me/session-refresh").then(r => {
    if (r.data?.access_token) setPartnerToken(r.data.access_token);
    localStorage.setItem("rescigo_partner_refreshed", String(Date.now()));
  }).catch(() => {});
}, []);

export const ProfileMenu = ({ items = [], onLogout }) => {
  const nav = useNavigate();
  useSessionRefresh();
  const item = "flex items-center gap-2.5 px-3 py-2 text-sm cursor-pointer";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="flex items-center gap-1.5 pl-1.5 pr-2.5 py-1.5 rounded-full border border-[#EEE] hover:border-[#E11D2A] transition-colors" data-testid="pmenu-trigger">
          <UserCircle size={30} weight="fill" className="text-[#14213D]"/><CaretDown size={12} className="text-[#6B7280]"/>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60" data-testid="pmenu">
        <DropdownMenuLabel className="text-xs text-[#6B7280]">Profile</DropdownMenuLabel>
        {items.map(i => { const I = ICONS[i.label] || UserCircle; return (
          <DropdownMenuItem key={i.to + i.label} className={item} onSelect={() => nav(i.to)} data-testid={`pmenu-${i.label.toLowerCase().replace(/\W+/g, "-")}`}><I size={18}/>{i.label}</DropdownMenuItem>); })}
        <DropdownMenuItem className={item} onSelect={() => nav("/service-partner/change-password")} data-testid="pmenu-change-password"><Key size={18}/>Change Password</DropdownMenuItem>
        <DropdownMenuSeparator/>
        <DropdownMenuItem className={item} onSelect={() => { window.location.href = "mailto:support@rescigo.in"; }} data-testid="pnav-help"><Headset size={18}/>Help & Support</DropdownMenuItem>
        <DropdownMenuItem className={`${item} text-[#E11D2A]`} onSelect={onLogout} data-testid="pnav-logout"><SignOut size={18}/>Log out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
};
