import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { CaretDown, Check, MagnifyingGlass, X } from "@phosphor-icons/react";

const flatten = (children, out = []) => {
  React.Children.forEach(children, (c) => {
    if (!c) return;
    if (c.type === React.Fragment) flatten(c.props.children, out);
    else if (c.type === "option") {
      const label = Array.isArray(c.props.children) ? c.props.children.join("") : c.props.children;
      out.push({ value: String(c.props.value ?? label ?? ""), label: String(label ?? ""), disabled: !!c.props.disabled });
    }
  });
  return out;
};

/**
 * Customer-app drop-in for native <select>: same value / onChange(e) / <option> children API,
 * but opens a white bottom sheet (native Android pickers render dark and off-theme).
 */
export function SheetSelect({ value, onChange, children, className = "", disabled, placeholder = "Select", title, "data-testid": testid, required, name, style }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const opts = useMemo(() => flatten(children), [children]);
  const cur = opts.find((o) => o.value === String(value ?? ""));
  const isPlaceholder = !cur || cur.value === "";
  const list = q ? opts.filter((o) => o.label.toLowerCase().includes(q.toLowerCase())) : opts;
  useEffect(() => {
    if (!open) return undefined;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [open]);
  const pick = (o) => {
    if (o.disabled) return;
    onChange?.({ target: { value: o.value, name }, currentTarget: { value: o.value, name } });
    setOpen(false); setQ("");
  };
  return (
    <>
      <button type="button" disabled={disabled} onClick={() => setOpen(true)} data-testid={testid} style={style}
              aria-haspopup="listbox" aria-required={required || undefined}
              className={`${className} flex items-center justify-between gap-2 text-left`}>
        <span className={`truncate ${isPlaceholder ? "text-[#9CA3AF]" : ""}`}>{cur ? cur.label : placeholder}</span>
        <CaretDown size={14} className="shrink-0 text-[#6B7280]" />
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-[10050] flex items-end sm:items-center justify-center" data-testid={testid ? `${testid}-sheet` : undefined}>
          <div className="absolute inset-0 bg-black/40 animate-in fade-in" onClick={() => setOpen(false)} />
          <div className="relative w-full sm:max-w-md max-h-[78vh] flex flex-col bg-white rounded-t-3xl sm:rounded-3xl shadow-2xl animate-in slide-in-from-bottom duration-200 font-body">
            <div className="mx-auto mt-2 h-1.5 w-10 rounded-full bg-[#E5E7EB] sm:hidden" />
            <div className="flex items-center justify-between px-5 pt-3 pb-2">
              <div className="text-[15px] font-semibold text-[#111827]">{title || placeholder}</div>
              <button type="button" onClick={() => setOpen(false)} className="p-1.5 rounded-full bg-[#F3F4F6]" aria-label="Close" data-testid={testid ? `${testid}-close` : undefined}><X size={16} /></button>
            </div>
            {opts.length > 8 && (
              <div className="px-5 pb-2">
                <div className="flex items-center gap-2 h-10 px-3 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB]">
                  <MagnifyingGlass size={16} className="text-[#9CA3AF]" />
                  <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" className="flex-1 bg-transparent outline-none text-[14px]" data-testid={testid ? `${testid}-search` : undefined} />
                </div>
              </div>
            )}
            <div className="overflow-y-auto px-2 pb-[max(env(safe-area-inset-bottom),12px)]" role="listbox">
              {list.map((o) => {
                const sel = o.value === String(value ?? "");
                return (
                  <button type="button" key={o.value || "_empty"} onClick={() => pick(o)} disabled={o.disabled} role="option" aria-selected={sel}
                          data-testid={testid ? `${testid}-opt-${o.value || "none"}` : undefined}
                          className={`w-full flex items-center justify-between gap-3 px-3 py-3.5 rounded-xl text-left text-[15px] transition-colors ${sel ? "bg-[#FEF2F2] text-[#B91C1C] font-semibold" : "text-[#111827] hover:bg-[#F9FAFB]"} ${o.disabled ? "opacity-40" : ""} ${o.value === "" ? "text-[#9CA3AF]" : ""}`}>
                    <span>{o.label}</span>
                    {sel && <Check size={18} weight="bold" className="shrink-0 text-[#DC2626]" />}
                  </button>
                );
              })}
              {list.length === 0 && <div className="px-3 py-6 text-center text-sm text-[#9CA3AF]">No matches</div>}
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
