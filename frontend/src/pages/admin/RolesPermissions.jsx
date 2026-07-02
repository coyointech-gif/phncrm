import React, { useEffect, useMemo, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  ShieldCheck, Plus, PencilSimple, Trash, X, CaretDown, CaretRight,
  CheckSquare, Square,
} from "@phosphor-icons/react";

export default function RolesPermissions() {
  const [matrix, setMatrix] = useState(null);
  const [catalog, setCatalog] = useState(null);
  const [customRoles, setCustomRoles] = useState([]);
  const [editing, setEditing] = useState(null);   // {mode:"new"|"edit", role?}

  const loadAll = async () => {
    try {
      const [m, c, r] = await Promise.all([
        api.get("/roles/matrix"),
        api.get("/modules-catalog"),
        api.get("/custom-roles"),
      ]);
      setMatrix(m.data);
      setCatalog(c.data);
      setCustomRoles(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { loadAll(); }, []);

  const remove = async (role) => {
    if (!window.confirm(`Delete role "${role.label}"?`)) return;
    try {
      await api.delete(`/custom-roles/${role.id}`);
      toast.success("Role deleted");
      loadAll();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  if (!matrix || !catalog) {
    return <AppShell title="Roles & Permissions"><div className="text-sm text-[#8A8780]">Loading…</div></AppShell>;
  }

  return (
    <AppShell title="Roles & Permissions" subtitle="Staff Management"
      actions={
        <button data-testid="btn-new-role"
                onClick={() => setEditing({ mode: "new" })}
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14} weight="bold"/>New role
        </button>
      }>
      {/* Built-in roles (read-only) */}
      <div className="bg-white border border-[#E5E2D9] rounded-md p-5 mb-6">
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-3">
          Built-in roles · read-only
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3" data-testid="builtin-roles-matrix">
          {Object.entries(matrix.roles).map(([role, perms]) => (
            <div key={role} className="border border-[#E5E2D9] rounded-md p-4">
              <div className="flex items-center gap-2 mb-2">
                <ShieldCheck size={14} color="#2D5A27" weight="duotone"/>
                <div className="text-sm font-medium capitalize">{role.replace(/_/g, " ")}</div>
                {(matrix.tracked_roles || []).includes(role) && (
                  <span className="text-[9px] uppercase tracking-[0.18em] bg-[#F9E4B7] text-[#7A5A11] px-2 py-0.5 rounded">tracked</span>
                )}
              </div>
              <div className="flex flex-wrap gap-1">
                {perms.map(p => (
                  <span key={p} className="text-[10px] font-mono bg-[#F7F6F2] text-[#5C5A55] px-2 py-0.5 rounded">{p}</span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Custom roles */}
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="p-5 border-b border-[#E5E2D9] flex justify-between items-center">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
              Custom roles · editable
            </div>
            <div className="font-heading text-base mt-1">
              {customRoles.length} tenant-specific role{customRoles.length === 1 ? "" : "s"}
            </div>
          </div>
        </div>
        <div className="divide-y divide-[#E5E2D9]" data-testid="custom-roles-list">
          {customRoles.length === 0 && (
            <div className="p-8 text-center text-sm text-[#8A8780]">
              No custom roles yet. Click <b>New role</b> to define one.
            </div>
          )}
          {customRoles.map(r => (
            <div key={r.id} className="p-5 flex items-start justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium">{r.label}</span>
                  <code className="text-[11px] bg-[#F7F6F2] text-[#5C5A55] px-1.5 py-0.5 rounded">{r.key}</code>
                  {r.user_count > 0 && (
                    <span className="text-[10px] bg-[#D4E0D1] text-[#1A3317] px-2 py-0.5 rounded">
                      {r.user_count} user{r.user_count === 1 ? "" : "s"}
                    </span>
                  )}
                  {!r.is_active && (
                    <span className="text-[10px] bg-[#E5E2D9] text-[#5C5A55] px-2 py-0.5 rounded">disabled</span>
                  )}
                </div>
                {r.description && (
                  <p className="text-xs text-[#5C5A55] mt-1">{r.description}</p>
                )}
                <div className="flex flex-wrap gap-1 mt-2">
                  {(r.permissions || []).slice(0, 12).map(p => (
                    <span key={p} className="text-[10px] font-mono bg-[#EFF3EE] text-[#1A3317] px-2 py-0.5 rounded">{p}</span>
                  ))}
                  {r.permissions?.length > 12 && (
                    <span className="text-[10px] text-[#8A8780]">+{r.permissions.length - 12} more</span>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button onClick={() => setEditing({ mode: "edit", role: r })}
                        data-testid={`edit-role-${r.id}`}
                        className="text-[#2D5A27] text-xs inline-flex items-center gap-1 h-8 px-3 border border-[#E5E2D9] rounded-md hover:bg-[#F7F6F2]">
                  <PencilSimple size={12}/>Edit
                </button>
                <button onClick={() => remove(r)}
                        data-testid={`delete-role-${r.id}`}
                        disabled={r.user_count > 0}
                        title={r.user_count > 0 ? `Reassign the ${r.user_count} user(s) first` : "Delete role"}
                        className="text-[#C25D38] text-xs inline-flex items-center gap-1 h-8 px-3 border border-[#E5E2D9] rounded-md hover:bg-[#FDE9E4] disabled:opacity-40 disabled:cursor-not-allowed">
                  <Trash size={12}/>Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {editing && (
        <RoleEditor
          catalog={catalog}
          initial={editing.mode === "edit" ? editing.role : null}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); loadAll(); }}
        />
      )}
    </AppShell>
  );
}


// ─────────────────────────────────────────────────────────────
// Role editor modal — create or edit a custom role
// ─────────────────────────────────────────────────────────────
function RoleEditor({ catalog, initial, onClose, onSaved }) {
  const isEdit = !!initial;
  const [form, setForm] = useState({
    key: initial?.key || "",
    label: initial?.label || "",
    description: initial?.description || "",
    permissions: new Set(initial?.permissions || []),
  });
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(() => new Set(catalog.modules.map(m => m.key)));

  const toggleExpand = (k) => {
    const next = new Set(expanded);
    if (next.has(k)) next.delete(k); else next.add(k);
    setExpanded(next);
  };

  const togglePerm = (perm) => {
    const next = new Set(form.permissions);
    if (next.has(perm)) next.delete(perm); else next.add(perm);
    setForm(f => ({ ...f, permissions: next }));
  };

  const toggleModule = (module) => {
    const childKeys = module.children.map(c => c.key);
    const allOn = childKeys.every(k => form.permissions.has(k));
    const next = new Set(form.permissions);
    if (allOn) childKeys.forEach(k => next.delete(k));
    else childKeys.forEach(k => next.add(k));
    setForm(f => ({ ...f, permissions: next }));
  };

  const submit = async (e) => {
    e.preventDefault();
    const payload = {
      key: form.key.toLowerCase().trim(),
      label: form.label.trim(),
      description: form.description.trim(),
      permissions: Array.from(form.permissions),
    };
    if (!payload.label) { toast.error("Label required"); return; }
    if (!isEdit && !/^[a-z0-9_]{2,40}$/.test(payload.key)) {
      toast.error("Key must be 2–40 chars, lowercase letters/digits/underscore only");
      return;
    }
    setBusy(true);
    try {
      if (isEdit) {
        await api.put(`/custom-roles/${initial.id}`, {
          label: payload.label,
          description: payload.description,
          permissions: payload.permissions,
        });
      } else {
        await api.post("/custom-roles", payload);
      }
      toast.success(`Role ${isEdit ? "updated" : "created"}`);
      onSaved();
    } catch (err) { toast.error(formatApiError(err)); }
    setBusy(false);
  };

  const totalPicked = form.permissions.size;

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-start justify-center p-4 overflow-y-auto"
         onClick={onClose}>
      <form onSubmit={submit} onClick={e => e.stopPropagation()}
            data-testid="role-editor-modal"
            className="bg-white rounded-md w-full max-w-3xl my-8 max-h-[95vh] overflow-y-auto">
        <div className="p-6 border-b border-[#E5E2D9] flex justify-between items-center sticky top-0 bg-white z-10">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
              {isEdit ? "Edit role" : "New custom role"}
            </div>
            <div className="font-heading text-lg mt-1">
              {isEdit ? initial.label : "Define a role"}
            </div>
          </div>
          <button type="button" onClick={onClose} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
        </div>

        <div className="p-6 space-y-5">
          <div className="grid md:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] text-[#5C5A55] mb-1">Key {isEdit && "(locked)"}</label>
              <input value={form.key} disabled={isEdit}
                     onChange={e => setForm(f => ({ ...f, key: e.target.value }))}
                     data-testid="role-editor-key"
                     placeholder="e.g. logistics_lead"
                     className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono disabled:bg-[#F7F6F2] disabled:text-[#8A8780] focus:border-[#2D5A27] outline-none"/>
            </div>
            <div>
              <label className="block text-[11px] text-[#5C5A55] mb-1">Label</label>
              <input value={form.label}
                     onChange={e => setForm(f => ({ ...f, label: e.target.value }))}
                     data-testid="role-editor-label"
                     placeholder="e.g. Logistics Lead"
                     className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm focus:border-[#2D5A27] outline-none"/>
            </div>
          </div>

          <div>
            <label className="block text-[11px] text-[#5C5A55] mb-1">Description (optional)</label>
            <input value={form.description}
                   onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
                   data-testid="role-editor-desc"
                   placeholder="One-line description of what this role does"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm focus:border-[#2D5A27] outline-none"/>
          </div>

          <div>
            <div className="flex justify-between items-center mb-2">
              <label className="block text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                Modules & permissions
              </label>
              <span className="text-[11px] text-[#5C5A55]">
                {totalPicked} selected
              </span>
            </div>

            <div className="space-y-2" data-testid="role-editor-modules">
              {catalog.modules.map(m => {
                const childKeys = m.children.map(c => c.key);
                const chosen = childKeys.filter(k => form.permissions.has(k)).length;
                const allOn = chosen === childKeys.length;
                const partial = chosen > 0 && !allOn;
                const isOpen = expanded.has(m.key);
                return (
                  <div key={m.key} className="border border-[#E5E2D9] rounded-md overflow-hidden">
                    <div className="flex items-center gap-3 p-3 bg-[#FAFAF7]">
                      <button type="button" onClick={() => toggleExpand(m.key)}
                              aria-label={isOpen ? "Collapse module" : "Expand module"}
                              data-testid={`module-expand-${m.key}`}
                              className="text-[#5C5A55] hover:bg-white p-1 rounded">
                        {isOpen ? <CaretDown size={12}/> : <CaretRight size={12}/>}
                      </button>
                      <button type="button" onClick={() => toggleModule(m)}
                              data-testid={`module-toggle-${m.key}`}
                              aria-label={allOn ? "Deselect all in module" : "Select all in module"}
                              className="text-[#2D5A27] hover:opacity-80">
                        {allOn ? <CheckSquare size={16} weight="fill"/> :
                          partial ? <CheckSquare size={16} weight="regular" opacity={0.5}/> :
                          <Square size={16}/>}
                      </button>
                      <button type="button" onClick={() => toggleExpand(m.key)}
                              className="flex-1 text-left">
                        <div className="text-sm font-medium">{m.label}</div>
                        <div className="text-[10px] text-[#8A8780]">
                          {chosen} / {childKeys.length} permission{childKeys.length === 1 ? "" : "s"} · click to {isOpen ? "collapse" : "expand"}
                        </div>
                      </button>
                    </div>
                    {isOpen && (
                      <div className="p-3 grid md:grid-cols-2 gap-2">
                        {m.children.map(c => (
                          <label key={c.key}
                                 className="flex items-start gap-2 text-xs cursor-pointer p-2 rounded hover:bg-[#F7F6F2]">
                            <input type="checkbox"
                                   checked={form.permissions.has(c.key)}
                                   onChange={() => togglePerm(c.key)}
                                   data-testid={`perm-${c.key}`}
                                   className="mt-0.5 accent-[#2D5A27]"/>
                            <div className="min-w-0 flex-1">
                              <div className="text-slate-900">{c.label}</div>
                              <code className="text-[10px] text-[#8A8780]">{c.key}</code>
                            </div>
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        <div className="p-6 border-t border-[#E5E2D9] flex justify-end gap-2 sticky bottom-0 bg-white">
          <button type="button" onClick={onClose}
                  className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
          <button type="submit" disabled={busy}
                  data-testid="role-editor-save"
                  className="h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium">
            {busy ? "Saving…" : isEdit ? "Save changes" : "Create role"}
          </button>
        </div>
      </form>
    </div>
  );
}
