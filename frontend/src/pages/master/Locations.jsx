import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Plus, Trash, PencilSimple, CaretRight, CaretDown, MapTrifold, Buildings,
  GlobeHemisphereWest, Tree, House,
} from "@phosphor-icons/react";

const TYPE_HIERARCHY = ["state", "district", "lsgd", "ward"];
const NEXT_TYPE = { state: "district", district: "lsgd", lsgd: "ward", ward: null };
const ICON = {
  state: GlobeHemisphereWest, district: Buildings, lsgd: Tree, ward: House,
};

function flatten(nodes, depth, out, expanded) {
  for (const n of nodes) {
    out.push({ ...n, _depth: depth });
    if (expanded[n.id] !== false && n.children && n.children.length > 0) {
      flatten(n.children, depth + 1, out, expanded);
    }
  }
  return out;
}

export default function Locations() {
  const [tree, setTree] = useState([]);
  const [expanded, setExpanded] = useState({});
  const [selected, setSelected] = useState(null);
  const [form, setForm] = useState({ mode: "create", type: "state", parent_id: null, name: "", id: null });

  const load = async () => {
    try {
      const r = await api.get("/locations/tree");
      setTree(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); }, []);

  const startAddRoot = () => {
    setForm({ mode: "create", type: "state", parent_id: null, name: "", id: null });
    setSelected(null);
  };

  const startAddChild = () => {
    if (!selected) return;
    const nt = NEXT_TYPE[selected.type];
    if (!nt) { toast.error("Ward is the deepest level"); return; }
    setForm({ mode: "create", type: nt, parent_id: selected.id, name: "", id: null });
  };

  const startEdit = () => {
    if (!selected) return;
    setForm({ mode: "edit", type: selected.type, parent_id: selected.parent_id, name: selected.name, id: selected.id });
  };

  const doDelete = async () => {
    if (!selected) return;
    if (!window.confirm(`Delete "${selected.name}"?`)) return;
    try {
      await api.delete(`/locations/${selected.id}`);
      toast.success("Deleted");
      await load();
      setForm({ mode: "create", type: "state", parent_id: null, name: "", id: null });
      setSelected(null);
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const save = async (e) => {
    e.preventDefault();
    try {
      if (form.mode === "edit") {
        await api.put(`/locations/${form.id}`, { name: form.name, type: form.type, parent_id: form.parent_id });
        toast.success("Updated");
      } else {
        await api.post("/locations", { name: form.name, type: form.type, parent_id: form.parent_id });
        toast.success("Created");
      }
      await load();
      setForm(f => ({ ...f, name: "" }));
    } catch (err) { toast.error(formatApiError(err)); }
  };

  const flat = flatten(tree, 0, [], expanded);
  const toggle = (id) => setExpanded(e => ({ ...e, [id]: e[id] === false ? true : false }));

  return (
    <AppShell
      title="Location Hierarchy"
      subtitle="Master Control"
      actions={
        <button
          data-testid="btn-add-state"
          onClick={startAddRoot}
          className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium transition-colors"
        >
          <Plus size={14} weight="bold" /> Add State
        </button>
      }
    >
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md">
          <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center justify-between">
            <div>
              <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Tree View</div>
              <div className="font-heading text-lg">State → District → LSGD → Ward</div>
            </div>
            <div className="flex gap-2">
              <button data-testid="btn-add-child"
                      disabled={!selected || !NEXT_TYPE[selected?.type]}
                      onClick={startAddChild}
                      className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-40">
                <Plus size={12} /> Add child
              </button>
              <button data-testid="btn-edit" disabled={!selected} onClick={startEdit}
                      className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-40">
                <PencilSimple size={12} /> Edit
              </button>
              <button data-testid="btn-delete" disabled={!selected} onClick={doDelete}
                      className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs text-[#C25D38] flex items-center gap-1.5 hover:bg-[#C25D38]/8 disabled:opacity-40">
                <Trash size={12} /> Delete
              </button>
            </div>
          </div>
          <div className="p-4 min-h-[500px]" data-testid="tree-root">
            {flat.length === 0 && (
              <div className="py-20 text-center text-sm text-[#8A8780]">
                No locations yet. Start by adding a State.
              </div>
            )}
            {flat.map((n) => {
              const Icon = ICON[n.type] || MapTrifold;
              const isSel = selected?.id === n.id;
              const hasChildren = n.children && n.children.length > 0;
              const isOpen = expanded[n.id] !== false;
              return (
                <div
                  key={n.id}
                  data-testid={`node-${n.id}`}
                  className={`flex items-center gap-2 px-3 py-2 rounded-md cursor-pointer transition-colors ${isSel ? "bg-[#D4E0D1]" : "hover:bg-[#EFEDE5]"}`}
                  style={{ marginLeft: n._depth * 16 }}
                  onClick={() => setSelected(n)}
                >
                  {hasChildren ? (
                    <button onClick={(e) => { e.stopPropagation(); toggle(n.id); }}
                            className="text-[#8A8780] p-0.5">
                      {isOpen ? <CaretDown size={14} /> : <CaretRight size={14} />}
                    </button>
                  ) : (
                    <span className="w-[22px]" />
                  )}
                  <Icon size={14} color="#2D5A27" weight="duotone" />
                  <div className="flex-1 text-sm text-[#1A1A1A] truncate">{n.name}</div>
                  <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">{n.type}</div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">
            {form.mode === "edit" ? "Edit location" : "Create location"}
          </div>
          <div className="font-heading text-lg mb-4">
            {form.mode === "edit" ? `Editing "${form.name || "..."}"` : `New ${form.type}`}
          </div>
          <form onSubmit={save} className="space-y-4" data-testid="location-form">
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Type</label>
              <select
                data-testid="input-type"
                value={form.type}
                onChange={(e) => setForm(f => ({ ...f, type: e.target.value }))}
                disabled={form.mode === "edit"}
                className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white disabled:bg-[#F7F6F2]"
              >
                {TYPE_HIERARCHY.map(t => <option key={t} value={t}>{t.toUpperCase()}</option>)}
              </select>
            </div>
            {form.type !== "state" && (
              <div className="text-xs text-[#5C5A55] bg-[#F7F6F2] border border-[#E5E2D9] rounded-md p-3">
                Parent: <span className="font-medium text-[#1A1A1A]">
                  {form.parent_id ? "Selected location" : "— none — (select a parent in the tree)"}
                </span>
              </div>
            )}
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Name</label>
              <input
                data-testid="input-name"
                value={form.name}
                onChange={(e) => setForm(f => ({ ...f, name: e.target.value }))}
                required
                className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"
              />
            </div>
            <button
              data-testid="btn-save-location"
              type="submit"
              className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium transition-colors"
            >
              {form.mode === "edit" ? "Save changes" : "Create"}
            </button>
          </form>
          <div className="mt-6 pt-6 border-t border-[#E5E2D9] text-xs text-[#5C5A55] leading-relaxed">
            <div className="font-medium text-[#1A1A1A] mb-1">Rules</div>
            • Ward requires an LSGD parent<br/>
            • Cannot delete location if it has children<br/>
            • Cannot delete if linked to customers
          </div>
        </div>
      </div>
    </AppShell>
  );
}
