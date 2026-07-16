import React, { useEffect, useMemo, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, API_BASE, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { toast } from "sonner";
import {
  Plus, X, Ticket, CheckCircle, Phone, WhatsappLogo, EnvelopeSimple,
  MagnifyingGlass, DownloadSimple, FileCsv, FilePdf, Smiley,
  SmileyMeh, SmileyAngry, SmileyXEyes, User,
} from "@phosphor-icons/react";

const STATUS_ALL = ["open", "in_progress", "resolved", "closed"];
const PRI_COLOR = {
  low:    "bg-[#E5E2D9] text-[#5C5A55]",
  medium: "bg-[#F9E4B7] text-[#7A5A11]",
  high:   "bg-[#F4C7B9] text-[#7A2E18]",
};
const ST_COLOR = {
  open:        "bg-[#F4C7B9] text-[#7A2E18]",
  in_progress: "bg-[#F9E4B7] text-[#7A5A11]",
  resolved:    "bg-[#D4E0D1] text-[#1A3317]",
  closed:      "bg-[#E5E2D9] text-[#5C5A55]",
};
const SOURCES = [
  { key: "call",         label: "Call",         icon: Phone },
  { key: "whatsapp",     label: "WhatsApp",     icon: WhatsappLogo },
  { key: "email",        label: "Email",        icon: EnvelopeSimple },
  { key: "contact_form", label: "Contact form", icon: User },
  { key: "walk_in",      label: "Walk-in",      icon: User },
  { key: "other",        label: "Other",        icon: User },
];
const MOODS = [
  { key: "normal",   label: "Normal",   icon: Smiley,     bg: "bg-[#D4E0D1] text-[#1A3317] border-[#2D5A27]" },
  { key: "cool",     label: "Cool",     icon: SmileyMeh,  bg: "bg-[#DDE7F1] text-[#1F3A57] border-[#1F3A57]" },
  { key: "angry",    label: "Angry",    icon: SmileyAngry,bg: "bg-[#F9E4B7] text-[#7A5A11] border-[#7A5A11]" },
  { key: "very_bad", label: "Very bad", icon: SmileyXEyes,bg: "bg-[#F4C7B9] text-[#7A2E18] border-[#7A2E18]" },
];

const emptyForm = {
  customer_id: "", customer_name: "", phone: "", email: "",
  issue: "", priority: "medium", status: "open",
  source: "call", mood: "normal",
};

export default function Tickets() {
  const { can } = useAuth();
  const canEdit = can(["superadmin", "admin", "manager", "service_coordinator", "office_staff", "office"]);
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [lookup, setLookup] = useState({ state: "idle", customer: null });
  const [filter, setFilter] = useState({ status: "", source: "", mood: "", q: "" });
  const [exportPreset, setExportPreset] = useState("month");
  const [exporting, setExporting] = useState(false);

  const load = async () => {
    const t = await api.get("/tickets");
    setItems(t.data);
  };
  useEffect(() => { load(); }, []);

  // -------- Phone-first lookup (debounced 400 ms) --------
  useEffect(() => {
    if (!open) return;
    const p = (form.phone || "").trim();
    if (p.length < 4) { setLookup({ state: "idle", customer: null }); return; }
    let alive = true;
    setLookup(s => ({ ...s, state: "searching" }));
    const t = setTimeout(async () => {
      try {
        const r = await api.get(`/tickets/lookup-customer?phone=${encodeURIComponent(p)}`);
        if (!alive) return;
        if (r.data.found) {
          setLookup({ state: "found", customer: r.data.customer });
          setForm(f => ({
            ...f,
            customer_id: r.data.customer.id,
            customer_name: r.data.customer.name,
            email: r.data.customer.email || f.email,
          }));
        } else {
          setLookup({ state: "walkin", customer: null });
          // Only clear customer_id — keep the typed name if user already entered one
          setForm(f => ({ ...f, customer_id: "" }));
        }
      } catch (_) { if (alive) setLookup({ state: "idle", customer: null }); }
    }, 400);
    return () => { alive = false; clearTimeout(t); };
  }, [form.phone, open]);

  const submit = async (e) => {
    e.preventDefault();
    const payload = { ...form, customer_id: form.customer_id || null };
    if (!payload.customer_id && !payload.customer_name.trim()) {
      toast.error("Enter a customer name (walk-in) or pick an existing customer via phone");
      return;
    }
    try {
      await api.post("/tickets", payload);
      toast.success("Ticket created");
      setOpen(false);
      setForm(emptyForm);
      setLookup({ state: "idle", customer: null });
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const updateStatus = async (id, status) => {
    try { await api.put(`/tickets/${id}`, { status }); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  const exportReport = async (fmt) => {
    setExporting(true);
    try {
      // We use fetch (not axios) so we can grab the raw blob and trigger a download.
      const qs = new URLSearchParams();
      qs.set("format", fmt);
      qs.set("preset", exportPreset);
      if (filter.status) qs.set("status", filter.status);
      if (filter.source) qs.set("source", filter.source);
      if (filter.mood)   qs.set("mood", filter.mood);
      const token = localStorage.getItem("rescigo_token");
      const url = `${API_BASE}/tickets/export?${qs.toString()}`;
      const r = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
      if (!r.ok) throw new Error(`Export failed (${r.status})`);
      const blob = await r.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `tickets_${exportPreset}.${fmt}`;
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(a.href);
      toast.success(`Exported ${fmt.toUpperCase()}`);
    } catch (e) { toast.error(e?.message || "Export failed"); }
    finally { setExporting(false); }
  };

  const filtered = useMemo(() => {
    const q = filter.q.trim().toLowerCase();
    return items.filter(t => {
      if (filter.status && t.status !== filter.status) return false;
      if (filter.source && t.source !== filter.source) return false;
      if (filter.mood   && t.mood   !== filter.mood)   return false;
      if (!q) return true;
      const hay = `${t.ticket_no} ${t.customer_name} ${t.phone} ${t.issue}`.toLowerCase();
      return hay.includes(q);
    });
  }, [items, filter]);

  return (
    <AppShell title="Complaint Tickets" subtitle="Module 4 · CRM"
      actions={canEdit && (
        <button data-testid="btn-new-ticket" onClick={() => setOpen(true)}
                className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
          <Plus size={14} weight="bold"/>New ticket
        </button>
      )}
    >
      {/* Filter + export toolbar */}
      <div className="bg-white border border-[#E5E2D9] rounded-md p-4 mb-4 flex flex-wrap gap-3 items-end">
        <div className="flex-1 min-w-[200px]">
          <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1">Search</label>
          <div className="relative">
            <MagnifyingGlass size={13} className="absolute left-2.5 top-2.5 text-[#8A8780]"/>
            <input value={filter.q}
                   onChange={e => setFilter(f => ({...f, q: e.target.value}))}
                   placeholder="Ticket no / customer / phone / issue"
                   data-testid="tkt-search"
                   className="w-full h-9 pl-8 pr-3 border border-[#E5E2D9] rounded-md text-sm"/>
          </div>
        </div>
        <Sel label="Status" value={filter.status} onChange={v => setFilter(f => ({...f, status: v}))}
             options={[["", "All"], ...STATUS_ALL.map(s => [s, s])]}/>
        <Sel label="Source" value={filter.source} onChange={v => setFilter(f => ({...f, source: v}))}
             options={[["", "All"], ...SOURCES.map(s => [s.key, s.label])]}/>
        <Sel label="Mood" value={filter.mood} onChange={v => setFilter(f => ({...f, mood: v}))}
             options={[["", "All"], ...MOODS.map(m => [m.key, m.label])]}/>
        {/* Export */}
        <div className="flex items-end gap-1">
          <Sel label="Range" value={exportPreset} onChange={setExportPreset}
               options={[["today","Today"],["yesterday","Yesterday"],["week","Last 7 days"],
                        ["month","This month"],["last_30","Last 30 days"],["","All"]]}/>
          <button onClick={() => exportReport("csv")} disabled={exporting}
                  data-testid="tkt-export-csv"
                  className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-60">
            <FileCsv size={13} weight="fill"/>CSV
          </button>
          <button onClick={() => exportReport("pdf")} disabled={exporting}
                  data-testid="tkt-export-pdf"
                  className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-60">
            <FilePdf size={13} weight="fill"/>PDF
          </button>
        </div>
      </div>

      <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
        <table className="w-full text-sm" data-testid="tickets-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-4 py-3">Ticket</th>
              <th className="px-4 py-3">Customer</th>
              <th className="px-4 py-3">Source</th>
              <th className="px-4 py-3">Mood</th>
              <th className="px-4 py-3">Issue</th>
              <th className="px-4 py-3">Priority</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 && (
              <tr><td colSpan={8} className="px-6 py-14 text-center text-[#8A8780]">
                <Ticket size={26} className="inline-block mb-3 opacity-40"/><br/>No tickets.
              </td></tr>
            )}
            {filtered.map((t, i) => (
              <Row key={t.id} t={t} zebra={i % 2 === 0} canEdit={canEdit}
                    onStatus={updateStatus}/>
            ))}
          </tbody>
        </table>
      </div>

      {open && (
        <TicketFormModal
          form={form} setForm={setForm}
          lookup={lookup}
          onClose={() => { setOpen(false); setForm(emptyForm); setLookup({state:"idle",customer:null}); }}
          onSubmit={submit}
        />
      )}
    </AppShell>
  );
}

// -------- Row (with WhatsApp / Email quick-actions) --------
function Row({ t, zebra, canEdit, onStatus }) {
  const digits = (t.phone || "").replace(/\D+/g, "");
  const waNo = digits.length === 10 ? `91${digits}` : digits;
  const msg = encodeURIComponent(
    `Hi ${t.customer_name || "there"}, this is Rescigo Health regarding your ticket ${t.ticket_no}. ` +
    `Current status: ${t.status.replace(/_/g, " ")}. ` +
    `Reason: ${t.issue || "—"}. We'll keep you posted. Thanks!`,
  );
  const emailSubj = encodeURIComponent(`Rescigo · Ticket ${t.ticket_no} update`);
  const emailBody = encodeURIComponent(
    `Hi ${t.customer_name || "there"},\n\n` +
    `This is a status update on your ticket ${t.ticket_no}.\n` +
    `Current status: ${t.status.replace(/_/g, " ")}\n` +
    `Issue: ${t.issue || "—"}\n\n` +
    `Regards,\nRescigo Health`,
  );
  const mood = MOODS.find(m => m.key === t.mood) || MOODS[0];
  const src  = SOURCES.find(s => s.key === t.source) || SOURCES[0];
  const SrcIcon = src.icon;
  const MoodIcon = mood.icon;
  return (
    <tr className={zebra ? "bg-white" : "bg-[#FAFAF7]"} data-testid={`tkt-row-${t.id}`}>
      <td className="px-4 py-3 font-mono font-medium">{t.ticket_no}
        {t.is_walkin && (
          <div className="text-[9px] uppercase tracking-[0.16em] text-[#8A8780] mt-0.5">walk-in</div>
        )}
      </td>
      <td className="px-4 py-3">
        <div>{t.customer_name || "—"}</div>
        {t.phone && <div className="text-[11px] text-[#8A8780]">{t.phone}</div>}
      </td>
      <td className="px-4 py-3">
        <span className="inline-flex items-center gap-1 text-xs text-[#5C5A55]">
          <SrcIcon size={12} weight="fill"/>{src.label}
        </span>
      </td>
      <td className="px-4 py-3">
        <span className={`inline-flex items-center gap-1 text-[10px] uppercase tracking-[0.16em] font-semibold px-1.5 py-0.5 rounded border ${mood.bg}`}>
          <MoodIcon size={12} weight="fill"/>{mood.label}
        </span>
      </td>
      <td className="px-4 py-3 text-[#5C5A55] max-w-sm truncate">{t.issue}</td>
      <td className="px-4 py-3">
        <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${PRI_COLOR[t.priority]}`}>
          {t.priority}
        </span>
      </td>
      <td className="px-4 py-3">
        <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${ST_COLOR[t.status]}`}>
          {t.status}
        </span>
      </td>
      <td className="px-4 py-3 text-right text-xs whitespace-nowrap">
        {/* WhatsApp / email quick send */}
        {waNo && (
          <a href={`https://wa.me/${waNo}?text=${msg}`} target="_blank" rel="noreferrer"
              data-testid={`tkt-wa-${t.id}`}
              title={`WhatsApp ${t.customer_name || t.phone}`}
              className="inline-flex items-center justify-center w-7 h-7 rounded hover:bg-[#D4E0D1]/60 text-[#075E54] mr-1">
            <WhatsappLogo size={16} weight="fill"/>
          </a>
        )}
        {t.email && (
          <a href={`mailto:${t.email}?subject=${emailSubj}&body=${emailBody}`}
              data-testid={`tkt-email-${t.id}`}
              title={`Email ${t.email}`}
              className="inline-flex items-center justify-center w-7 h-7 rounded hover:bg-[#DDE7F1] text-[#1F3A57] mr-1">
            <EnvelopeSimple size={16} weight="fill"/>
          </a>
        )}
        {canEdit && STATUS_ALL.filter(s => s !== t.status).map(s => (
          <button key={s} onClick={() => onStatus(t.id, s)} data-testid={`tkt-${s}-${t.id}`}
                  className="text-[#2D5A27] mr-2">→ {s.replace(/_/g, " ")}</button>
        ))}
      </td>
    </tr>
  );
}

// -------- Small helpers --------
function Sel({ label, value, onChange, options }) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1">{label}</label>
      <select value={value} onChange={e => onChange(e.target.value)}
              className="h-9 px-2 border border-[#E5E2D9] rounded-md text-sm bg-white">
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </div>
  );
}

// -------- Modal --------
function TicketFormModal({ form, setForm, lookup, onClose, onSubmit }) {
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
         onClick={onClose}>
      <div className="bg-white rounded-md w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto"
           onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-4">
          <div className="font-heading text-lg">New ticket</div>
          <button onClick={onClose} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4" data-testid="ticket-form">
          {/* Phone-first lookup */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">
              <Phone size={11} className="inline mr-0.5 -mt-0.5"/> Customer phone
            </label>
            <input data-testid="tkt-phone" placeholder="10-digit phone"
                    inputMode="tel"
                    value={form.phone}
                    onChange={e => setForm(f => ({ ...f, phone: e.target.value }))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
            <LookupBanner lookup={lookup}/>
          </div>

          {/* Name — auto-filled if matched, editable for walk-in */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">
              Customer name {lookup.state === "walkin" && (
                <span className="ml-1 text-[9px] uppercase tracking-[0.16em] bg-[#F9E4B7] text-[#7A5A11] px-1 py-0.5 rounded">
                  walk-in
                </span>
              )}
            </label>
            <input data-testid="tkt-name" placeholder="Customer name"
                    value={form.customer_name} required
                    disabled={lookup.state === "found"}
                    onChange={e => setForm(f => ({ ...f, customer_name: e.target.value }))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md disabled:bg-[#F7F6F2]"/>
          </div>

          {/* Email (optional but useful for later mailto) */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">
              Email <span className="text-[9px] normal-case text-[#8A8780]">optional</span>
            </label>
            <input placeholder="customer@example.com" type="email"
                    value={form.email}
                    onChange={e => setForm(f => ({ ...f, email: e.target.value }))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
          </div>

          {/* Source chips */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1.5">
              Source
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {SOURCES.map(s => {
                const Icon = s.icon;
                const active = form.source === s.key;
                return (
                  <button key={s.key} type="button"
                          data-testid={`tkt-src-${s.key}`}
                          onClick={() => setForm(f => ({ ...f, source: s.key }))}
                          className={`h-9 px-2 rounded-md text-xs border-2 inline-flex items-center gap-1 justify-center transition-colors ${
                            active
                              ? "border-[#2D5A27] bg-[#D4E0D1] text-[#1A3317]"
                              : "border-[#E5E2D9] hover:border-[#B7B3A6] bg-white"
                          }`}>
                    <Icon size={13} weight={active ? "fill" : "regular"}/>{s.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Mood chips */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1.5">
              Customer mood
            </label>
            <div className="grid grid-cols-4 gap-1.5">
              {MOODS.map(m => {
                const Icon = m.icon;
                const active = form.mood === m.key;
                return (
                  <button key={m.key} type="button"
                          data-testid={`tkt-mood-${m.key}`}
                          onClick={() => setForm(f => ({ ...f, mood: m.key }))}
                          className={`h-14 rounded-md text-[10px] uppercase tracking-[0.14em] border-2 flex flex-col items-center justify-center gap-0.5 transition-colors ${
                            active ? m.bg : "border-[#E5E2D9] hover:border-[#B7B3A6] bg-white text-[#5C5A55]"
                          }`}>
                    <Icon size={18} weight={active ? "fill" : "regular"}/>
                    {m.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Issue */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">Issue</label>
            <textarea data-testid="tkt-issue" required placeholder="Describe the issue"
                       value={form.issue}
                       onChange={e => setForm(f => ({ ...f, issue: e.target.value }))}
                       className="w-full min-h-[90px] p-3 border border-[#E5E2D9] rounded-md text-sm"/>
          </div>

          {/* Priority */}
          <div>
            <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">Priority</label>
            <select value={form.priority}
                    onChange={e => setForm(f => ({ ...f, priority: e.target.value }))}
                    className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
              {["low", "medium", "high"].map(p => <option key={p}>{p}</option>)}
            </select>
          </div>

          <button data-testid="tkt-save" type="submit"
                  className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <CheckCircle size={14} weight="fill"/>Create ticket
          </button>
        </form>
      </div>
    </div>
  );
}

function LookupBanner({ lookup }) {
  if (lookup.state === "idle") return null;
  if (lookup.state === "searching") {
    return <div className="mt-1 text-[11px] text-[#8A8780]">Looking up…</div>;
  }
  if (lookup.state === "found") {
    return (
      <div className="mt-1 text-[11px] text-[#1A3317] bg-[#D4E0D1]/70 rounded px-2 py-1 inline-flex items-center gap-1"
           data-testid="tkt-lookup-found">
        <CheckCircle size={12} weight="fill"/>Existing customer · {lookup.customer.name}
        {lookup.customer.customer_code && <span className="opacity-70">({lookup.customer.customer_code})</span>}
      </div>
    );
  }
  if (lookup.state === "walkin") {
    return (
      <div className="mt-1 text-[11px] text-[#7A5A11] bg-[#F9E4B7]/70 rounded px-2 py-1 inline-flex items-center gap-1"
           data-testid="tkt-lookup-walkin">
        No customer on file — will be logged as <strong>Walk-in</strong>
      </div>
    );
  }
  return null;
}
