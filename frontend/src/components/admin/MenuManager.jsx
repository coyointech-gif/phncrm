import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { ArrowUp, ArrowDown, Plus, Trash, FloppyDisk, LockKey } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { MENU_ICONS, menuIcon } from "../../lib/menuIcons";

const STATES = [["on", "On"], ["soon", "Coming soon"], ["off", "Off"]];
const PLACES = [["top", "Top menu (service tabs)"], ["bottom", "Bottom menu"]];
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 36) || "menu";

const MenuRow = ({ m, i, n, onChange, onMove, onDelete, place }) => {
  const Icon = menuIcon(m.icon);
  return (
    <div className={`flex flex-wrap items-center gap-2 px-3 py-2 border-b border-[#F0EEE8] last:border-0 ${m.state === "off" ? "opacity-50 bg-[#FAFAF8]" : ""}`} data-testid={`menu-row-${place}-${m.key}`}>
      <div className="flex flex-col">
        <button type="button" disabled={i === 0} onClick={() => onMove(i, -1)} className="disabled:opacity-20" data-testid={`menu-up-${place}-${m.key}`}><ArrowUp size={13}/></button>
        <button type="button" disabled={i === n - 1} onClick={() => onMove(i, 1)} className="disabled:opacity-20" data-testid={`menu-down-${place}-${m.key}`}><ArrowDown size={13}/></button>
      </div>
      <select value={m.icon} onChange={(e) => onChange({ icon: e.target.value })} className="h-8 border border-[#E5E2D9] rounded text-xs px-1" data-testid={`menu-icon-${place}-${m.key}`}>
        {Object.keys(MENU_ICONS).map((k) => <option key={k} value={k}>{k}</option>)}
      </select>
      <Icon size={18} className="text-[#DC2626]"/>
      <input value={m.label} maxLength={20} onChange={(e) => onChange({ label: e.target.value })} data-testid={`menu-label-${place}-${m.key}`}
             className="h-8 w-36 border border-[#E5E2D9] rounded px-2 text-sm"/>
      {m.builtin ? <span className="text-[11px] text-[#8A8780] w-32 truncate">{m.to}</span>
        : <input value={m.to} onChange={(e) => onChange({ to: e.target.value })} placeholder="/me/…" data-testid={`menu-to-${place}-${m.key}`}
                 className="h-8 w-32 border border-[#E5E2D9] rounded px-2 text-xs"/>}
      <div className="flex rounded-md border border-[#E5E2D9] overflow-hidden ml-auto" data-testid={`menu-state-${place}-${m.key}`}>
        {m.protected ? <span className="px-2 h-8 inline-flex items-center gap-1 text-xs text-[#8A8780]"><LockKey size={12}/>Always on</span>
          : STATES.map(([v, l]) => (
            <button key={v} type="button" onClick={() => onChange({ state: v })} data-testid={`menu-state-${place}-${m.key}-${v}`}
                    className={`px-2.5 h-8 text-xs ${m.state === v ? (v === "off" ? "bg-[#5C5A55] text-white" : v === "soon" ? "bg-[#F59E0B] text-white" : "bg-[#2D5A27] text-white") : "bg-white text-[#5C5A55]"}`}>{l}</button>
          ))}
      </div>
      {!m.builtin && <button type="button" onClick={onDelete} className="text-[#B42318]" data-testid={`menu-delete-${place}-${m.key}`}><Trash size={16}/></button>}
      {m.state === "soon" && (
        <input value={m.soon_note || ""} maxLength={200} onChange={(e) => onChange({ soon_note: e.target.value })} placeholder="Coming soon message (optional)"
               data-testid={`menu-note-${place}-${m.key}`} className="basis-full h-8 border border-[#FDE68A] bg-[#FFFBEB] rounded px-2 text-xs"/>
      )}
    </div>
  );
};

