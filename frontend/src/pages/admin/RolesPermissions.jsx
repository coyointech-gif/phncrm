import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { ShieldCheck, Clock } from "@phosphor-icons/react";

export default function RolesPermissions() {
  const [data, setData] = useState(null);
  useEffect(() => {
    api.get("/roles/matrix").then(r => setData(r.data))
      .catch(e => toast.error(formatApiError(e)));
  }, []);

  if (!data) return <AppShell title="Roles & Permissions"><div className="text-sm text-[#8A8780]">Loading…</div></AppShell>;

  return (
    <AppShell title="Roles & Permissions" subtitle="Staff Management · read-only">
      <div className="bg-white border border-[#E5E2D9] rounded-md p-5 mb-5">
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] flex items-center gap-1 mb-2">
          <Clock size={11}/>Duty-tracked roles
        </div>
        <div className="flex flex-wrap gap-2">
          {data.tracked_roles.map(r => (
            <span key={r} className="text-xs font-mono bg-[#D4E0D1] text-[#1A3317] px-3 py-1 rounded">{r}</span>
          ))}
        </div>
        <p className="text-xs text-[#5C5A55] mt-3">
          Users with these roles must start duty via the top-bar widget. 5-minute auto-idle is enforced.
          Only one active session per user is allowed.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4" data-testid="roles-matrix">
        {Object.entries(data.roles).map(([role, perms]) => (
          <div key={role} className="bg-white border border-[#E5E2D9] rounded-md p-5">
            <div className="flex items-center gap-2 mb-3">
              <ShieldCheck size={16} color="#2D5A27" weight="duotone"/>
              <div className="font-heading text-lg capitalize">{role.replace(/_/g, " ")}</div>
              {data.tracked_roles.includes(role) && (
                <span className="text-[9px] uppercase tracking-[0.18em] bg-[#F9E4B7] text-[#7A5A11] px-2 py-0.5 rounded">tracked</span>
              )}
            </div>
            <div className="space-y-1">
              {perms.map(p => (
                <div key={p} className="text-xs font-mono text-[#5C5A55]">
                  <span className="inline-block w-2 h-2 rounded-full bg-[#2D5A27] mr-2"></span>{p}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </AppShell>
  );
}
