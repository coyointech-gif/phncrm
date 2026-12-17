import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Bell, BellSlash, SpeakerHigh, UploadSimple, ArrowCounterClockwise, Play, PaperPlaneTilt, DeviceMobile, ChatCircle, Envelope, MapPin, Clock } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { Switch } from "../../components/ui/switch";
import { api, formatApiError } from "../../lib/api";
import { playAlertSound } from "../../lib/alertSound";

const ORDER = ["assigned", "reassigned", "not_started", "duty_started", "delay", "accepted", "nearby", "reached", "started", "skipped", "still_pending", "completed", "rating", "rm_escalation"];
const inp = "w-full px-3 py-2 rounded-lg border border-[#E5E2D9] text-sm focus:outline-none focus:border-[#0B2B66]";

const EventCard = ({ k, e, slots, onChange, onTest }) => (
  <div className={`rounded-xl border p-4 transition-colors ${e.enabled ? "border-[#E5E2D9] bg-white" : "border-dashed border-[#D6D3CB] bg-[#FAFAF8]"}`} data-testid={`nc-event-${k}`}>
    <div className="flex items-center gap-3">
      <span className={`w-9 h-9 rounded-lg grid place-items-center ${e.enabled ? "bg-[#FDECEC] text-[#E11D2A]" : "bg-[#F1F0EC] text-[#8A8780]"}`}>{e.enabled ? <Bell size={18} weight="fill" /> : <BellSlash size={18} />}</span>
      <div className="flex-1 font-semibold text-[#0B2B66]">{e.label}</div>
      <select value={e.sound} onChange={(x) => onChange({ sound: x.target.value })} className="h-9 px-2 rounded-md border border-[#E5E2D9] text-xs" data-testid={`nc-event-sound-${k}`}>
        {Object.entries(slots).map(([s, l]) => <option key={s} value={s}>{l}</option>)}
      </select>
      <button onClick={onTest} className="h-9 px-3 rounded-md border border-[#D6D3CB] text-xs inline-flex items-center gap-1 hover:border-[#0B2B66]" data-testid={`nc-event-test-${k}`}><PaperPlaneTilt size={13} />Test</button>
      <Switch checked={e.enabled} onCheckedChange={(v) => onChange({ enabled: v })} data-testid={`nc-event-toggle-${k}`} />
    </div>
    {e.enabled && (
      <div className="mt-3 grid gap-2">
        <input value={e.title} onChange={(x) => onChange({ title: x.target.value })} className={inp} data-testid={`nc-event-title-${k}`} />
        <textarea rows={3} value={e.body} onChange={(x) => onChange({ body: x.target.value })} className={inp} data-testid={`nc-event-body-${k}`} />
      </div>
    )}
  </div>
);

