import React, { useEffect, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Plus, PencilSimple, UserCircle, ShieldCheck, Power, Eye,
} from "@phosphor-icons/react";

const ROLE_STYLE = {
  office: "bg-[#D4E0D1] text-[#1A3317]",
  office_staff: "bg-[#D4E0D1] text-[#1A3317]",
  manager: "bg-[#F9E4B7] text-[#7A5A11]",
  hr: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function OfficeStaffList() {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("all");
  const nav = useNavigate();

  const load = async () => {
    try {
      const r = await api.get("/office-staff");
      setItems(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); }, []);

  const toggle = async (s) => {
    const path = s.status === "inactive" ? "activate" : "deactivate";
    if (!window.confirm(`${path === "activate" ? "Activate" : "Deactivate"} ${s.name}?`)) return;
    try {
      await api.post(`/office-staff/${s.id}/${path}`);
      toast.success(`Staff ${path}d`);
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const rows = filter === "all" ? items : items.filter(i => i.role === filter);

  return (
    <AppShell title="Staff Management" subtitle="Office / Manager / HR"
      actions={
        <button data-testid="btn-new-office-staff" onClick={() => nav("/admin/staff-mgmt/new")}
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14} weight="bold"/>Add staff
        </button>
      }
    >
      <div className="flex gap-2 mb-4" data-testid="role-filter">
        {["all", "office", "manager", "hr"].map(r => (
          <button key={r} onClick={() => setFilter(r)} data-testid={`filter-${r}`}
                  className={`px-3 h-9 rounded-md text-xs uppercase tracking-[0.18em] border ${filter === r ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white border-[#E5E2D9] text-[#5C5A55]"}`}>
            {r}
          </button>
        ))}
      </div>

      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <table className="w-full text-sm" data-testid="office-staff-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Name</th>
              <th className="px-6 py-3">Code</th>
              <th className="px-6 py-3">Email</th>
              <th className="px-6 py-3">Role</th>
              <th className="px-6 py-3">Status</th>
              <th className="px-6 py-3">Duty</th>
              <th className="px-6 py-3 text-right">Rate</th>
              <th className="px-6 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={8} className="px-6 py-12 text-center text-[#8A8780]">No staff.</td></tr>}
            {rows.map((s, i) => (
              <tr key={s.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                <td className="px-6 py-3 font-medium flex items-center gap-2">
                  <UserCircle size={18} color="#2D5A27" weight="duotone"/> {s.name}
                </td>
                <td className="px-6 py-3 font-mono text-xs">{s.staff_code || "—"}</td>
                <td className="px-6 py-3 text-xs text-[#5C5A55]">{s.email}</td>
                <td className="px-6 py-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${ROLE_STYLE[s.role] || "bg-[#E5E2D9]"}`}>{s.role}</span>
                </td>
                <td className="px-6 py-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${s.status === "inactive" ? "bg-[#F4C7B9] text-[#7A2E18]" : "bg-[#D4E0D1] text-[#1A3317]"}`}>
                    {s.status || "active"}
                  </span>
                </td>
                <td className="px-6 py-3 text-xs">
                  {s.current_duty ? (
                    <span className="font-mono text-[#2D5A27]">● {s.current_duty.status}</span>
                  ) : <span className="text-[#8A8780]">—</span>}
                </td>
                <td className="px-6 py-3 text-right font-mono text-xs">₹{s.hourly_rate || 0}/hr</td>
                <td className="px-6 py-3 text-right">
                  <Link to={`/admin/staff-mgmt/${s.id}`} data-testid={`view-${s.id}`}
                        className="text-[#2D5A27] text-xs mr-3 inline-flex items-center gap-1"><Eye size={12}/>View</Link>
                  <Link to={`/admin/staff-mgmt/${s.id}/edit`} data-testid={`edit-${s.id}`}
                        className="text-[#2D5A27] text-xs mr-3 inline-flex items-center gap-1"><PencilSimple size={12}/>Edit</Link>
                  <button onClick={() => toggle(s)} data-testid={`toggle-${s.id}`}
                          className={`text-xs inline-flex items-center gap-1 ${s.status === "inactive" ? "text-[#2D5A27]" : "text-[#C25D38]"}`}>
                    <Power size={12}/>{s.status === "inactive" ? "Activate" : "Deactivate"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex gap-3">
        <Link to="/admin/staff-mgmt/attendance" className="h-10 px-4 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm hover:bg-[#F7F6F2]">
          <ShieldCheck size={14}/>Attendance & Time
        </Link>
        <Link to="/admin/staff-mgmt/payroll" className="h-10 px-4 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm hover:bg-[#F7F6F2]">
          Payroll Summary
        </Link>
        <Link to="/admin/staff-mgmt/roles" className="h-10 px-4 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm hover:bg-[#F7F6F2]">
          Roles & Permissions
        </Link>
      </div>
    </AppShell>
  );
}
