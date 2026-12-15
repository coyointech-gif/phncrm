import React, { useState } from "react";
import { toast } from "sonner";
import { UploadSimple, LinkSimple } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

/** Upload an image or paste an https link. kind=photo (doctor photo) or hero (partner page image). */
export const PhotoPicker = ({ kind = "photo", value, onChange, label = "Your photo", testid = "photo-picker" }) => {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const upload = async (file) => {
    const fd = new FormData(); fd.append("file", file); setBusy(true);
    try { const r = await partnerApi.post(`/service-partners/me/site-image?kind=${kind}`, fd); onChange(r.data.url, true); toast.success(kind === "hero" ? "Image uploaded — press Save to publish it" : "Photo uploaded"); }
    catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  const useUrl = () => { if (!/^https:\/\//.test(url.trim())) return toast.error("Paste a link starting with https://"); onChange(url.trim(), false); setUrl(""); };
  return (
    <div className="space-y-2" data-testid={testid}>
      <div className="text-sm font-semibold">{label}</div>
      <div className="flex items-center gap-3">
        <div className="w-16 h-16 rounded-2xl bg-[#F3F4F6] overflow-hidden shrink-0">{value && <img src={value} alt="" className="w-full h-full object-cover" data-testid={`${testid}-preview`} />}</div>
        <label className="inline-flex items-center gap-1.5 h-10 px-4 rounded-xl border text-sm cursor-pointer hover:border-[#E11D2A]" data-testid={`${testid}-upload`}>
          <UploadSimple size={16} />{busy ? "Uploading…" : "Upload photo"}
          <input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files[0] && upload(e.target.files[0])} data-testid={`${testid}-file`} />
        </label>
      </div>
      <div className="flex gap-2">
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="…or paste a photo link (https://)" className="flex-1 h-10 px-3 rounded-xl border text-sm" data-testid={`${testid}-url`} />
        <button type="button" onClick={useUrl} className="h-10 px-3 rounded-xl border text-sm inline-flex items-center gap-1" data-testid={`${testid}-url-use`}><LinkSimple size={14} />Use link</button>
      </div>
    </div>
  );
};
