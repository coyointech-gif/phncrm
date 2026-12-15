import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Palette, ListBullets, Article, Link as LinkIcon, Desktop, DeviceTablet, DeviceMobile, ArrowUp, ArrowDown, Eye, FloppyDisk, Copy, ShareNetwork, Globe, Plus, Trash, PencilSimple } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { DoctorSite } from "../../components/doctor/DoctorSite";
import { TemplatePicker } from "../../components/site/SiteTemplates";
import { PhotoPicker } from "../../components/site/PhotoPicker";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const PRESET_LABEL = { professional_blue: "Professional Blue", medical_green: "Medical Green", premium_violet: "Premium Violet", rescigo_classic: "Rescigo Classic" };
const SEC_LABEL = { hero: "Hero & booking", highlights: "Highlights strip", about: "About doctor", specialities: "Specialities & services", qualifications: "Qualifications & experience",
  clinic: "Clinic details", timings: "Clinic timings", articles: "Health articles", socials: "Social links" };
const COLOR_LABEL = { primary: "Primary", secondary: "Secondary", button: "Button", background: "Background", text: "Text", header: "Header" };
const DEVICES = [["desktop", Desktop, 1200], ["tablet", DeviceTablet, 768], ["mobile", DeviceMobile, 390]];
const TABS = [["theme", "Theme & Appearance", Palette], ["sections", "Display Sections", ListBullets], ["articles", "Health Articles", Article], ["url", "URL & Booking", LinkIcon]];
const inp = "w-full h-10 px-3 rounded-xl border border-[#E5E7EB] text-sm";

const Preview = ({ data, device, setDevice }) => {
  const [, , W] = DEVICES.find((x) => x[0] === device);
  const scale = Math.min(1, 520 / W);
  return (
    <Panel title="Live Preview" icon={Eye} testid="ws-preview" extra={<div className="flex gap-1">{DEVICES.map(([k, I]) => (
      <button key={k} type="button" onClick={() => setDevice(k)} className={`w-9 h-9 rounded-lg grid place-items-center border ${device === k ? "border-[#E11D2A] text-[#E11D2A] bg-[#FEF2F2]" : ""}`} aria-label={k} data-testid={`ws-device-${k}`}><I size={18} /></button>))}</div>}>
      <div className="px-4 pb-4">
        <div className="border rounded-xl overflow-hidden bg-[#F3F4F6] mx-auto" style={{ width: W * scale, height: 640 }}>
          <div style={{ width: W, height: 640 / scale, transform: `scale(${scale})`, transformOrigin: "top left", overflowY: "auto" }} data-testid="ws-preview-frame">
            {data ? <DoctorSite d={data} /> : <div className="p-6 text-sm">Loading…</div>}
          </div>
        </div>
      </div>
    </Panel>
  );
};

