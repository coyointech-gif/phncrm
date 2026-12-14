import React, { useState } from "react";
import { toast } from "sonner";
import { UploadSimple, Sparkle, FileText, Eye } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

export const LAB_KEYS = [["fbs", "Fasting sugar", "mg/dL"], ["ppbs", "Post-meal sugar", "mg/dL"], ["rbs", "Random sugar", "mg/dL"], ["hba1c", "HbA1c", "%"],
  ["total_chol", "Total cholesterol", "mg/dL"], ["ldl", "LDL", "mg/dL"], ["hdl", "HDL", "mg/dL"], ["tg", "Triglycerides", "mg/dL"]];

const openBlob = async (url) => {
  try { const { data } = await partnerApi.get(url, { responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); } catch { toast.error("Couldn't open the report"); }
};

export const LabReportPanel = ({ booking, onChanged }) => {
  const [file, setFile] = useState(null);
  const [vals, setVals] = useState({});
  const [notes, setNotes] = useState("");
  const [ai, setAi] = useState(false);
  const [busy, setBusy] = useState("");
  const pick = (f) => {
    if (!f) return;
    if (f.size > 10 * 1024 * 1024) return toast.error("Report must be under 10 MB");
    setFile(f); setVals({}); setAi(false);
  };
  const read = async () => {
    setBusy("ai");
    try {
      const fd = new FormData(); fd.append("file", file);
      const { data } = await partnerApi.post("/service-partners/me/lab-reports/extract", fd, { timeout: 90000 });
      setVals(Object.fromEntries(Object.entries(data.values).map(([k, v]) => [k, String(v)]))); setAi(true);
      toast.success(Object.keys(data.values).length ? "Values read — please check them before uploading" : "No sugar or cholesterol values found — enter them by hand");
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(""); }
  };
  const upload = async () => {
    setBusy("up");
    try {
      const fd = new FormData(); fd.append("file", file); fd.append("notes", notes); fd.append("ai_read", ai ? "true" : "false");
      fd.append("values", JSON.stringify(Object.fromEntries(Object.entries(vals).filter(([, v]) => v !== ""))));
      await partnerApi.post(`/service-partners/me/lab-bookings/${booking.id}/report`, fd, { timeout: 90000 });
      toast.success("Report uploaded — the patient has been notified");
      setFile(null); setVals({}); setNotes(""); onChanged();
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(""); }
  };
  return (
    <div className="mt-4 space-y-3" data-testid="lab-report-panel">
      <div className="text-[10px] uppercase tracking-[0.15em] text-[#8A8780]">Upload report (PDF / image) — sent to the patient with your logo and Rescigo Health branding</div>
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex items-center gap-1.5 h-9 px-3 rounded bg-[#0B2B66] text-white text-xs cursor-pointer hover:bg-[#1A4080]">
          <UploadSimple size={12} /> {file ? "Change file" : "Choose file…"}
          <input type="file" accept="application/pdf,image/png,image/jpeg,image/webp" hidden data-testid="lab-report-upload" onChange={(e) => pick(e.target.files?.[0])} />
        </label>
        {file && <span className="text-xs text-[#4B5563]" data-testid="lab-report-file">{file.name}</span>}
        {file && <button type="button" onClick={read} disabled={!!busy} className="h-9 px-3 rounded border border-[#E11D2A] text-[#E11D2A] text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50" data-testid="lab-report-ai">
          <Sparkle size={13} />{busy === "ai" ? "Reading report…" : "Read values with AI"}</button>}
      </div>
      {file && <>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2" data-testid="lab-report-values">
          {LAB_KEYS.map(([k, l, u]) => (
            <label key={k} className="text-[11px] text-[#6B7280]">{l} <span className="text-[#9CA3AF]">({u})</span>
              <input type="number" step="0.1" value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} className="mt-0.5 w-full h-9 px-2 rounded border border-[#E5E7EB] text-sm text-[#111827]" data-testid={`lab-val-${k}`} /></label>))}
        </div>
        <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notes for the patient (optional)" className="w-full h-9 px-2 rounded border border-[#E5E7EB] text-sm" data-testid="lab-report-notes" />
        <button type="button" onClick={upload} disabled={!!busy} className="h-10 px-5 rounded bg-[#E11D2A] text-white text-sm font-semibold disabled:opacity-50" data-testid="lab-report-submit">{busy === "up" ? "Uploading…" : "Upload & send to patient"}</button>
      </>}
      {(booking.reports || []).length > 0 && (
        <ul className="text-xs space-y-1.5" data-testid="lab-report-list">
          {booking.reports.map((r) => (
            <li key={r.id} className="flex items-center gap-2" data-testid={`lab-report-${r.id}`}>
              <FileText size={12} color="#2D5A27" /><span>{r.file_name}</span>
              <span className="text-[#8A8780]">· {new Date(r.uploaded_at).toLocaleString()}</span>
              {r.values && Object.keys(r.values).length > 0 && <span className="text-[#2563EB]">{Object.entries(r.values).map(([k, v]) => `${(LAB_KEYS.find((x) => x[0] === k) || [k, k])[1]} ${v}`).join(" · ")}</span>}
              {r.mime && <button type="button" onClick={() => openBlob(`/service-partners/me/lab-bookings/${booking.id}/report/${r.id}`)} className="inline-flex items-center gap-1 text-[#E11D2A] font-semibold" data-testid={`lab-report-view-${r.id}`}><Eye size={12} />View</button>}
            </li>))}
        </ul>
      )}
    </div>
  );
};