const SoundRow = ({ slot, label, s, cfg, reload }) => {
  const ref = useRef();
  const [busy, setBusy] = useState(false);
  const upload = async (file) => {
    if (!file) return;
    if (file.size > 1_000_000) return toast.error("MP3 must be under 1 MB");
    const dur = await new Promise((res) => { const a = new Audio(URL.createObjectURL(file)); a.onloadedmetadata = () => res(a.duration || 0); a.onerror = () => res(0); });
    if (dur > cfg.max_sound_sec) return toast.error(`Sound must be ${cfg.max_sound_sec}s or shorter (this one is ${Math.round(dur)}s)`);
    const fd = new FormData(); fd.append("file", file);
    setBusy(true);
    try { await api.post(`/admin/wc-notify/sounds/${slot}?duration=${dur.toFixed(2)}`, fd); toast.success("Sound uploaded"); reload(); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const act = (fn) => fn.then(reload).catch((e) => toast.error(formatApiError(e)));
  return (
    <div className="flex flex-wrap items-center gap-3 py-3" data-testid={`nc-sound-${slot}`}>
      <SpeakerHigh size={20} weight="duotone" className="text-[#0B2B66]" />
      <div className="flex-1 min-w-[160px]"><div className="font-medium">{label}</div>
        <div className="text-xs text-[#6B6A66]">{s ? `${s.name} · v${s.version}${s.duration ? ` · ${Math.round(s.duration)}s` : ""}` : "Built-in sound"}</div></div>
      <button onClick={() => playAlertSound({ url: s?.active !== false ? s?.url : null, slot, volume: cfg.volume, maxSec: cfg.max_sound_sec, force: true })} className="h-9 px-3 rounded-md border border-[#D6D3CB] text-xs inline-flex items-center gap-1" data-testid={`nc-sound-play-${slot}`}><Play size={13} weight="fill" />Preview</button>
      <input ref={ref} type="file" accept="audio/mpeg,.mp3" className="hidden" onChange={(e) => upload(e.target.files?.[0])} data-testid={`nc-sound-file-${slot}`} />
      <button disabled={busy} onClick={() => ref.current?.click()} className="h-9 px-3 rounded-md bg-[#0B2B66] text-white text-xs inline-flex items-center gap-1 disabled:opacity-50" data-testid={`nc-sound-upload-${slot}`}><UploadSimple size={13} />{busy ? "Uploading…" : s ? "Replace MP3" : "Upload MP3"}</button>
      {s && <>
        <Switch checked={s.active !== false} onCheckedChange={(v) => act(api.patch(`/admin/wc-notify/sounds/${slot}`, { active: v }))} data-testid={`nc-sound-toggle-${slot}`} />
        <button onClick={() => act(api.delete(`/admin/wc-notify/sounds/${slot}`))} className="h-9 px-3 rounded-md border border-[#D6D3CB] text-xs inline-flex items-center gap-1" data-testid={`nc-sound-restore-${slot}`}><ArrowCounterClockwise size={13} />Restore default</button>
      </>}
    </div>
  );
};

const Num = ({ label, k, cfg, set, step = 1, suffix }) => (
  <label className="text-xs font-semibold text-[#5C5A55]">{label}
    <div className="flex items-center gap-1 mt-1"><input type="number" step={step} value={cfg[k]} onChange={(e) => set(k, Number(e.target.value))} className={`${inp} max-w-[120px]`} data-testid={`nc-${k}`} /><span className="text-[#8A8780] font-normal">{suffix}</span></div>
  </label>
);

export default function NotificationCentre() {
  const [cfg, setCfg] = useState(null);
  const [users, setUsers] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/admin/wc-notify/config").then((r) => setCfg(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); api.get("/auth/users").then((r) => setUsers(Array.isArray(r.data) ? r.data : r.data?.items || [])).catch(() => {}); }, []);
  if (!cfg) return <AppShell title="Notification Centre"><div className="p-10 text-center text-[#8A8780]">Loading…</div></AppShell>;
  const set = (k, v) => setCfg((c) => ({ ...c, [k]: v }));
  const setEv = (k, patch) => setCfg((c) => ({ ...c, events: { ...c.events, [k]: { ...c.events[k], ...patch } } }));
  const save = async () => {
    setBusy(true);
    try {
      const { sounds, sound_slots, defaults, tenant_id, ...body } = cfg;
      body.events = Object.fromEntries(Object.entries(cfg.events).map(([k, e]) => [k, { enabled: e.enabled, title: e.title, body: e.body, sound: e.sound }]));
      await api.put("/admin/wc-notify/config", body); toast.success("Saved"); load();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const test = async (k) => {
    const sr = window.prompt("Send a test of this alert to the customer of which SR? Paste the SR id (from the SR page URL).");
    if (!sr) return;
    try { const r = await api.post(`/admin/wc-notify/test?sr_id=${encodeURIComponent(sr.trim())}&key=${k}`); toast.success(r.data.sent ? `Sent: ${r.data.title}` : "Not sent — this alert is off or already sent"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <AppShell title="Notification Centre" subtitle="Customer alerts for waste collection — content, timing, channels and sounds"
      actions={<button onClick={save} disabled={busy} className="h-10 px-5 rounded-lg bg-[#E11D2A] text-white font-semibold whitespace-nowrap disabled:opacity-50" data-testid="nc-save">{busy ? "Saving…" : "Save changes"}</button>}>
      <div className="grid xl:grid-cols-[1fr_380px] gap-6" data-testid="notification-centre">
        <div className="space-y-3">
          <div className="flex items-center justify-between rounded-xl bg-[#0B2B66] text-white p-4">
            <div><div className="font-heading text-lg">Automatic collection alerts</div><div className="text-sm opacity-80">Every status change sends the right message — never a time we can't keep.</div></div>
            <Switch checked={cfg.enabled} onCheckedChange={(v) => set("enabled", v)} data-testid="nc-master" />
          </div>
          <p className="text-xs text-[#6B6A66]">Placeholders: {"{name} {date} {staff} {sr} {eta_line} {dist_line} {staff_line} {reason} {info_line} {bags} {weight} {amount_line} {ticket} {choice}"}</p>
          {ORDER.map((k) => cfg.events[k] && <EventCard key={k} k={k} e={cfg.events[k]} slots={cfg.sound_slots} onChange={(p) => setEv(k, p)} onTest={() => test(k)} />)}
        </div>
        <div className="space-y-5">
          <section className="rounded-xl border border-[#E5E2D9] bg-white p-4 space-y-3" data-testid="nc-channels">
            <div className="font-heading text-[#0B2B66]">Channels</div>
            {[[Bell, "In-app notification centre", "Primary · unread count and history", true], [DeviceMobile, "Push notifications", "Phones that allowed notifications", true],
              [ChatCircle, "WhatsApp", "Not switched on for collection alerts", false], [Envelope, "SMS fallback", "Not switched on", false]].map(([I, l, d, on]) => (
              <div key={l} className="flex items-center gap-3"><I size={20} weight="duotone" className={on ? "text-[#166534]" : "text-[#B5B2AB]"} />
                <div className="flex-1"><div className="text-sm font-medium">{l}</div><div className="text-xs text-[#6B6A66]">{d}</div></div>
                <span className={`text-[11px] font-semibold px-2 py-0.5 rounded ${on ? "bg-[#E7F6EC] text-[#166534]" : "bg-[#F1F0EC] text-[#6B6A66]"}`}>{on ? "On" : "Off"}</span></div>))}
          </section>
          <section className="rounded-xl border border-[#E5E2D9] bg-white p-4 space-y-3" data-testid="nc-timing">
            <div className="font-heading text-[#0B2B66] flex items-center gap-2"><Clock size={18} />Timing & distance</div>
            <div className="grid grid-cols-2 gap-3">
              <Num label="'Not started' check from" k="not_started_hour" cfg={cfg} set={set} step={0.5} suffix="h" />
              <Num label="Delay alert at" k="delay_hour" cfg={cfg} set={set} step={0.5} suffix="h" />
              <Num label="'Still pending' at" k="still_pending_hour" cfg={cfg} set={set} step={0.5} suffix="h" />
              <Num label="Nearby within" k="nearby_km" cfg={cfg} set={set} step={0.1} suffix="km" />
              <Num label="Very close within" k="very_close_m" cfg={cfg} set={set} step={50} suffix="m" />
              <Num label="Arrival GPS radius" k="reach_radius_m" cfg={cfg} set={set} step={25} suffix="m" />
            </div>
            <label className="text-xs font-semibold text-[#5C5A55] block"><MapPin size={12} className="inline" /> Default relationship manager (when the customer has none)
              <select value={cfg.default_rm_user_id || ""} onChange={(e) => set("default_rm_user_id", e.target.value || null)} className={`${inp} mt-1`} data-testid="nc-default-rm">
                <option value="">Operations managers only</option>
                {users.map((u) => <option key={u.id} value={u.id}>{u.name} · {u.role}</option>)}
              </select></label>
          </section>
          <section className="rounded-xl border border-[#E5E2D9] bg-white p-4" data-testid="nc-sounds">
            <div className="flex items-center justify-between"><div className="font-heading text-[#0B2B66]">Notification sounds</div>
              <Switch checked={cfg.sound_enabled} onCheckedChange={(v) => set("sound_enabled", v)} data-testid="nc-sound-master" /></div>
            <div className="grid grid-cols-2 gap-3 mt-2">
              <label className="text-xs font-semibold text-[#5C5A55]">Volume <input type="range" min={0.05} max={1} step={0.05} value={cfg.volume} onChange={(e) => set("volume", Number(e.target.value))} className="w-full accent-[#E11D2A]" data-testid="nc-volume" /></label>
              <Num label="Max length" k="max_sound_sec" cfg={cfg} set={set} suffix="sec" />
            </div>
            <div className="divide-y divide-[#F0EEE8]">{Object.entries(cfg.sound_slots).map(([slot, l]) => <SoundRow key={slot} slot={slot} label={l} s={cfg.sounds[slot]} cfg={cfg} reload={load} />)}</div>
            <p className="text-[11px] text-[#8A8780] mt-2">Custom sounds play inside the customer app while it's open. Background push sounds follow each phone's own notification settings. Customers can mute app sounds.</p>
          </section>
        </div>
      </div>
    </AppShell>
  );
}
