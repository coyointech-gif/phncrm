/**
 * Chat Bot Settings — /settings/chat-bot  (Iter 90)
 *
 * Admin/manager UI to configure Rigo — bot name, greeting, office hours,
 * off-hours message, escalation message, fallback, retention, and the
 * keyword→reply triggers list.
 */
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import {
  Robot, Plus, Trash, FloppyDisk, Clock, ChatCircleDots, Warning, Globe, ToggleLeft, ToggleRight,
} from "@phosphor-icons/react";
import { RigoAvatar } from "../../components/rigo";

export default function ChatBotSettings() {
  const [cfg, setCfg] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    const r = await api.get("/chat-bot/settings");
    setCfg(r.data);
  };
  useEffect(() => { load(); }, []);

  if (!cfg) return <div className="p-8 text-sm text-[#8A8780]">Loading Rigo settings…</div>;

  const set = (patch) => setCfg(c => ({ ...c, ...patch }));

  const addTrigger = () => set({
    triggers: [...(cfg.triggers || []), { keywords: [], reply: "" }],
  });
  const removeTrigger = (i) => set({
    triggers: cfg.triggers.filter((_, ix) => ix !== i),
  });
  const updTrigger = (i, patch) => set({
    triggers: cfg.triggers.map((t, ix) => ix === i ? { ...t, ...patch } : t),
  });

  const save = async () => {
    setBusy(true);
    try {
      await api.put("/chat-bot/settings", {
        bot_name: cfg.bot_name, greeting: cfg.greeting,
        office_start: cfg.office_start, office_end: cfg.office_end,
        office_tz_offset_min: cfg.office_tz_offset_min,
        off_hours_message: cfg.off_hours_message,
        escalation_message: cfg.escalation_message,
        fallback: cfg.fallback,
        retention_days: Number(cfg.retention_days),
        retention_notice: cfg.retention_notice,
        triggers: cfg.triggers,
        // Iter 92 — public site guest chat
        public_chat_enabled: !!cfg.public_chat_enabled,
        public_greeting: cfg.public_greeting,
        public_register_url: cfg.public_register_url,
        public_register_cta: cfg.public_register_cta,
        // Iter 139 — Chat AI auto-reply
        auto_ai_off_hours_enabled: !!cfg.auto_ai_off_hours_enabled,
        auto_ai_off_hours_start: cfg.auto_ai_off_hours_start,
        auto_ai_off_hours_end: cfg.auto_ai_off_hours_end,
        auto_ai_off_hours_tz_offset_min: Number(cfg.auto_ai_off_hours_tz_offset_min ?? 330),
        auto_ai_show_as_ai: !!cfg.auto_ai_show_as_ai,
      });
      toast.success("Rigo settings saved");
      await load();
    } catch (e) { toast.error(formatApiError(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className="max-w-4xl mx-auto p-6 md:p-8 space-y-6" data-testid="chatbot-settings">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">CRM · Automations</div>
        <div className="flex items-center gap-3 mt-1">
          <RigoAvatar size={48}/>
          <div>
            <h1 className="font-heading text-2xl md:text-3xl">
              {cfg.bot_name || "Rigo"} · Chat bot
            </h1>
            <p className="text-sm text-[#5C5A55] max-w-2xl">
              Configure keyword triggers, office hours and auto-away messages. Rigo greets
              every customer, handles common questions, and hands off to the office team
              when someone types "human" or during office hours.
            </p>
          </div>
        </div>
      </div>

      {/* Identity */}
      <Card>
        <SectionHead icon={ChatCircleDots} title="Identity" sub="Bot name + greeting shown to customers"/>
        <Field label="Bot name">
          <input value={cfg.bot_name || ""} onChange={e => set({ bot_name: e.target.value })}
                 data-testid="cb-bot-name"
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
        </Field>
        <Field label="Greeting (first bot message)">
          <textarea rows={3} value={cfg.greeting || ""}
                    onChange={e => set({ greeting: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
      </Card>

      {/* Office hours */}
      <Card>
        <SectionHead icon={Clock} title="Office hours" sub="Customers messaging outside these hours get the auto-away reply"/>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
          <Field label="Start (HH:MM)">
            <input value={cfg.office_start || ""} onChange={e => set({ office_start: e.target.value })}
                   data-testid="cb-office-start"
                   placeholder="10:00"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
          <Field label="End (HH:MM)">
            <input value={cfg.office_end || ""} onChange={e => set({ office_end: e.target.value })}
                   data-testid="cb-office-end"
                   placeholder="17:00"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
          <Field label="Timezone (minutes offset from UTC)">
            <input type="number" value={cfg.office_tz_offset_min ?? 330}
                   onChange={e => set({ office_tz_offset_min: Number(e.target.value) })}
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
            <div className="text-[10px] text-[#8A8780] mt-0.5">IST = 330 (+5:30)</div>
          </Field>
        </div>
        <Field label="Auto-away message (outside office hours)">
          <textarea rows={3} value={cfg.off_hours_message || ""}
                    onChange={e => set({ off_hours_message: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
        <Field label="Escalation message (when customer types 'human')">
          <textarea rows={2} value={cfg.escalation_message || ""}
                    onChange={e => set({ escalation_message: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
      </Card>

      {/* Triggers */}
      <Card>
        <SectionHead icon={Robot} title="Bot triggers" sub="Case-insensitive keyword match. First matching trigger wins."/>
        <div className="space-y-3">
          {(cfg.triggers || []).map((t, i) => (
            <div key={i} className="border border-[#E5E2D9] rounded-md p-3 bg-[#FAFAF7]"
                 data-testid={`cb-trigger-${i}`}>
              <div className="flex justify-between items-center mb-2">
                <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">
                  Trigger #{i + 1}
                </div>
                <button onClick={() => removeTrigger(i)} data-testid={`cb-trigger-del-${i}`}
                        className="text-[#7A2E18] text-xs inline-flex items-center gap-1">
                  <Trash size={12}/>Remove
                </button>
              </div>
              <input value={(t.keywords || []).join(", ")}
                     onChange={e => updTrigger(i, { keywords: e.target.value.split(",").map(k => k.trim()).filter(Boolean) })}
                     placeholder="Keywords, comma-separated (e.g. pickup, collection)"
                     className="w-full h-9 px-3 mb-2 border border-[#E5E2D9] rounded-md text-sm"/>
              <textarea rows={2} value={t.reply || ""}
                        onChange={e => updTrigger(i, { reply: e.target.value })}
                        placeholder="Reply text — use __ESCALATE__ to hand off to office team"
                        className="w-full p-2 border border-[#E5E2D9] rounded-md text-sm"/>
            </div>
          ))}
          <button onClick={addTrigger} data-testid="cb-trigger-add"
                  className="w-full h-10 border border-dashed border-[#2D5A27] text-[#2D5A27] rounded-md text-sm inline-flex items-center justify-center gap-1 hover:bg-[#F0F7EE]">
            <Plus size={13} weight="bold"/>Add trigger
          </button>
        </div>
        <Field label="Fallback reply (when no trigger matches)">
          <textarea rows={2} value={cfg.fallback || ""}
                    onChange={e => set({ fallback: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
      </Card>

      {/* Iter 92 — Public marketing-site chat toggle (super-admin only) */}
      <Card>
        <SectionHead icon={Globe} title="Public website chat"
          sub="Show a Rigo chat bubble on the marketing site for guest visitors (rescigo.in home & landing pages)."/>
        <button type="button"
                onClick={() => set({ public_chat_enabled: !cfg.public_chat_enabled })}
                data-testid="cb-public-toggle"
                className={`inline-flex items-center gap-2 h-11 px-4 rounded-md text-sm font-medium border-2 transition-colors ${
                  cfg.public_chat_enabled
                    ? "bg-[#D4E0D1] border-[#2D5A27] text-[#1A3317]"
                    : "bg-[#EEEBE2] border-[#B7B3A6] text-[#5C5A55]"
                }`}>
          {cfg.public_chat_enabled
            ? <><ToggleRight size={18} weight="fill" color="#2D5A27"/>Guest chat ON</>
            : <><ToggleLeft size={18} weight="fill"/>Guest chat OFF</>}
        </button>
        <Field label="Public greeting (first bot message to guest visitors)">
          <textarea rows={3} value={cfg.public_greeting || ""}
                    onChange={e => set({ public_greeting: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <Field label="Register link URL">
            <input value={cfg.public_register_url || ""}
                   onChange={e => set({ public_register_url: e.target.value })}
                   placeholder="/register"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
          <Field label="Register CTA button label">
            <input value={cfg.public_register_cta || ""}
                   onChange={e => set({ public_register_cta: e.target.value })}
                   placeholder="Register on Rescigo"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
          </Field>
        </div>
        <div className="text-[11px] text-[#5C5A55] bg-[#F7F6F2] rounded p-2 mt-1">
          The public widget uses the same trigger table below, but it's <strong>stateless</strong> —
          nothing is stored in the database. When Rigo can't answer or the visitor types
          "human", the widget shows the register button that links to the URL above.
        </div>
      </Card>

      {/* Iter 139 — Auto-AI chat replies */}
      <Card>
        <SectionHead icon={Robot} title="AI auto-reply (Rigo AI)"
          sub="When enabled, Gemini drafts an English reply on behalf of your team. Use the composer's ✨ button any time; turn on the after-hours window to have AI answer while your team sleeps."/>
        <div className="flex flex-wrap gap-3 items-center">
          <button type="button"
                  onClick={() => set({ auto_ai_off_hours_enabled: !cfg.auto_ai_off_hours_enabled })}
                  data-testid="cb-auto-ai-off-hours-toggle"
                  className={`inline-flex items-center gap-2 h-11 px-4 rounded-md text-sm font-medium border-2 transition-colors ${
                    cfg.auto_ai_off_hours_enabled
                      ? "bg-[#D4E0D1] border-[#2D5A27] text-[#1A3317]"
                      : "bg-[#EEEBE2] border-[#B7B3A6] text-[#5C5A55]"
                  }`}>
            {cfg.auto_ai_off_hours_enabled
              ? <><ToggleRight size={18} weight="fill" color="#2D5A27"/>After-hours auto AI ON</>
              : <><ToggleLeft size={18} weight="fill"/>After-hours auto AI OFF</>}
          </button>
          <button type="button"
                  onClick={() => set({ auto_ai_show_as_ai: !cfg.auto_ai_show_as_ai })}
                  data-testid="cb-auto-ai-show-toggle"
                  className={`inline-flex items-center gap-2 h-11 px-4 rounded-md text-sm font-medium border-2 transition-colors ${
                    cfg.auto_ai_show_as_ai
                      ? "bg-[#DDE7F1] border-[#0B2B66] text-[#0B2B66]"
                      : "bg-[#EEEBE2] border-[#B7B3A6] text-[#5C5A55]"
                  }`}>
            {cfg.auto_ai_show_as_ai
              ? <><ToggleRight size={18} weight="fill" color="#0B2B66"/>Show as &quot;Rigo AI&quot;</>
              : <><ToggleLeft size={18} weight="fill"/>Silent (appears as team reply)</>}
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-2">
          <Field label="After-hours start (24h)">
            <input type="time" value={cfg.auto_ai_off_hours_start || "18:00"}
                   onChange={e => set({ auto_ai_off_hours_start: e.target.value })}
                   data-testid="cb-auto-ai-start"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
          <Field label="After-hours end (24h)">
            <input type="time" value={cfg.auto_ai_off_hours_end || "09:00"}
                   onChange={e => set({ auto_ai_off_hours_end: e.target.value })}
                   data-testid="cb-auto-ai-end"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
          <Field label="Timezone offset (minutes)">
            <input type="number" step="15"
                   value={cfg.auto_ai_off_hours_tz_offset_min ?? 330}
                   onChange={e => set({ auto_ai_off_hours_tz_offset_min: e.target.value })}
                   data-testid="cb-auto-ai-tz"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
        </div>
        <div className="text-[11px] text-[#5C5A55] bg-[#F7F6F2] rounded p-2 mt-1">
          Default window is <strong>18:00 → 09:00 IST</strong> (offset 330). Time is evaluated in the tenant&apos;s
          timezone (offset in minutes east of UTC). Per-conversation Auto-AI toggle in the CRM chat header
          always wins over this window.
        </div>
      </Card>

      {/* Retention */}
      <Card>
        <SectionHead icon={Warning} title="Retention" sub="Mongo TTL auto-purges messages after this many days"/>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Days">
            <input type="number" min="1" max="365"
                   value={cfg.retention_days || 30}
                   onChange={e => set({ retention_days: e.target.value })}
                   data-testid="cb-retention-days"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
          </Field>
        </div>
        <Field label="Retention notice shown to customer on chat open">
          <textarea rows={2} value={cfg.retention_notice || ""}
                    onChange={e => set({ retention_notice: e.target.value })}
                    className="w-full p-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </Field>
      </Card>

      {/* Sticky save */}
      <div className="sticky bottom-4 flex justify-end">
        <button onClick={save} disabled={busy}
                data-testid="cb-save"
                className="h-11 px-6 rounded-md bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white text-sm font-medium inline-flex items-center gap-2 shadow-lg">
          <FloppyDisk size={14} weight="fill"/>{busy ? "Saving…" : "Save Rigo settings"}
        </button>
      </div>
    </div>
  );
}

function Card({ children }) {
  return <div className="bg-white border border-[#E5E2D9] rounded-lg p-5 space-y-3">{children}</div>;
}
function Field({ label, children }) {
  return (
    <div>
      <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">{label}</label>
      {children}
    </div>
  );
}
function SectionHead({ icon: Icon, title, sub }) {
  return (
    <div className="flex items-center gap-2 mb-2">
      <Icon size={18} weight="fill" color="#2D5A27"/>
      <div>
        <div className="font-heading text-base leading-tight">{title}</div>
        <div className="text-[11px] text-[#8A8780]">{sub}</div>
      </div>
    </div>
  );
}
