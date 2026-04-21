import React, { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  MapPin, Phone, Envelope, User, House, ArrowLeft, CheckCircle, XCircle, Clock,
} from "@phosphor-icons/react";

const STATUS_ICON = { approved: CheckCircle, pending: Clock, rejected: XCircle };

export default function CustomerDetail() {
  const { id } = useParams();
  const [c, setC] = useState(null);
  const [tab, setTab] = useState("overview");

  const load = async () => {
    try { const r = await api.get(`/customers/${id}`); setC(r.data); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [id]);

  const verify = async (decision) => {
    try {
      await api.post(`/customers/${id}/verify`, { decision });
      toast.success(`Customer ${decision}`);
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  if (!c) return <AppShell title="Customer" subtitle="Loading"><div className="p-6">Loading…</div></AppShell>;

  const Icon = STATUS_ICON[c.status] || Clock;
  return (
    <AppShell
      title={c.name}
      subtitle="Customer profile"
      actions={
        <Link to="/customers" className="text-sm text-[#5C5A55] inline-flex items-center gap-1"><ArrowLeft size={12} />Back</Link>
      }
    >
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-1 bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="flex items-center gap-3">
            <div className="w-14 h-14 rounded-full bg-[#D4E0D1] flex items-center justify-center">
              <User size={26} color="#2D5A27" weight="fill" />
            </div>
            <div>
              <div className="font-heading text-xl">{c.name}</div>
              <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{c.customer_type}</div>
            </div>
          </div>
          <div className={`mt-4 inline-flex items-center gap-1 px-2.5 py-1 rounded text-[10px] uppercase tracking-[0.2em] ${
            c.status === "approved" ? "bg-[#D4E0D1] text-[#1A3317]" :
            c.status === "pending" ? "bg-[#F9E4B7] text-[#7A5A11]" :
            "bg-[#F4C7B9] text-[#7A2E18]"
          }`}>
            <Icon size={11} weight="fill" /> {c.status}
          </div>
          <div className="mt-6 space-y-3 text-sm">
            <InfoRow icon={Phone} label="Phone" value={c.phone} />
            {c.alternate_phone && <InfoRow icon={Phone} label="Alt phone" value={c.alternate_phone} />}
            {c.email && <InfoRow icon={Envelope} label="Email" value={c.email} />}
            <InfoRow icon={MapPin} label="GPS" value={`${c.latitude?.toFixed(5)}, ${c.longitude?.toFixed(5)}`} />
            <InfoRow icon={House} label="Address" value={c.address || "—"} />
          </div>
          {c.status === "pending" && (
            <div className="mt-6 pt-6 border-t border-[#E5E2D9] space-y-2">
              <button data-testid="detail-approve" onClick={() => verify("approved")}
                      className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                <CheckCircle size={14} weight="bold"/>Approve
              </button>
              <button data-testid="detail-reject" onClick={() => verify("rejected")}
                      className="w-full h-10 border border-[#C25D38] text-[#C25D38] rounded-md text-sm font-medium inline-flex items-center justify-center gap-2 hover:bg-[#C25D38]/8">
                <XCircle size={14} weight="bold"/>Reject
              </button>
            </div>
          )}
        </div>

        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md">
          <div className="flex border-b border-[#E5E2D9]">
            {["overview", "history", "payments", "inventory"].map(t => (
              <button key={t} data-testid={`tab-${t}`} onClick={() => setTab(t)}
                      className={`px-6 py-3 text-sm capitalize border-b-2 transition-colors ${tab === t ? "border-[#2D5A27] text-[#1A1A1A] font-medium" : "border-transparent text-[#5C5A55] hover:text-[#1A1A1A]"}`}>
                {t}
              </button>
            ))}
          </div>
          <div className="p-6">
            {tab === "overview" && (
              <div className="grid grid-cols-2 gap-4 text-sm">
                <Cell label="Landmark">{c.landmark || "—"}</Cell>
                <Cell label="House No">{c.house_no || "—"}</Cell>
                <Cell label="House Name">{c.house_name || "—"}</Cell>
                <Cell label="Service frequency">{c.service_frequency}</Cell>
                <Cell label="Vehicle access">{c.vehicle_access ? "Yes" : "No"}</Cell>
                <Cell label="Source">{c.source || "admin"}</Cell>
                <Cell label="Created">{new Date(c.created_at).toLocaleString()}</Cell>
              </div>
            )}
            {tab === "history" && <EmptyTab label="No booking history yet. This appears in Operations module." />}
            {tab === "payments" && <EmptyTab label="Payment records will appear here when Finance module is enabled." />}
            {tab === "inventory" && <EmptyTab label="QR bag assignments will appear here when QR module is enabled." />}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

const InfoRow = ({ icon: Icon, label, value }) => (
  <div className="flex items-start gap-3">
    <div className="w-8 h-8 rounded bg-[#F7F6F2] flex items-center justify-center shrink-0">
      <Icon size={14} color="#2D5A27" />
    </div>
    <div>
      <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">{label}</div>
      <div className="text-[#1A1A1A]">{value}</div>
    </div>
  </div>
);
const Cell = ({ label, children }) => (
  <div>
    <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">{label}</div>
    <div className="mt-1 text-[#1A1A1A]">{children}</div>
  </div>
);
const EmptyTab = ({ label }) => (
  <div className="py-16 text-center text-sm text-[#8A8780]">{label}</div>
);
