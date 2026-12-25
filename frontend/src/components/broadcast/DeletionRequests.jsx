import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { dmyhm } from "../../lib/dates";

export default function DeletionRequests() {
  const [items, setItems] = useState(null);
  const load = () => api.get("/crm/account-deletions").then((r) => setItems(r.data.items)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const decide = async (id, action) => {
    if (action === "approve" && !window.confirm("Delete this customer's account? They will no longer be able to log in.")) return;
    try { await api.post(`/crm/account-deletions/${id}`, { action }); toast.success(action === "approve" ? "Account deleted" : "Request rejected"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  if (!items) return null;
  return (
    <div className="space-y-3" data-testid="deletion-requests">
      <p className="text-sm text-[#5C5A55]">Customers ask from the app (Settings → Delete my account) or from <b>rescigo.in/delete-account</b>. Call to confirm, then approve within 7 days.</p>
      {!items.length && <div className="text-sm text-[#8A8780] py-8 text-center" data-testid="deletion-empty">No requests.</div>}
      {items.map((r) => (
        <div key={r.id} className="rounded-xl border border-[#E5E2D9] p-4 flex flex-wrap items-center gap-3" data-testid={`deletion-${r.id}`}>
          <div className="flex-1 min-w-[200px]">
            <div className="font-semibold">{r.customer_name || r.given_name || "Customer"} · {r.phone}</div>
            <div className="text-xs text-[#8A8780]">{dmyhm(r.created_at)} · from {r.source === "web" ? "website" : "app"}{r.reason ? ` · “${r.reason}”` : ""}</div>
          </div>
          {r.status === "pending" ? (
            <div className="flex gap-2">
              <button type="button" onClick={() => decide(r.id, "approve")} className="h-9 px-4 rounded-full bg-[#DC2626] text-white text-xs font-bold" data-testid={`deletion-approve-${r.id}`}>Delete account</button>
              <button type="button" onClick={() => decide(r.id, "reject")} className="h-9 px-4 rounded-full border border-[#E5E2D9] text-xs font-bold" data-testid={`deletion-reject-${r.id}`}>Reject</button>
            </div>
          ) : <span className="text-xs font-semibold capitalize text-[#5C5A55]">{r.status}</span>}
        </div>
      ))}
    </div>
  );
}
