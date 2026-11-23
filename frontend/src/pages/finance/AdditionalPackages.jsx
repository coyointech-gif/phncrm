import React from "react";
import { Plus, X, Package } from "@phosphor-icons/react";

const pkgCats = (pkg) => new Set((pkg?.items || []).filter(i => i.kind === "waste" && i.category).map(i => i.category));

// Extra packages on one manual invoice — each with its own waste lines and quota.
export function AdditionalPackages({ value, onChange, packages, wasteTypes }) {
  const set = (i, patch) => onChange(value.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const pick = (i, pid) => {
    const pkg = packages.find(p => p.id === pid);
    const cats = pkgCats(pkg);
    const lines = wasteTypes.filter(w => cats.has(w.category)).map(w => ({ waste_type_id: w.id, quantity_kg: "" }));
    set(i, { package_id: pid, waste_lines: lines });
  };
  const setQty = (i, wid, q) => set(i, {
    waste_lines: value[i].waste_lines.map(l => (l.waste_type_id === wid ? { ...l, quantity_kg: q } : l)),
  });
  return (
    <div className="border border-[#E5E2D9] rounded-md p-4 space-y-3" data-testid="inv-extra-packages">
      <div className="flex items-center justify-between">
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] inline-flex items-center gap-1.5">
          <Package size={13}/>Additional packages
        </div>
        <button type="button" onClick={() => onChange([...value, { package_id: "", waste_lines: [] }])}
                data-testid="inv-add-extra-package"
                className="h-8 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1"><Plus size={10}/>Add another package</button>
      </div>
      {value.length === 0 && <div className="text-xs text-[#8A8780]">Add a second package to bill it on this same invoice.</div>}
      {value.map((p, i) => (
        <div key={i} className="rounded-md border border-[#F0ECE3] bg-[#FBFAF7] p-3 space-y-2" data-testid={`inv-extra-package-${i}`}>
          <div className="flex gap-2">
            <select value={p.package_id} onChange={e => pick(i, e.target.value)} data-testid={`inv-extra-package-select-${i}`}
                    className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white">
              <option value="">— choose package —</option>
              {packages.map(pk => (
                <option key={pk.id} value={pk.id}>{pk.name} · ₹{pk.price}{pk.gst_percent ? ` · ${pk.gst_percent}% ${pk.gst_inclusive === false ? "excl" : "incl"}` : ""}</option>
              ))}
            </select>
            <button type="button" onClick={() => onChange(value.filter((_, j) => j !== i))} data-testid={`inv-extra-package-remove-${i}`}
                    className="h-10 w-10 border border-[#E5E2D9] rounded-md text-[#C25D38] inline-flex items-center justify-center"><X size={14}/></button>
          </div>
          {p.waste_lines.map(l => {
            const wt = wasteTypes.find(w => w.id === l.waste_type_id);
            return (
              <div key={l.waste_type_id} className="flex items-center gap-2">
                <div className="flex-1 h-9 px-3 rounded-md bg-white border border-[#E5E2D9] text-sm flex items-center">{wt?.waste_name}</div>
                <input type="number" min="0" step="0.01" value={l.quantity_kg} placeholder="0"
                       onChange={e => setQty(i, l.waste_type_id, e.target.value)}
                       data-testid={`inv-extra-package-qty-${i}-${l.waste_type_id}`}
                       className="w-24 h-9 px-2 border border-[#E5E2D9] rounded-md text-sm text-right"/>
                <span className="text-xs text-[#8A8780] w-5">kg</span>
              </div>
            );
          })}
          {p.package_id && p.waste_lines.length === 0 && <div className="text-[11px] text-[#8A8780]">This package has no waste items.</div>}
        </div>
      ))}
    </div>
  );
}
