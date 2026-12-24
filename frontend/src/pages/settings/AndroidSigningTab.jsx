import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { AndroidLogo, Copy, Check, DownloadSimple, LockKey, ShieldCheck, Warning, Key } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "../../components/ui/alert-dialog";

const CopyRow = ({ name, value }) => {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); } catch {
      const t = document.createElement("textarea"); t.value = value; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 2000);
  };
  const short = value.length > 64 ? `${value.slice(0, 40)}… (${value.length.toLocaleString("en-IN")} characters)` : value;
  return (
    <div className="rounded-xl border border-[#E5E2D9] p-3 flex items-center gap-3" data-testid={`sign-row-${name}`}>
      <div className="min-w-0 flex-1">
        <div className="text-[11px] uppercase tracking-wider text-[#5C5A55]">Name</div>
        <div className="font-mono text-sm font-semibold text-[#1A1A1A] break-all" data-testid={`sign-name-${name}`}>{name}</div>
        <div className="text-[11px] uppercase tracking-wider text-[#5C5A55] mt-1.5">Value</div>
        <div className="font-mono text-xs text-[#3A3936] break-all" data-raw-date data-testid={`sign-value-${name}`}>{short}</div>
      </div>
      <div className="flex flex-col gap-1.5 shrink-0">
        <button onClick={() => navigator.clipboard.writeText(name).then(() => toast.success("Name copied"))} className="h-9 px-3 rounded-lg border text-xs font-semibold" data-testid={`sign-copy-name-${name}`}>Copy name</button>
        <button onClick={copy} className={`h-11 px-4 rounded-lg text-sm font-semibold inline-flex items-center gap-1.5 text-white ${done ? "bg-[#0E6B43]" : "bg-[#0B2B66]"}`} data-testid={`sign-copy-${name}`}>
          {done ? <><Check size={16} weight="bold" />Copied</> : <><Copy size={16} />Copy value</>}</button>
      </div>
    </div>
  );
};

const STEPS = [
  ["Create the key", "Click Create signing key above (only once). The 4 values appear."],
  ["Add the 4 values to GitHub", "In GitHub open rescigowm4 → Settings → Secrets and variables → Actions → Secrets tab. For each value: click New repository secret, paste the Name into Name and the Value into Secret, then click Add secret. Use the Secrets tab, not Variables, and leave the empty \"Environment secrets\" box alone."],
  ["Allow GitHub to publish the app", "Settings → Actions → General → scroll to Workflow permissions → choose Read and write permissions → Save."],
  ["Build the app (10–15 min)", "Open the Actions tab (if asked, click I understand my workflows, go ahead and enable them) → pick Release Rescigo Phone Companion APK (signed) → Run workflow → type 2.0.0 → green Run workflow. Wait for the green tick. If you see a red cross, open the red step, copy the error text and send it to the builder."],
  ["Download the app", "Repo home page → Releases (right side) → Rescigo Phone v2.0.0 → under Assets click rescigo-phone-v2.0.0.apk. It saves to Downloads."],
  ["Send it on WhatsApp", "Attach the APK as a Document (not as a photo) and send it to each staff member."],
  ["Install on each phone", "Tap the file in WhatsApp → allow installs from WhatsApp if asked → Install. If it says the app conflicts or wasn't installed, uninstall the old Rescigo Phone first and install again. Sign in with phone/email + passcode."],
  ["Turn it on", "In the app: Profile → Permissions → Default phone app → Allow → pick Rescigo Phone. Then Call history → Allow (if blocked: Permissions → Call logs → Allow), Notifications → Allow, Caller ID over other apps (optional). Tap Sync now and test with a call from another number."],
  ["Future updates", "Repeat steps 4–7 with a higher number (2.0.1, 2.1.0…). The key and GitHub secrets never change."],
];

