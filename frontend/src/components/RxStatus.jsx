import React from "react";

export const RX_STATUS = {
  submitted: ["Sent", "#1D4ED8", "#EFF6FF"], reviewing: ["Checking", "#B45309", "#FFFBEB"], quoted: ["Price ready", "#7C3AED", "#F5F3FF"],
  ordered: ["Ordered", "#0F766E", "#F0FDFA"], fulfilled: ["Delivered", "#15803D", "#ECFDF3"], rejected: ["Rejected", "#B42318", "#FEF2F2"],
  cancelled: ["Cancelled", "#6B7280", "#F3F4F6"],
};

export const RxStatus = ({ s }) => {
  const [l, c, bg] = RX_STATUS[s] || [s, "#374151", "#F3F4F6"];
  return <span className="shrink-0 px-2 py-0.5 rounded-full text-[10.5px] font-bold" style={{ color: c, background: bg }} data-testid={`rx-status-${s}`}>{l}</span>;
};