/** Customer App CMS: switch top/bottom menus On, Off or Coming soon, reorder, and add new menus. */
export default function MenuManager() {
  const [menus, setMenus] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState({ place: "bottom", label: "", icon: "sparkle", to: "", state: "soon" });
  useEffect(() => { api.get("/crm/cms/customer-app").then((r) => setMenus(r.data.menus)).catch(() => {}); }, []);
  if (!menus) return null;
  const upd = (place, fn) => { setMenus((m) => ({ ...m, [place]: fn(m[place]) })); setDirty(true); };
  const onCount = (place) => menus[place].filter((m) => m.state !== "off").length;
  const save = async () => {
    setBusy(true);
    try { const r = await api.put("/crm/cms/customer-app/menus", menus); setMenus(r.data.menus); setDirty(false); toast.success("Menus saved — customers see them on next app open"); }
    catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const addMenu = () => {
    if (!add.label.trim()) return toast.error("Give the menu a name");
    if (add.state !== "soon" && !/^\/me(\/|$)/.test(add.to.trim())) return toast.error("Add a page link starting with /me, or choose Coming soon");
    let key = slug(add.label);
    const all = [...menus.top, ...menus.bottom].map((m) => m.key);
    while (all.includes(key)) key = `${key}-2`.slice(0, 40);
    upd(add.place, (rows) => [...rows, { key, label: add.label.trim(), icon: add.icon, to: add.to.trim(), state: add.state, soon_note: "", builtin: false }]);
    setAdd((a) => ({ ...a, label: "", to: "", state: "soon" }));
  };
  return (
    <section className="bg-white border border-[#E5E2D9] rounded-md mb-4" data-testid="cms-menu-manager">
      <div className="flex items-center gap-2 px-4 py-3 border-b border-[#E5E2D9]">
        <div className="flex-1">
          <div className="font-heading text-base">App menus</div>
          <div className="text-xs text-[#8A8780]">Turn each menu On, Off or Coming soon (shows a "Soon" badge and a launching-soon page). Up to 5 per menu.</div>
        </div>
        <button type="button" onClick={save} disabled={!dirty || busy} data-testid="menu-save"
                className="h-9 px-4 rounded-md bg-[#DC2626] text-white text-sm font-semibold inline-flex items-center gap-1.5 disabled:opacity-40"><FloppyDisk size={15}/>Save menus</button>
      </div>
      {PLACES.map(([place, title]) => (
        <div key={place} data-testid={`menu-list-${place}`}>
          <div className="px-4 pt-3 pb-1 text-[11px] uppercase tracking-wider text-[#8A8780] flex">
            <span className="flex-1">{title}</span>
            <span className={onCount(place) > 5 ? "text-[#B42318] font-semibold" : ""} data-testid={`menu-count-${place}`}>{onCount(place)} of 5 showing</span>
          </div>
          {menus[place].map((m, i) => (
            <MenuRow key={m.key} m={m} i={i} n={menus[place].length} place={place}
                     onChange={(p) => upd(place, (rows) => rows.map((r) => (r.key === m.key ? { ...r, ...p } : r)))}
                     onMove={(idx, d) => upd(place, (rows) => { const c = [...rows]; [c[idx], c[idx + d]] = [c[idx + d], c[idx]]; return c; })}
                     onDelete={() => upd(place, (rows) => rows.filter((r) => r.key !== m.key))}/>
          ))}
        </div>
      ))}
      <div className="flex flex-wrap items-end gap-2 px-4 py-3 bg-[#F7F6F2] border-t border-[#E5E2D9]" data-testid="menu-add">
        <div className="text-xs font-semibold text-[#1A1A1A] basis-full">Add a new menu (for an upcoming page)</div>
        <select value={add.place} onChange={(e) => setAdd((a) => ({ ...a, place: e.target.value }))} className="h-9 border border-[#E5E2D9] rounded text-sm px-2" data-testid="menu-add-place">
          {PLACES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input value={add.label} maxLength={20} onChange={(e) => setAdd((a) => ({ ...a, label: e.target.value }))} placeholder="Menu name" className="h-9 w-36 border border-[#E5E2D9] rounded px-2 text-sm" data-testid="menu-add-label"/>
        <select value={add.icon} onChange={(e) => setAdd((a) => ({ ...a, icon: e.target.value }))} className="h-9 border border-[#E5E2D9] rounded text-sm px-2" data-testid="menu-add-icon">
          {Object.keys(MENU_ICONS).map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <input value={add.to} onChange={(e) => setAdd((a) => ({ ...a, to: e.target.value }))} placeholder="Page link /me/… (optional while Coming soon)" className="h-9 w-64 border border-[#E5E2D9] rounded px-2 text-sm" data-testid="menu-add-to"/>
        <select value={add.state} onChange={(e) => setAdd((a) => ({ ...a, state: e.target.value }))} className="h-9 border border-[#E5E2D9] rounded text-sm px-2" data-testid="menu-add-state">
          {STATES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" onClick={addMenu} className="h-9 px-3 rounded-md border border-[#DC2626] text-[#DC2626] text-sm font-semibold inline-flex items-center gap-1" data-testid="menu-add-btn"><Plus size={14}/>Add</button>
      </div>
    </section>
  );
}
