import React, { useState } from "react";
import { useAuth } from "../../../lib/auth";
import AppShell from "../../../components/layout/AppShell";
import HistoryTab from "./HistoryTab";
import SettingsTab from "./SettingsTab";
import DefinitionsTab from "./DefinitionsTab";

const TABS = [["history", "Reports & delivery"], ["settings", "Schedule & recipients"], ["definitions", "KPI definitions"]];

export default function MgmtReports() {
  const { user } = useAuth();
  const [tab, setTab] = useState("history");
  const isSuper = user?.role === "superadmin";
  return (
    <AppShell title="Management Reports" subtitle="Risk & Finance · Automated management intelligence">
    <div className="space-y-5" data-testid="mgmt-reports-page">
      <div>
        <p className="text-sm text-[#717782] max-w-2xl">Morning report (yesterday, full day) and evening debrief (today so far, provisional) are emailed automatically in IST.
          Each report is a fixed snapshot; later corrections create a new revision.</p>
      </div>
      <div className="flex gap-2 flex-wrap">
        {TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} data-testid={`mr-tab-${k}`}
            className={`h-9 px-4 rounded-full text-sm border transition-colors ${tab === k ? "bg-[#D71920] text-white border-[#D71920]" : "bg-white border-[#E5E7EB] hover:border-[#D71920]"}`}>{l}</button>
        ))}
      </div>
      {tab === "history" && <HistoryTab isSuper={isSuper} />}
      {tab === "settings" && <SettingsTab isSuper={isSuper} />}
      {tab === "definitions" && <DefinitionsTab />}
    </div>
    </AppShell>
  );
}
