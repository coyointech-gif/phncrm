import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Camera, UploadSimple, X, FilePdf, CheckCircle, Prescription } from "@phosphor-icons/react";
import { custApi, formatErr } from "../lib/customerApi";
import LovedOnePicker from "./LovedOnePicker";

/** Authenticated image preview for a stored prescription file. */
export function RxThumb({ rx, idx = 0, className = "" }) {
  const [url, setUrl] = useState(null);
  const f = rx.files?.[idx];
  useEffect(() => {
    if (!f || f.content_type === "application/pdf") return undefined;
    let u;
    custApi.get(`/me/prescriptions/${rx.id}/file/${idx}`, { responseType: "blob" })
      .then((r) => { u = URL.createObjectURL(r.data); setUrl(u); }).catch(() => {});
    return () => u && URL.revokeObjectURL(u);
  }, [rx.id, idx]); // eslint-disable-line react-hooks/exhaustive-deps
  if (f?.content_type === "application/pdf") return <span className={`grid place-items-center bg-[#FFF1F2] text-[#E11D2E] ${className}`}><FilePdf size={26}/></span>;
  return url ? <img src={url} alt="Prescription" className={`object-cover ${className}`}/> : <span className={`bg-[#F3F4F6] ${className}`}/>;
}

/** Bottom sheet: photo / camera / PDF upload + patient (family or typed) + doctor. Creates a prescription. */
export default function RxUploadSheet({ mode = "upload_only", onClose, onDone }) {
  const [files, setFiles] = useState([]);       // {path,name,content_type,size,preview}
  const [busyUp, setBusyUp] = useState(false);
  const [f, setF] = useState({ patient_name: "", patient_age: "", loved_one_id: null, doctor_name: "", notes: "" });
  const [saving, setSaving] = useState(false);
  const pick = useRef(null);
  const cam = useRef(null);

  const upload = async (list) => {
    const arr = Array.from(list || []).slice(0, 5 - files.length);
    if (!arr.length) return;
    setBusyUp(true);
    for (const file of arr) {
      if (file.size > 10 * 1024 * 1024) { toast.error(`${file.name} is larger than 10 MB`); continue; }
      const fd = new FormData(); fd.append("file", file);
      try {
        const r = await custApi.post("/me/prescriptions/upload", fd, { headers: { "Content-Type": "multipart/form-data" } });
        setFiles((x) => [...x, { ...r.data, preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : null }]);
      } catch (e) { toast.error(formatErr(e)); }
    }
    setBusyUp(false);
  };
  const save = async () => {
    if (!files.length) return toast.error("Add a photo or PDF of the prescription");
    if (f.patient_name.trim().length < 2) return toast.error("Enter or pick the patient's name");
    if (f.doctor_name.trim().length < 2) return toast.error("Type the doctor's name");
    setSaving(true);
    try {
      const r = await custApi.post("/me/prescriptions", {
        files: files.map(({ preview, ...x }) => x), mode,
        patient_name: f.patient_name.trim(), patient_age: f.patient_age ? Number(f.patient_age) : null,
        loved_one_id: f.loved_one_id, doctor_name: f.doctor_name.trim(), notes: f.notes.trim() || null,
      });
      toast.success(mode === "order" ? `Prescription ${r.data.rx_no} attached` : `Prescription ${r.data.rx_no} sent — the pharmacy will contact you`);
      onDone?.(r.data);
    } catch (e) { toast.error(formatErr(e)); }
    setSaving(false);
  };
  const inp = "w-full h-11 px-3 border border-[#E5E7EB] rounded-xl text-[14px] bg-white";
  return (
    <div className="fixed inset-0 z-[70] bg-black/40 flex items-end justify-center" onClick={onClose} data-testid="rx-sheet">
      <div className="w-full max-w-[460px] max-h-[90vh] overflow-y-auto bg-white rounded-t-[26px] p-4 pb-8" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center mb-3">
          <Prescription size={24} className="text-[#E11D2E] mr-2"/>
          <div className="flex-1 font-display font-black text-[18px] text-[#0B1340]">Upload prescription</div>
          <button type="button" onClick={onClose} className="w-9 h-9 grid place-items-center rounded-full bg-[#F3F4F6]" data-testid="rx-sheet-close" aria-label="Close"><X size={16}/></button>
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          <button type="button" onClick={() => cam.current?.click()} disabled={busyUp || files.length >= 5} data-testid="rx-camera"
                  className="h-24 rounded-2xl border-2 border-dashed border-[#FECACA] bg-[#FFF5F5] flex flex-col items-center justify-center gap-1 text-[#E11D2E] font-semibold text-[13px] disabled:opacity-50">
            <Camera size={28}/>Take photo
          </button>
          <button type="button" onClick={() => pick.current?.click()} disabled={busyUp || files.length >= 5} data-testid="rx-file"
                  className="h-24 rounded-2xl border-2 border-dashed border-[#E5E7EB] bg-[#F9FAFB] flex flex-col items-center justify-center gap-1 text-[#374151] font-semibold text-[13px] disabled:opacity-50">
            <UploadSimple size={28}/>Upload file
          </button>
        </div>
        <input ref={cam} type="file" accept="image/*" capture="environment" className="hidden" onChange={(e) => { upload(e.target.files); e.target.value = ""; }} data-testid="rx-camera-input"/>
        <input ref={pick} type="file" accept="image/*,application/pdf" multiple className="hidden" onChange={(e) => { upload(e.target.files); e.target.value = ""; }} data-testid="rx-file-input"/>
        <div className="text-[11px] text-[#6B7280] mt-1.5">{busyUp ? "Uploading…" : "JPG, PNG or PDF · up to 5 pages · 10 MB each"}</div>
        {files.length > 0 && (
          <div className="flex gap-2 mt-2 overflow-x-auto" data-testid="rx-files">
            {files.map((x, i) => (
              <div key={x.path} className="relative shrink-0 w-20 h-20 rounded-xl overflow-hidden border border-[#E5E7EB]" data-testid={`rx-file-${i}`}>
                {x.preview ? <img src={x.preview} alt="" className="w-full h-full object-cover"/> : <span className="w-full h-full grid place-items-center bg-[#FFF1F2] text-[#E11D2E]"><FilePdf size={28}/></span>}
                <button type="button" onClick={() => setFiles((a) => a.filter((_, j) => j !== i))} className="absolute top-1 right-1 w-6 h-6 rounded-full bg-black/60 text-white grid place-items-center" data-testid={`rx-file-remove-${i}`} aria-label="Remove"><X size={12}/></button>
              </div>
            ))}
          </div>
        )}
        <div className="mt-4 text-[13px] font-semibold text-[#0B1340]">Patient</div>
        <div className="mt-1.5">
          <LovedOnePicker selectedId={f.loved_one_id} testidPrefix="rx-lop"
                          onSelect={(p) => setF((x) => ({ ...x, loved_one_id: p.loved_one_id, patient_name: p.name || x.patient_name, patient_age: p.age ? String(p.age) : x.patient_age }))}/>
        </div>
        <div className="grid grid-cols-3 gap-2 mt-2">
          <input className={`${inp} col-span-2`} placeholder="Patient name" value={f.patient_name} onChange={(e) => setF((x) => ({ ...x, patient_name: e.target.value, loved_one_id: null }))} data-testid="rx-patient-name"/>
          <input className={inp} type="number" placeholder="Age" value={f.patient_age} onChange={(e) => setF((x) => ({ ...x, patient_age: e.target.value }))} data-testid="rx-patient-age"/>
        </div>
        <div className="mt-3 text-[13px] font-semibold text-[#0B1340]">Doctor</div>
        <input className={`${inp} mt-1.5`} placeholder="Doctor's name (e.g. Dr. Anil Kumar)" value={f.doctor_name} onChange={(e) => setF((x) => ({ ...x, doctor_name: e.target.value }))} data-testid="rx-doctor-name"/>
        <textarea className="w-full mt-2 px-3 py-2 border border-[#E5E7EB] rounded-xl text-[14px]" rows={2} placeholder="Notes for the pharmacist (optional)"
                  value={f.notes} onChange={(e) => setF((x) => ({ ...x, notes: e.target.value }))} data-testid="rx-notes"/>
        <button type="button" onClick={save} disabled={saving || busyUp} data-testid="rx-submit"
                className="mt-4 w-full h-12 rounded-2xl bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white font-display font-black text-[16px] inline-flex items-center justify-center gap-2 disabled:opacity-50">
          <CheckCircle size={20}/>{saving ? "Saving…" : mode === "order" ? "Attach to my order" : "Send to pharmacy"}
        </button>
      </div>
    </div>
  );
}
