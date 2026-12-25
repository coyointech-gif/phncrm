import React, { useCallback, useEffect, useState } from "react";
import { Megaphone } from "@phosphor-icons/react";
import { api } from "../../lib/api";
import Composer from "../../components/broadcast/Composer";
import History from "../../components/broadcast/History";
import PushSettings from "../../components/broadcast/PushSettings";
import DeletionRequests from "../../components/broadcast/DeletionRequests";

const TABS = [["compose", "New broadcast"], ["history", "History"], ["settings", "Phone alert settings"], ["deletion", "Account deletions"]];

export default function PushBroadcasts() {
  const [tab, setTab] = useState("compose");
  const [items, setItems] = useState([]);
  const load = useCallback(() => api.get("/crm/push-broadcasts").then((r) => setItems(r.data.items)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (tab !== "history" || !items.some((b) => b.status === "sending")) return undefined;
    const iv = setInterval(load, 4000);
    return () => clearInterval(iv);
  }, [tab, items, load]);
  return (
    <div className="p-6 lg:p-8 space-y-6" data-testid="push-broadcasts-page">
      <div className="flex items-start gap-3">
        <span className="w-11 h-11 rounded-xl bg-[#DC2626] text-white grid place-items-center"><Megaphone size={22} weight="fill"/></span>
        <div>
          <h1 className="font-heading text-3xl text-[#0B1340]">Push Broadcasts</h1>
          <p className="text-sm text-[#5C5A55]">Send offers, ads and announcements to customers' phones, and choose which service alerts ring on their phone.</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-[#E5E2D9]">
        {TABS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => { setTab(k); if (k === "history") load(); }} data-testid={`bc-tab-${k}`}
            className={`px-4 py-2 text-sm font-semibold border-b-2 -mb-px transition-colors ${tab === k ? "border-[#DC2626] text-[#DC2626]" : "border-transparent text-[#5C5A55] hover:text-[#0B1340]"}`}>{l}</button>))}
      </div>
      {tab === "compose" && <Composer onSent={() => { load(); setTab("history"); }}/>}
      {tab === "history" && <History items={items} reload={load}/>}
      {tab === "settings" && <PushSettings/>}
      {tab === "deletion" && <DeletionRequests/>}
    </div>
  );
}
