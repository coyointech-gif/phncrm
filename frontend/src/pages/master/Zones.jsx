import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Plus, Trash, PencilSimple, Path, CheckCircle } from "@phosphor-icons/react";

export default function Zones() {
  const [zones, setZones] = useState([]);
  const [wards, setWards] = useState([]);
  const [name, setName] = useState("");
  const [selected, setSelected] = useState(new Set());
  const [editing, setEditing] = useState(null);

  const load = async () => {
    try {
      const [z, w] = await Promise.all([
        api.get("/zones"),
        api.get("/locations?type=ward"),
      ]);
      setZones(z.data);
      setWards(w.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); }, []);

  const toggleWard = (id) => {
    const s = new Set(selected);
    if (s.has(id)) s.delete(id); else s.add(id);
    setSelected(s);
  };

  const reset = () => {
    setName("");
    setSelected(new Set());
    setEditing(null);
  };

  const save = async (e) => {
    e.preventDefault();
    try {
      const payload = { name, ward_ids: Array.from(selected) };
      if (editing) {
        await api.put(`/zones/${editing}`, payload);
        toast.success("Zone updated");
      } else {
        await api.post("/zones", payload);
        toast.success("Zone created");
      }
      reset();
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const del = async (id) => {
    if (!window.confirm("Delete this zone?")) return;
    try {
      await api.delete(`/zones/${id}`);
      toast.success("Deleted");
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const edit = (z) => {
    setEditing(z.id);
    setName(z.name);
    setSelected(new Set(z.ward_ids || []));
  };

  // Wards already assigned to a different zone (non-selectable)
  const takenWards = new Set();
  zones.forEach(z => {
    if (z.id !== editing) (z.ward_ids || []).forEach(w => takenWards.add(w));
  });

  return (
    <AppShell title="Health Zones" subtitle="Master Control">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md">
          <div className="px-6 py-4 border-b border-[#E5E2D9]">
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Operational zones</div>
            <div className="font-heading text-lg">Wards grouped into zones</div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="zones-table">
              <thead>
                <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                  <th className="px-6 py-3">Zone</th>
                  <th className="px-6 py-3">Wards</th>
                  <th className="px-6 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {zones.length === 0 && (
                  <tr><td colSpan={3} className="px-6 py-12 text-center text-[#8A8780]">No zones yet.</td></tr>
                )}
                {zones.map((z, i) => (
                  <tr key={z.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                    <td className="px-6 py-3">
                      <div className="flex items-center gap-2">
                        <Path size={14} color="#2D5A27" weight="fill" />
                        <span className="font-medium">{z.name}</span>
                      </div>
                    </td>
                    <td className="px-6 py-3 text-[#5C5A55]">{(z.ward_ids || []).length} wards</td>
                    <td className="px-6 py-3 text-right">
                      <button data-testid={`zone-edit-${z.id}`} onClick={() => edit(z)} className="text-[#2D5A27] text-xs inline-flex items-center gap-1 mr-4"><PencilSimple size={12} />Edit</button>
                      <button data-testid={`zone-del-${z.id}`} onClick={() => del(z.id)} className="text-[#C25D38] text-xs inline-flex items-center gap-1"><Trash size={12} />Delete</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{editing ? "Edit zone" : "New zone"}</div>
          <div className="font-heading text-lg mb-4">Group wards</div>
          <form onSubmit={save} className="space-y-4" data-testid="zone-form">
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Name</label>
              <input data-testid="zone-name" required value={name}
                     onChange={(e) => setName(e.target.value)}
                     className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md" />
            </div>
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">
                Wards ({selected.size})
              </label>
              <div className="max-h-64 overflow-y-auto border border-[#E5E2D9] rounded-md">
                {wards.length === 0 && (
                  <div className="p-3 text-xs text-[#8A8780]">No wards found. Add wards under an LSGD first.</div>
                )}
                {wards.map(w => {
                  const taken = takenWards.has(w.id);
                  const checked = selected.has(w.id);
                  return (
                    <label key={w.id}
                           className={`flex items-center gap-3 px-3 py-2 border-b border-[#E5E2D9] text-sm ${taken ? "opacity-40 cursor-not-allowed" : "cursor-pointer hover:bg-[#F7F6F2]"}`}>
                      <input type="checkbox" disabled={taken} checked={checked}
                             onChange={() => toggleWard(w.id)}
                             data-testid={`ward-${w.id}`}
                             className="accent-[#2D5A27]"/>
                      <span className="flex-1">{w.name}</span>
                      {taken && <span className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">In zone</span>}
                    </label>
                  );
                })}
              </div>
            </div>
            <div className="flex gap-2">
              <button data-testid="zone-save" type="submit"
                      className="flex-1 h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                {editing ? <><CheckCircle size={14} weight="bold"/>Update</> : <><Plus size={14} weight="bold"/>Create</>}
              </button>
              {editing && (
                <button type="button" onClick={reset}
                        className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
              )}
            </div>
            <div className="text-xs text-[#5C5A55] mt-2">
              Rule: each ward can belong to only one zone.
            </div>
          </form>
        </div>
      </div>
    </AppShell>
  );
}
