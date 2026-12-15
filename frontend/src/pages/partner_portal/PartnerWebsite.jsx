/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Globe, Palette, LinkSimple, CheckCircle } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { TemplatePicker } from "../../components/site/SiteTemplates";
import { PhotoPicker } from "../../components/site/PhotoPicker";

const inp = "w-full h-10 px-3 rounded-xl border text-sm";

/** /service-partner/website — Rescigo-hosted partner page + own domain connection. */
export default function PartnerWebsite() {
  const [s, setS] = useState(null);
  const [dom, setDom] = useState("");
  const [dns, setDns] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/site").then((r) => { setS({ socials: {}, branding: "co_branded", ...r.data }); setDom(r.data.domain || ""); }).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  if (!s) return <AutoShell title="Website & Domain"><div className="text-sm">Loading…</div></AutoShell>;
  const set = (k, v) => setS({ ...s, [k]: v });
  const save = async () => {
    try { const { features, domain, domain_token, domain_status, domain_verified_at, kind, name, address, phone, logo_url, ...body } = s; body.services = (body.services || []).map((x) => x.trim()).filter(Boolean); const { data } = await partnerApi.put("/service-partners/me/care/site", { ...body, brand_color: body.brand_color || null }); setS({ ...s, ...data }); toast.success("Website saved"); }
    catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const addDomain = async () => { try { const { data } = await partnerApi.post("/service-partners/me/care/site/domain", { domain: dom }); setDns(data); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const verify = async () => { try { const { data } = await partnerApi.post("/service-partners/me/care/site/domain/verify"); data.verified ? toast.success(data.message) : toast.error(data.message); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const prefix = s.kind === "pharmacy" ? "pharmacy" : s.kind === "lab" ? "lab" : s.kind === "doctor" ? "doctor" : "site";
  const url = `${window.location.origin}/${prefix}/${s.slug}`;
  const domOn = s.features?.custom_domain?.on;
  return (
    <AutoShell title="Website & Domain" testid="partner-website">
      <div className="grid xl:grid-cols-2 gap-4">
        <Panel title="Your Rescigo page" icon={Globe}>
          <div className="flex items-center gap-1 text-sm"><span className="text-[#9CA3AF]">/{prefix}/</span><input value={s.slug || ""} onChange={(e) => set("slug", e.target.value)} className="flex-1 h-9 px-2 rounded-lg border" data-testid="site-slug" /></div>
          <input value={s.banner_text || ""} onChange={(e) => set("banner_text", e.target.value)} placeholder="Banner headline" className={`${inp} mt-2`} data-testid="site-banner" />
          <div className="mt-3 space-y-2"><div className="text-sm font-semibold">Page template</div>
            <TemplatePicker value={s.template || 1} onChange={(t) => set("template", t)} testid="site-template" /></div>
          <input value={s.tagline || ""} onChange={(e) => set("tagline", e.target.value)} placeholder="Tagline, e.g. Genuine medicines · Quick service" className={`${inp} mt-2`} data-testid="site-tagline" />
          <input value={(s.services || []).join(", ")} onChange={(e) => set("services", e.target.value.split(",").map((x) => x.trimStart()).slice(0, 12))} placeholder="Highlights, comma separated (e.g. Home Delivery, Health Supplements)" className={`${inp} mt-2`} data-testid="site-services" />
          <div className="mt-3"><PhotoPicker kind="hero" label="Page image" value={s.hero_image_url} testid="site-hero-photo" onChange={(url) => set("hero_image_url", url)} /></div>
          <textarea value={s.about || ""} onChange={(e) => set("about", e.target.value)} rows={4} placeholder={s.kind === "pharmacy" ? "About your pharmacy" : s.kind === "lab" ? "About your lab" : "About your clinic / hospital"} className="w-full mt-2 p-3 rounded-xl border text-sm" data-testid="site-about" />
          <div className="grid grid-cols-2 gap-2 mt-2">
            <input value={s.seo_title || ""} onChange={(e) => set("seo_title", e.target.value)} placeholder="SEO title" className={inp} data-testid="site-seo-title" />
            <input value={s.seo_description || ""} onChange={(e) => set("seo_description", e.target.value)} placeholder="SEO description" className={inp} data-testid="site-seo-desc" />
          </div>
          {["facebook", "instagram", "linkedin", "youtube", "whatsapp", "google_business"].map((k) => (
            <input key={k} value={s.socials?.[k] || ""} onChange={(e) => set("socials", { ...s.socials, [k]: e.target.value })} placeholder={`${k.replace("_", " ")} link`} className={`${inp} mt-2 capitalize`} data-testid={`site-social-${k}`} />
          ))}
        </Panel>
        <div className="space-y-4">
          <Panel title="Branding" icon={Palette}>
            <div className="flex items-center gap-2"><input type="color" value={s.brand_color || "#E11D2A"} onChange={(e) => set("brand_color", e.target.value)} className="w-12 h-10 rounded" data-testid="site-color" /><span className="text-sm">Accent colour</span></div>
            <div className="grid grid-cols-3 gap-2 mt-3">
              {[["rescigo", "Rescigo branding"], ["co_branded", "Co-branded"], ["white_label", "White-label"]].map(([k, l]) => (
                <button key={k} onClick={() => set("branding", k)} disabled={k === "white_label" && !s.features?.white_label?.on} className={`h-10 rounded-xl border text-xs disabled:opacity-40 ${s.branding === k ? "bg-[#14213D] text-white" : ""}`} data-testid={`site-branding-${k}`}>{l}</button>
              ))}
            </div>
            <div className="text-xs text-[#6B7280] mt-2">Co-branded pages show "Powered by Rescigo Health". White-label needs Rescigo to switch it on for you.</div>
            <div className="flex gap-2 mt-3">
              <button onClick={save} className="flex-1 h-11 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="site-save">Save</button>
              <a href={url} target="_blank" rel="noreferrer" className="flex-1 h-11 rounded-xl border inline-flex items-center justify-center text-sm" data-testid="site-open">Open page</a>
            </div>
          </Panel>
          <Panel title="Your own domain" icon={LinkSimple} testid="site-domain">
            {!domOn ? <div className="text-sm text-[#6B7280]" data-testid="domain-off">Custom domains aren't switched on for your account yet. Ask Rescigo to enable them.</div> : <>
              <div className="flex gap-2"><input value={dom} onChange={(e) => setDom(e.target.value)} placeholder="booking.yourclinic.in" className={`${inp} flex-1`} data-testid="domain-input" />
                <button onClick={addDomain} className="px-4 rounded-xl border text-sm" data-testid="domain-add">Connect</button></div>
              {s.domain && <div className="mt-3 text-sm space-y-2" data-testid="domain-steps">
                <div>Status: <b className="capitalize">{String(s.domain_status || "").replace(/_/g, " ")}</b> {s.domain_status === "live" && <CheckCircle size={14} className="inline text-[#16A34A]" />}</div>
                <ol className="list-decimal pl-5 text-xs space-y-1 text-[#374151]">
                  <li>At your domain provider add a <b>TXT</b> record: name <code>_rescigo.{s.domain}</code>, value <code className="break-all">{(dns && dns.txt_value) || s.domain_token}</code></li>
                  <li>Add a <b>CNAME</b> record for <code>{s.domain}</code> pointing to <code>rescigo.in</code></li>
                  <li>Click Verify. Rescigo then connects the domain and switches on SSL (usually within a day).</li>
                </ol>
                <button onClick={verify} className="h-10 px-4 rounded-xl bg-[#14213D] text-white text-sm" data-testid="domain-verify">Verify DNS</button>
              </div>}
            </>}
          </Panel>
        </div>
      </div>
    </AutoShell>
  );
}
