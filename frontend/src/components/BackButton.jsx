import React from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft } from "@phosphor-icons/react";

/** Plain "Back" that returns to the previous screen (Home when opened directly). */
export const BackButton = ({ testid = "page-back", label = "Back", fallback = "/me", className = "" }) => {
  const nav = useNavigate();
  const loc = useLocation();
  const go = () => (loc.key && loc.key !== "default" ? nav(-1) : nav(fallback, { replace: true }));
  return (
    <button type="button" onClick={go} data-testid={testid} aria-label="Back"
            className={`inline-flex items-center gap-1.5 text-[15px] text-[#374151] active:scale-95 transition-transform ${className}`}>
      <ArrowLeft size={18}/>{label && <span>{label}</span>}
    </button>
  );
};