const Articles = ({ onChanged }) => {
  const [list, setList] = useState([]);
  const [ed, setEd] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/articles").then((r) => { setList(r.data.articles); onChanged && onChanged(); }).catch(() => {});
  useEffect(() => { partnerApi.get("/service-partners/me/care/articles").then((r) => setList(r.data.articles)).catch(() => {}); }, []);
  const save = async () => {
    const body = { ...ed, tags: (ed.tagsText || "").split(",").map((t) => t.trim()).filter(Boolean) };
    delete body.tagsText;
    try { ed.id ? await partnerApi.put(`/service-partners/me/care/articles/${ed.id}`, body) : await partnerApi.post("/service-partners/me/care/articles", body);
      toast.success(body.status === "published" ? "Article published on your website" : "Draft saved"); setEd(null); load(); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const del = async (a) => { if (!window.confirm(`Delete "${a.title}"?`)) return; try { await partnerApi.delete(`/service-partners/me/care/articles/${a.id}`); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  if (ed) return (
    <div className="space-y-2" data-testid="ws-article-editor">
      <input value={ed.title} onChange={(e) => setEd({ ...ed, title: e.target.value })} placeholder="Title" className={inp} data-testid="ws-art-title" />
      <input value={ed.summary || ""} onChange={(e) => setEd({ ...ed, summary: e.target.value })} placeholder="One-line summary" className={inp} data-testid="ws-art-summary" />
      <textarea value={ed.body} onChange={(e) => setEd({ ...ed, body: e.target.value })} rows={9} placeholder="Write your article (at least 20 characters)…" className="w-full p-3 rounded-xl border text-sm" data-testid="ws-art-body" />
      <input value={ed.tagsText || ""} onChange={(e) => setEd({ ...ed, tagsText: e.target.value })} placeholder="Tags (comma separated)" className={inp} data-testid="ws-art-tags" />
      <div className="flex gap-2 justify-end">
        <button type="button" onClick={() => setEd(null)} className="h-10 px-4 rounded-xl border" data-testid="ws-art-cancel">Cancel</button>
        <button type="button" onClick={() => { ed.status = "draft"; save(); }} className="h-10 px-4 rounded-xl border font-semibold" data-testid="ws-art-draft">Save draft</button>
        <button type="button" onClick={() => { ed.status = "published"; save(); }} className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="ws-art-publish">Publish</button>
      </div>
    </div>
  );
  return (
    <div className="space-y-2" data-testid="ws-articles">
      <button type="button" onClick={() => setEd({ title: "", summary: "", body: "", tagsText: "", status: "draft" })} className="h-10 px-4 rounded-xl bg-[#0B2B66] text-white text-sm font-semibold inline-flex items-center gap-1" data-testid="ws-art-new"><Plus size={15} />New article</button>
      {list.map((a) => (
        <div key={a.id} className="flex items-center gap-2 border rounded-xl p-3" data-testid={`ws-art-${a.id}`}>
          <div className="flex-1 min-w-0"><div className="font-semibold truncate">{a.title}</div><div className="text-xs text-[#6B7280]">{a.status === "published" ? "Published" : "Draft"} · {new Date(a.updated_at).toLocaleDateString("en-IN")}</div></div>
          <button type="button" onClick={() => setEd({ ...a, tagsText: (a.tags || []).join(", ") })} aria-label="Edit" data-testid={`ws-art-edit-${a.id}`}><PencilSimple size={17} /></button>
          <button type="button" onClick={() => del(a)} aria-label="Delete" data-testid={`ws-art-del-${a.id}`}><Trash size={17} className="text-[#DC2626]" /></button>
        </div>))}
      {!list.length && <div className="text-sm text-[#9CA3AF]" data-testid="ws-art-empty">No articles yet. Short, practical health tips help patients trust you.</div>}
    </div>
  );
};

export default function DoctorWebsite() {
  const [cfg, setCfg] = useState(null);
  const [w, setW] = useState(null);
  const [base, setBase] = useState(null);
  const [tab, setTab] = useState("theme");
  const [device, setDevice] = useState("desktop");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const load = () => Promise.all([partnerApi.get("/service-partners/me/care/website"), partnerApi.get("/service-partners/me/care/website/preview")])
    .then(([a, b]) => { setCfg(a.data); setW({ ...a.data.website, servicesText: (a.data.website.services || []).join(", ") }); setBase(b.data); })
    .catch((e) => setErr(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  const preview = useMemo(() => base && w && { ...base, website: { ...w, services: (w.servicesText || "").split(",").map((s) => s.trim()).filter(Boolean) } }, [base, w]);
  if (err) return <AutoShell title="My Public Website" testid="doctor-website"><div className="bg-white rounded-2xl border p-8 text-sm text-[#6B7280]" data-testid="ws-error">{err}</div></AutoShell>;
  if (!w) return <AutoShell title="My Public Website" testid="doctor-website"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  const url = `${window.location.origin}/doctor/${cfg.slug}`;
  const setColor = (k, v) => setW({ ...w, theme: "custom", colors: { ...w.colors, [k]: v } });
  const move = (i, dir) => { const s = [...w.sections]; const j = i + dir; if (j < 0 || j >= s.length) return; [s[i], s[j]] = [s[j], s[i]]; setW({ ...w, sections: s }); };
  const save = async (published = w.published) => {
    setBusy(true);
    try {
      const { servicesText, ...rest } = w;
      const { data } = await partnerApi.put("/service-partners/me/care/website", { ...rest, published, services: (servicesText || "").split(",").map((s) => s.trim()).filter(Boolean) });
      setCfg(data); setW({ ...data.website, servicesText: (data.website.services || []).join(", ") });
      toast.success(published ? "Website published — changes are live" : "Website hidden from the public"); load();
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  const share = async () => { try { if (navigator.share) await navigator.share({ title: base?.name, url }); else { await navigator.clipboard.writeText(url); toast.success("Link copied"); } } catch { /* cancelled */ } };
  return (
    <AutoShell title="My Public Website" subtitle="Build, customise and publish your own Rescigo-powered doctor website." testid="doctor-website"
      right={<div className="flex items-center gap-2"><span className={`px-3 py-1.5 rounded-full text-xs font-bold ${w.published ? "bg-[#DCFCE7] text-[#15803D]" : "bg-[#F3F4F6] text-[#6B7280]"}`} data-testid="ws-status">{w.published ? "Website: Published" : "Website: Hidden"}</span>
        <a href={url} target="_blank" rel="noreferrer" className="h-9 px-3 rounded-lg border text-sm font-semibold inline-flex items-center gap-1" data-testid="ws-view-live"><Globe size={15} />View live site</a></div>}>
      <div className="flex flex-wrap gap-2 mb-4">{TABS.map(([k, l, I]) => (
        <button key={k} type="button" onClick={() => setTab(k)} className={`h-11 px-4 rounded-xl border text-sm font-semibold inline-flex items-center gap-2 transition-colors ${tab === k ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-white"}`} data-testid={`ws-tab-${k}`}><I size={17} />{l}</button>))}</div>
      <div className="grid xl:grid-cols-[minmax(0,1fr)_560px] gap-4">
        <div className="space-y-4">
          {tab === "theme" && <Panel title="Theme & Appearance" icon={Palette} testid="ws-theme">
            <div className="px-5 pb-5 space-y-4">
              <div className="space-y-2"><div className="text-sm font-semibold">Page template</div>
                <TemplatePicker value={w.template || 0} onChange={(t) => setW({ ...w, template: t })} testid="ws-template" />
                <p className="text-xs text-[#6B7280]">Your name, qualifications, specialty, services and photo fill in automatically. Pick "Classic" by choosing a colour theme below without a template.</p>
                {w.template ? <button type="button" onClick={() => setW({ ...w, template: null })} className="text-xs text-[#2563EB] underline" data-testid="ws-template-classic">Use the classic layout instead</button> : null}
              </div>
              <PhotoPicker kind="photo" value={base?.photo_url} testid="ws-photo"
                onChange={async (url, uploaded) => { try { if (!uploaded) await partnerApi.put("/service-partners/me/care/website/photo", { photo_url: url }); setBase({ ...base, photo_url: url }); if (!uploaded) toast.success("Photo saved"); } catch (e) { toast.error(fmtPartnerErr(e)); } }} />
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">{Object.entries(cfg.presets).map(([k, c]) => (
                <button key={k} type="button" onClick={() => setW({ ...w, theme: k, colors: c })} className={`rounded-xl border-2 p-2 text-left transition-colors ${w.theme === k ? "border-[#2563EB]" : "border-[#E5E7EB]"}`} data-testid={`ws-preset-${k}`}>
                  <div className="h-10 rounded-lg mb-1.5 flex overflow-hidden"><div className="flex-1" style={{ background: c.primary }} /><div className="w-1/4" style={{ background: c.button }} /><div className="w-1/4" style={{ background: c.background }} /></div>
                  <div className="text-xs font-semibold">{PRESET_LABEL[k]}</div></button>))}</div>
              <div className="text-sm font-semibold">Custom colours {w.theme === "custom" && <span className="text-xs text-[#2563EB]">(custom)</span>}</div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">{Object.keys(COLOR_LABEL).map((k) => (
                <label key={k} className="text-xs text-[#6B7280]">{COLOR_LABEL[k]}<div className="mt-1 flex items-center gap-2 border rounded-xl px-2 h-10">
                  <input type="color" value={w.colors[k]} onChange={(e) => setColor(k, e.target.value)} className="w-7 h-7 rounded" data-testid={`ws-color-${k}`} />
                  <span className="font-mono text-[#111827] text-xs uppercase">{w.colors[k]}</span></div></label>))}</div>
              <label className="block text-xs text-[#6B7280]">Tagline under your name<input value={w.tagline || ""} onChange={(e) => setW({ ...w, tagline: e.target.value })} placeholder="Comprehensive care for chronic disease and preventive health" className={`${inp} mt-1`} data-testid="ws-tagline" /></label>
            </div>
          </Panel>}
          {tab === "sections" && <Panel title="Section visibility & order" icon={ListBullets} testid="ws-sections">
            <div className="px-5 pb-5 space-y-2">
              {w.sections.map((s, i) => (
                <div key={s.key} className="flex items-center gap-2 border rounded-xl px-3 h-12" data-testid={`ws-sec-${s.key}`}>
                  <div className="flex flex-col"><button type="button" onClick={() => move(i, -1)} disabled={!i} className="disabled:opacity-30" aria-label="Move up" data-testid={`ws-sec-up-${s.key}`}><ArrowUp size={13} /></button>
                    <button type="button" onClick={() => move(i, 1)} disabled={i === w.sections.length - 1} className="disabled:opacity-30" aria-label="Move down" data-testid={`ws-sec-down-${s.key}`}><ArrowDown size={13} /></button></div>
                  <span className="flex-1 text-sm font-medium">{SEC_LABEL[s.key]}</span>
                  <button type="button" role="switch" aria-checked={s.visible} onClick={() => setW({ ...w, sections: w.sections.map((x) => (x.key === s.key ? { ...x, visible: !x.visible } : x)) })}
                    className={`w-11 h-6 rounded-full relative transition-colors ${s.visible ? "bg-[#16A34A]" : "bg-[#D1D5DB]"}`} data-testid={`ws-sec-toggle-${s.key}`}><span className={`absolute left-0 top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${s.visible ? "translate-x-5" : "translate-x-0.5"}`} /></button>
                </div>))}
              <label className="block text-xs text-[#6B7280] pt-2">Services / conditions treated (comma separated)<input value={w.servicesText || ""} onChange={(e) => setW({ ...w, servicesText: e.target.value })} placeholder="Diabetes care, Hypertension, Lifestyle medicine" className={`${inp} mt-1`} data-testid="ws-services" /></label>
            </div>
          </Panel>}
          {tab === "articles" && <Panel title="Health articles" icon={Article} testid="ws-articles-panel"><div className="px-5 pb-5"><Articles onChanged={() => partnerApi.get("/service-partners/me/care/website/preview").then((r) => setBase(r.data)).catch(() => {})} /></div></Panel>}
          {tab === "url" && <Panel title="URL & booking" icon={LinkIcon} testid="ws-url">
            <div className="px-5 pb-5 space-y-3 text-sm">
              <div className="flex items-center gap-2 border rounded-xl px-3 h-11"><span className="flex-1 truncate font-mono" data-testid="ws-url-value">{url}</span>
                <button type="button" onClick={() => { navigator.clipboard.writeText(url); toast.success("Link copied"); }} aria-label="Copy link" data-testid="ws-copy"><Copy size={17} /></button>
                <button type="button" onClick={share} aria-label="Share" data-testid="ws-share"><ShareNetwork size={17} /></button></div>
              <div className="text-[#4B5563]">Fees, consultation modes and profile link come from <a href="/service-partner/care/profile" className="text-[#E11D2A] font-semibold">My Practice</a>; clinic timings come from <a href="/service-partner/care/schedule" className="text-[#E11D2A] font-semibold">My Schedule</a>. Connect your own domain (e.g. drname.in) in <a href="/service-partner/website" className="text-[#E11D2A] font-semibold">Website & Domain</a>.</div>
              <div className="grid grid-cols-3 gap-2">{[["Clinic OP", base?.fees?.clinic], ["Video", base?.fees?.video], ["Home", base?.fees?.home]].map(([l, f]) => <div key={l} className="rounded-xl bg-[#F9FAFB] p-3"><div className="text-xs text-[#6B7280]">{l}</div><div className="font-bold">{f ? `₹${f}` : "Not offered"}</div></div>)}</div>
            </div>
          </Panel>}
          <Panel title="Website status & actions" icon={Globe} testid="ws-actions">
            <div className="px-5 pb-5 space-y-3 text-sm">
              <div className="flex justify-between"><span>Website status</span>
                <button type="button" role="switch" aria-checked={w.published} onClick={() => setW({ ...w, published: !w.published })} className={`w-11 h-6 rounded-full relative transition-colors ${w.published ? "bg-[#16A34A]" : "bg-[#D1D5DB]"}`} data-testid="ws-publish-toggle"><span className={`absolute left-0 top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${w.published ? "translate-x-5" : "translate-x-0.5"}`} /></button></div>
              <div className="flex justify-between"><span>Last updated</span><b data-testid="ws-updated">{cfg.updated_at ? new Date(cfg.updated_at).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "Never"}</b></div>
              <div className="flex justify-between"><span>Verification</span><b className={cfg.verified ? "text-[#15803D]" : "text-[#B45309]"}>{cfg.verified ? "Verified & approved" : "Pending verification"}</b></div>
              <div className="flex gap-2 pt-1">
                <a href={url} target="_blank" rel="noreferrer" className="h-11 px-4 rounded-xl border font-semibold inline-flex items-center gap-1" data-testid="ws-open"><Eye size={16} />Open</a>
                <button type="button" disabled={busy} onClick={() => save()} className="flex-1 h-11 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center justify-center gap-1 disabled:opacity-50" data-testid="ws-save"><FloppyDisk size={16} />{busy ? "Saving…" : w.published ? "Save & publish" : "Save (hidden)"}</button>
              </div>
            </div>
          </Panel>
        </div>
        <Preview data={preview} device={device} setDevice={setDevice} />
      </div>
    </AutoShell>
  );
}