/** Super Admin: create the Rescigo Phone release signing key once and copy its 4 GitHub secrets. */
export default function AndroidSigningTab() {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const load = () => api.get("/admin/android-signing").then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const create = async () => {
    setAsk(false);
    setBusy(true);
    try { const r = await api.post("/admin/android-signing"); setD(r.data); toast.success("Signing key created"); }
    catch (e) { toast.error(formatApiError(e)); load(); } finally { setBusy(false); }
  };
  const reveal = async () => {
    setBusy(true);
    try { const r = await api.get("/admin/android-signing", { params: { reveal: true } }); setD(r.data); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const backup = async () => {
    try {
      const r = await api.get("/admin/android-signing/backup", { responseType: "blob" });
      const a = document.createElement("a"); a.href = URL.createObjectURL(r.data); a.download = "rescigo-phone-release.jks"; a.click();
      toast.success("Backup saved to Downloads — keep it somewhere safe");
    } catch (e) { toast.error(formatApiError(e)); }
  };
  if (!d) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  return (
    <div className="max-w-4xl space-y-6" data-testid="android-signing">
      <section className="bg-white border border-[#E5E2D9] rounded-2xl p-6">
        <div className="flex items-start gap-3">
          <span className="w-12 h-12 rounded-xl bg-[#E8F5EE] text-[#0E6B43] grid place-items-center"><AndroidLogo size={28} weight="fill" /></span>
          <div className="flex-1">
            <h2 className="font-heading text-2xl text-[#1A1A1A]">Android app signing</h2>
            <p className="text-sm text-[#5C5A55] mt-1">The signing key that lets GitHub build the Rescigo Phone app, so every future update installs over the old app. No Java or terminal needed.</p>
          </div>
        </div>
        {!d.exists ? (
          <div className="mt-5 rounded-xl border border-dashed border-[#B9D7C5] p-5 flex flex-wrap items-center gap-4" data-testid="sign-empty">
            <Key size={26} className="text-[#0E6B43]" />
            <div className="flex-1 text-sm text-[#3A3936]">No signing key yet. Create it once — it is kept here safely and never changes.</div>
            <button onClick={() => setAsk(true)} disabled={busy} className="h-11 px-5 rounded-lg bg-[#0E6B43] text-white font-semibold disabled:opacity-50" data-testid="sign-create">{busy ? "Creating…" : "Create signing key"}</button>
          </div>
        ) : (
          <div className="mt-5 space-y-4">
            <div className="rounded-xl bg-[#E8F5EE] text-[#0E6B43] p-4 flex flex-wrap items-center gap-3" data-testid="sign-created">
              <ShieldCheck size={24} weight="fill" />
              <div className="flex-1 text-sm"><b>Key created</b> on <span data-testid="sign-created-at">{new Date(d.created_at).toLocaleString()}</span>{d.created_by_name ? ` by ${d.created_by_name}` : ""} · valid until {new Date(d.valid_until).toLocaleDateString()}
                <div className="text-[11px] font-mono mt-1 break-all text-[#3A6B4F]" data-raw-date>SHA-256 {d.sha256}</div></div>
              <button onClick={backup} className="h-10 px-4 rounded-lg bg-white border border-[#B9D7C5] text-sm font-semibold inline-flex items-center gap-1.5" data-testid="sign-backup"><DownloadSimple size={16} />Download backup</button>
            </div>
            <div className="rounded-xl bg-[#FDECEC] text-[#B4141F] p-3 text-sm flex gap-2" data-testid="sign-private"><Warning size={18} weight="fill" className="shrink-0 mt-0.5" />
              Keep this private. Anyone with these values can publish an app that looks like Rescigo Phone. Paste them only into GitHub secrets — never into chat or email.</div>
            {d.values ? <div className="space-y-2" data-testid="sign-values">{d.values.map((v) => <CopyRow key={v.name} name={v.name} value={v.value} />)}</div> : (
              <button onClick={reveal} disabled={busy} className="h-11 px-5 rounded-lg bg-[#0B2B66] text-white font-semibold inline-flex items-center gap-2 disabled:opacity-50" data-testid="sign-reveal"><LockKey size={18} />Show the 4 values</button>)}
            <p className="text-xs text-[#6B6A66]">Every time the values are shown or the backup is downloaded, it is recorded in the audit log.</p>
          </div>
        )}
      </section>
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent data-testid="sign-confirm">
          <AlertDialogHeader><AlertDialogTitle>Create the Android signing key?</AlertDialogTitle>
            <AlertDialogDescription>This is done only once. The key can't be replaced from here, so every future Rescigo Phone update installs over the old app.</AlertDialogDescription></AlertDialogHeader>
          <AlertDialogFooter><AlertDialogCancel data-testid="sign-confirm-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={create} className="bg-[#0E6B43] hover:bg-[#0B5A38]" data-testid="sign-confirm-create">Create signing key</AlertDialogAction></AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <section className="bg-white border border-[#E5E2D9] rounded-2xl p-6" data-testid="sign-steps">
        <h3 className="font-heading text-xl text-[#1A1A1A] mb-4">Step by step</h3>
        <ol className="space-y-4">{STEPS.map(([t, b], i) => (
          <li key={t} className="flex gap-3" data-testid={`sign-step-${i + 1}`}>
            <span className="w-8 h-8 rounded-full bg-[#0B2B66] text-white text-sm font-bold grid place-items-center shrink-0">{i + 1}</span>
            <div><div className="font-semibold text-[#1A1A1A]">{t}</div><div className="text-sm text-[#3A3936] mt-0.5">{b}</div></div>
          </li>))}</ol>
      </section>
    </div>
  );
}
