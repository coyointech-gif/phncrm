import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ArrowUp, ArrowDown, Trash, Plus, UploadSimple, Image as ImageIcon, FloppyDisk, Eye, EyeSlash } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";

const BUILT_IN = ["home_banner", "hero_health", "hero_hygiene", "hero_rentals", "hero_store", "hero_pharmacy", "banner_refill", "banner_essentials", "bags_hero", "care_family"];
const LINKS = [
  ["/me/health", "Health Services"], ["/me/hygiene", "Hygiene Services"], ["/me/rentals", "Rentals"], ["/me/care-store", "Care Store"],
  ["/me/pharmacy", "Pharmacy"], ["/me/care", "Daily Care"], ["/me/hygiene/bags", "Buy Biohazard Bags"], ["/me/health/labs", "Diagnostic Labs"],
  ["/me/health/doctors", "Doctors"], ["/me/health/ambulance", "Ambulance"], ["/me/affiliate", "Rewards"], ["/me/wallet", "Wallet"],
];
import { bannerImg } from "../../pages/me/hub/HubUI";
const blank = () => ({ id: null, title: "New banner", highlight: "", subtitle: "", image_url: "/app-art/home_banner.webp", link: "/me/health", enabled: true });

function BannerRow({ b, i, n, onChange, onMove, onDelete }) {
  const file = useRef(null);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState(false);
  const set = (k, v) => onChange({ ...b, [k]: v });
  const [custom, setCustom] = useState(() => !LINKS.some(([v]) => v === b.link));
  const upload = async (f) => {
    if (!f) return;
    if (f.size > 5 * 1024 * 1024) return toast.error("Picture must be under 5 MB");
    setBusy(true);
    try {
      const fd = new FormData(); fd.append("file", f);
      const r = await api.post("/crm/cms/home-banners/image", fd, { headers: { "Content-Type": "multipart/form-data" } });
      set("image_url", r.data.url); toast.success("Picture uploaded");
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className={`rounded-md border p-3 ${b.enabled ? "border-[#E5E2D9] bg-white" : "border-dashed border-[#D9D5C6] bg-[#FAFAF7] opacity-80"}`} data-testid={`banner-row-${i}`}>
      <div className="flex gap-3">
        <div className="w-28 shrink-0">
          <div className="h-20 rounded bg-gradient-to-br from-white to-[#FDE8EB] border border-[#F3E1E3] flex items-center justify-center overflow-hidden">
            {b.image_url ? <img src={bannerImg(b.image_url)} alt="" className="max-h-full max-w-full object-contain" data-testid={`banner-img-${i}`}/> : <ImageIcon size={26} className="text-[#C9C4B8]"/>}
          </div>
          <div className="mt-1.5 flex gap-1">
            <button type="button" onClick={() => file.current?.click()} disabled={busy} data-testid={`banner-upload-${i}`}
                    className="flex-1 h-7 rounded border border-[#E5E2D9] text-[10px] inline-flex items-center justify-center gap-1"><UploadSimple size={11}/>{busy ? "…" : "Upload"}</button>
            <button type="button" onClick={() => setPick((p) => !p)} data-testid={`banner-pick-${i}`}
                    className="flex-1 h-7 rounded border border-[#E5E2D9] text-[10px]">Built-in</button>
          </div>
          <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" className="hidden" data-testid={`banner-file-${i}`}
                 onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }}/>
        </div>
        <div className="flex-1 grid grid-cols-2 gap-2 text-sm">
          <label className="col-span-2 text-[11px] text-[#5C5A55]">Title (use Enter for a 2nd line)
            <textarea rows={2} value={b.title} onChange={(e) => set("title", e.target.value)} data-testid={`banner-title-${i}`}
                      className="mt-0.5 w-full rounded border border-[#E5E2D9] px-2 py-1 text-sm resize-none"/></label>
          <label className="text-[11px] text-[#5C5A55]">Red highlight line
            <input value={b.highlight} onChange={(e) => set("highlight", e.target.value)} data-testid={`banner-highlight-${i}`}
                   className="mt-0.5 w-full h-8 rounded border border-[#E5E2D9] px-2 text-sm"/></label>
          <label className="text-[11px] text-[#5C5A55]">Small text
            <input value={b.subtitle} onChange={(e) => set("subtitle", e.target.value)} data-testid={`banner-subtitle-${i}`}
                   className="mt-0.5 w-full h-8 rounded border border-[#E5E2D9] px-2 text-sm"/></label>
          <label className="text-[11px] text-[#5C5A55]">Opens
            <select value={custom ? "custom" : b.link} data-testid={`banner-link-${i}`}
                    onChange={(e) => { const c = e.target.value === "custom"; setCustom(c); set("link", c ? "" : e.target.value); }}
                    className="mt-0.5 w-full h-8 rounded border border-[#E5E2D9] px-2 text-sm bg-white">
              {LINKS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              <option value="custom">Other page or web link…</option>
            </select></label>
          {custom && (
            <label className="text-[11px] text-[#5C5A55]">Link (/me/… or https://…)
              <input value={b.link} onChange={(e) => set("link", e.target.value)} data-testid={`banner-link-custom-${i}`}
                     className="mt-0.5 w-full h-8 rounded border border-[#E5E2D9] px-2 text-sm"/></label>
          )}
        </div>
        <div className="flex flex-col gap-1">
          <button type="button" onClick={() => set("enabled", !b.enabled)} title={b.enabled ? "Hide" : "Show"} data-testid={`banner-toggle-${i}`}
                  className="w-8 h-8 rounded border border-[#E5E2D9] flex items-center justify-center">{b.enabled ? <Eye size={14}/> : <EyeSlash size={14}/>}</button>
          <button type="button" onClick={() => onMove(i, i - 1)} disabled={i === 0} data-testid={`banner-up-${i}`} className="w-8 h-8 rounded border border-[#E5E2D9] flex items-center justify-center disabled:opacity-30"><ArrowUp size={14}/></button>
          <button type="button" onClick={() => onMove(i, i + 1)} disabled={i === n - 1} data-testid={`banner-down-${i}`} className="w-8 h-8 rounded border border-[#E5E2D9] flex items-center justify-center disabled:opacity-30"><ArrowDown size={14}/></button>
          <button type="button" onClick={onDelete} data-testid={`banner-delete-${i}`} className="w-8 h-8 rounded border border-[#F4C7B9] text-[#B42318] flex items-center justify-center"><Trash size={14}/></button>
        </div>
      </div>
      {pick && (
        <div className="mt-2 grid grid-cols-5 gap-1.5" data-testid={`banner-builtins-${i}`}>
          {BUILT_IN.map((n) => (
            <button key={n} type="button" onClick={() => { set("image_url", `/app-art/${n}.webp`); setPick(false); }} data-testid={`banner-builtin-${i}-${n}`}
                    className={`h-14 rounded border ${b.image_url === `/app-art/${n}.webp` ? "border-[#DC2626]" : "border-[#E5E2D9]"} bg-[#FFF7F7] flex items-center justify-center`}>
              <img src={`/app-art/${n}.webp`} alt="" className="max-h-12 max-w-full object-contain"/></button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Customer App CMS → Home banner slides (text, picture, link, order, show/hide). */
export default function HomeBannerManager() {
  const [rows, setRows] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.get("/crm/cms/home-banners").then((r) => setRows(r.data.banners)).catch((e) => { toast.error(formatApiError(e)); setRows([]); }); }, []);
  const upd = (fn) => { setRows(fn); setDirty(true); };
  const move = (a, b) => upd((r) => { const x = [...r]; [x[a], x[b]] = [x[b], x[a]]; return x; });
  const save = async () => {
    if (rows.some((b) => !b.title.trim())) return toast.error("Every banner needs a title");
    setSaving(true);
    try { const r = await api.put("/crm/cms/home-banners", { banners: rows }); setRows(r.data.banners); setDirty(false); toast.success("Home banners saved"); }
    catch (e) {
      const d = e?.response?.data?.detail;
      if (Array.isArray(d) && d[0]) {
        const slide = d[0].loc?.find((x) => typeof x === "number");
        toast.error(`${slide != null ? `Slide ${slide + 1}: ` : ""}${String(d[0].msg || "").replace(/^Value error,\s*/i, "")}`);
      } else toast.error(formatApiError(e));
    }
    setSaving(false);
  };
  return (
    <section className="mb-5 rounded-md border border-[#E5E2D9] bg-white p-4" data-testid="home-banner-manager">
      <div className="flex items-center gap-2 mb-3">
        <div className="flex-1">
          <div className="font-heading text-base">Home banner slides</div>
          <div className="text-[11px] text-[#5C5A55]">The sliding banners at the top of the customer Home screen. Up to 8; hidden ones are skipped. Saved separately with “Save banners”.</div>
        </div>
        <button type="button" onClick={() => upd((r) => [...r, blank()])} disabled={!rows || rows.length >= 8} data-testid="banner-add"
                className="h-9 px-3 rounded border border-[#E5E2D9] text-sm inline-flex items-center gap-1 disabled:opacity-40"><Plus size={14}/>Add slide</button>
        <button type="button" onClick={save} disabled={!dirty || saving} data-testid="banner-save"
                className="h-9 px-4 rounded bg-[#DC2626] text-white text-sm inline-flex items-center gap-1.5 disabled:opacity-40"><FloppyDisk size={14}/>{saving ? "Saving…" : "Save banners"}</button>
      </div>
      {rows === null ? <div className="text-sm text-[#8A8780]">Loading…</div> : (
        <div className="space-y-2">
          {rows.length === 0 && <div className="text-sm text-[#8A8780]" data-testid="banner-empty">No banners — the Home screen hides the banner area.</div>}
          {rows.map((b, i) => (
            <BannerRow key={b.id || `new-${i}`} b={b} i={i} n={rows.length}
                       onChange={(nb) => upd((r) => r.map((x, k) => (k === i ? nb : x)))} onMove={move}
                       onDelete={() => upd((r) => r.filter((_, k) => k !== i))}/>
          ))}
        </div>
      )}
    </section>
  );
}
