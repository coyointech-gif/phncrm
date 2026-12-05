import React, { useEffect, useState } from "react";
import { Warning } from "@phosphor-icons/react";

const fmt = (d) => (d ? `${d.slice(8, 10)}-${d.slice(5, 7)}-${d.slice(0, 4)}` : "");

export function DueChip({ due, testid }) {
  if (!due || !(due.amount > 0)) return null;
  return (
    <span data-testid={testid} title={`${due.count} unpaid bill${due.count === 1 ? "" : "s"} since ${fmt(due.oldest_date)}`}
          className="inline-flex flex-col leading-tight px-1.5 py-0.5 rounded-md border text-[10px] font-semibold whitespace-nowrap bg-[#FDE2E1] text-[#B42318] border-[#F5B5B0]">
      <span>Due ₹{Math.round(due.amount).toLocaleString("en-IN")}</span>
      {due.days != null && <span className="font-normal text-[9px] text-[#5C5A55]">from last {due.days} d</span>}
    </span>
  );
}

export function DueBanner({ client, url, testid = "due-banner" }) {
  const [due, setDue] = useState(null);
  useEffect(() => {
    let live = true;
    setDue(null);
    if (url) client.get(url).then((r) => live && setDue(r.data)).catch(() => {});
    return () => { live = false; };
  }, [client, url]);
  if (!due || !(due.amount > 0)) return null;
  return (
    <div data-testid={testid} className="flex items-start gap-2 rounded-md border border-[#F5B5B0] bg-[#FDE2E1] px-3 py-2 text-sm text-[#7A1E14]">
      <Warning size={16} weight="fill" className="mt-0.5 shrink-0"/>
      <div>
        <b data-testid={`${testid}-amount`}>Amount due: ₹{due.amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}</b>
        <div className="text-xs">
          {due.count} unpaid bill{due.count === 1 ? "" : "s"}
          {due.days != null && <> · dues from the last {due.days} day{due.days === 1 ? "" : "s"} (since {fmt(due.oldest_date)})</>}
        </div>
      </div>
    </div>
  );
}
