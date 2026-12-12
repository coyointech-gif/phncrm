import React from "react";
import { useParams } from "react-router-dom";
import { useCustomerCms } from "../../lib/useCustomerCms";
import { menuIcon } from "../../lib/menuIcons";
import { BackButton } from "../../components/BackButton";

/** Shown when a menu is set to "Coming soon" in the Customer App CMS. */
export default function MeComingSoon({ menuKey }) {
  const params = useParams();
  const key = menuKey || params.key;
  const cms = useCustomerCms();
  const m = [...(cms.menus?.top || []), ...(cms.menus?.bottom || [])].find((x) => x.key === key);
  const Icon = menuIcon(m?.icon);
  return (
    <div className="px-4 py-4" data-testid="me-coming-soon">
      <BackButton testid="coming-soon-back"/>
      <div className="mt-10 text-center px-4">
        <div className="mx-auto w-24 h-24 rounded-[30px] bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white grid place-items-center shadow-[0_14px_30px_rgba(225,29,46,0.35)]">
          <Icon size={46} weight="duotone"/>
        </div>
        <span className="inline-block mt-6 px-3 py-1 rounded-full bg-[#FFF1F2] text-[#E11D2E] text-[11px] font-bold uppercase tracking-[0.18em]">Coming soon</span>
        <h1 className="mt-3 font-display font-black text-[28px] text-[#0B1340]" data-testid="coming-soon-title">{m?.label || "New feature"}</h1>
        <p className="mt-2 text-[14px] text-[#4B5563] leading-relaxed" data-testid="coming-soon-note">
          {m?.soon_note || "We're getting this ready for you. It will be available here very soon."}
        </p>
      </div>
    </div>
  );
}
