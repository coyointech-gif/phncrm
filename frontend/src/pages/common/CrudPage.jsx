import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Plus, Trash, PencilSimple, X } from "@phosphor-icons/react";

/**
 * Generic CRUD page component.
 * schema: { title, subtitle, path, columns: [{key,label,render?}], fields: [{key,label,type,options?,required}] }
 */
export default function CrudPage({ schema }) {
  const [items, setItems] = useState([]);
  const [form, setForm] = useState({});
  const [editingId, setEditingId] = useState(null);
  const [open, setOpen] = useState(false);
  const [remote, setRemote] = useState({}); // { fieldKey: [{id, label}] }

  const load = async () => {
    try { const r = await api.get(schema.path); setItems(r.data); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [schema.path]);

  // Fetch remote options once per schema
  useEffect(() => {
    (async () => {
      const next = {};
      for (const f of schema.fields || []) {
        if (f.type === "remote_select") {
          try {
            const r = await api.get(f.path);
            next[f.key] = r.data;
          } catch { next[f.key] = []; }
        }
      }
      setRemote(next);
    })();
    // eslint-disable-next-line
  }, [JSON.stringify(schema.fields)]);

  const openNew = () => {
    const init = {};
    schema.fields.forEach(f => {
      init[f.key] = f.type === "number" ? 0
        : f.type === "checkbox" ? !!f.default
        : (f.default ?? "");
    });
    setForm(init);
    setEditingId(null);
    setOpen(true);
  };

  const openEdit = (it) => {
    setForm({ ...it });
    setEditingId(it.id);
    setOpen(true);
  };

  const submit = async (e) => {
    e.preventDefault();
    const payload = {};
    schema.fields.forEach(f => {
      let v = form[f.key];
      if (f.type === "number") v = Number(v);
      if (f.type === "checkbox") v = !!v;
      payload[f.key] = v === "" ? null : v;
    });
    try {
      if (editingId) { await api.put(`${schema.path}/${editingId}`, payload); toast.success("Updated"); }
      else { await api.post(schema.path, payload); toast.success("Created"); }
      setOpen(false); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const del = async (id) => {
    if (!window.confirm("Delete this item?")) return;
    try { await api.delete(`${schema.path}/${id}`); toast.success("Deleted"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell
      title={schema.title}
      subtitle={schema.subtitle}
      actions={
        <button data-testid="crud-add" onClick={openNew}
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium transition-colors">
          <Plus size={14} weight="bold" /> Add new
        </button>
      }
    >
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid={`crud-table-${schema.path.replace(/\//g, "-")}`}>
            <thead>
              <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                {schema.columns.map(c => <th key={c.key} className="px-6 py-3">{c.label}</th>)}
                <th className="px-6 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && (
                <tr><td colSpan={schema.columns.length + 1} className="px-6 py-12 text-center text-[#8A8780]">
                  No records yet.
                </td></tr>
              )}
              {items.map((it, i) => (
                <tr key={it.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                  {schema.columns.map(c => (
                    <td key={c.key} className="px-6 py-3">{c.render ? c.render(it) : (it[c.key] ?? "—")}</td>
                  ))}
                  <td className="px-6 py-3 text-right">
                    <button data-testid={`crud-edit-${it.id}`} onClick={() => openEdit(it)}
                            className="text-[#2D5A27] text-xs inline-flex items-center gap-1 mr-4">
                      <PencilSimple size={12} />Edit
                    </button>
                    <button data-testid={`crud-del-${it.id}`} onClick={() => del(it.id)}
                            className="text-[#C25D38] text-xs inline-flex items-center gap-1">
                      <Trash size={12} />Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => setOpen(false)}>
          <div className="bg-white border border-[#E5E2D9] rounded-md w-full max-w-lg p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-5">
              <div>
                <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{schema.subtitle}</div>
                <div className="font-heading text-lg">{editingId ? "Edit" : "New"} {schema.title}</div>
              </div>
              <button onClick={() => setOpen(false)} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16} /></button>
            </div>
            <form onSubmit={submit} className="space-y-4" data-testid="crud-form">
              {schema.fields.map(f => {
                const hide = f.showIf && !f.showIf(form);
                if (hide) return null;
                return (
                  <div key={f.key}>
                    {f.type !== "checkbox" && (
                      <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{f.label}</label>
                    )}
                    {f.type === "select" ? (
                      <select value={form[f.key] ?? ""} required={f.required}
                              data-testid={`crud-field-${f.key}`}
                              onChange={(e) => setForm(s => ({ ...s, [f.key]: e.target.value }))}
                              className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                        {f.options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                      </select>
                    ) : f.type === "remote_select" ? (
                      <select value={form[f.key] ?? ""} required={f.required}
                              data-testid={`crud-field-${f.key}`}
                              onChange={(e) => setForm(s => ({ ...s, [f.key]: e.target.value }))}
                              className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                        <option value="">{f.placeholder || "— none —"}</option>
                        {(remote[f.key] || []).map(o =>
                          <option key={o.id} value={o.id}>{f.labelFn ? f.labelFn(o) : o.name}</option>
                        )}
                      </select>
                    ) : f.type === "checkbox" ? (
                      <label className="flex items-center gap-2 text-sm text-[#1A1A1A] cursor-pointer select-none">
                        <input type="checkbox" checked={!!form[f.key]}
                               data-testid={`crud-field-${f.key}`}
                               onChange={(e) => setForm(s => ({ ...s, [f.key]: e.target.checked }))}
                               className="accent-[#2D5A27] w-4 h-4" />
                        {f.label}
                      </label>
                    ) : (
                      <input type={f.type === "number" ? "number" : "text"}
                             step={f.type === "number" ? "any" : undefined}
                             value={form[f.key] ?? ""}
                             required={f.required}
                             data-testid={`crud-field-${f.key}`}
                             onChange={(e) => setForm(s => ({ ...s, [f.key]: e.target.value }))}
                             className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md" />
                    )}
                    {f.helper && <div className="text-[11px] text-[#8A8780] mt-1">{typeof f.helper === "function" ? f.helper(form) : f.helper}</div>}
                  </div>
                );
              })}
              <button type="submit" data-testid="crud-save"
                      className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium transition-colors">
                {editingId ? "Save changes" : "Create"}
              </button>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
