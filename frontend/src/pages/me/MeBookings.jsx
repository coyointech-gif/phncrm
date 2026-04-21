import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  Calendar, Plus, X, Clock, Check, Warning, Hourglass,
} from "@phosphor-icons/react";
import { custApi, formatErr } from "../../lib/customerApi";

const STATUS_STYLE = {
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  accepted: "bg-[#D4E0D1] text-[#1A3317]",
  assigned: "bg-[#D4E0D1] text-[#1A3317]",
  completed: "bg-[#E5E2D9] text-[#5C5A55]",
  cancelled: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function MeBookings() {
  const [schedule, setSchedule] = useState(null);
  const [requests, setRequests] = useState([]);
  const [wasteTypes, setWasteTypes] = useState([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    waste_type_ids: [], preferred_date: "", preferred_slot: "anytime", notes: "",
  });
  const [submitting, setSubmitting] = useState(false);

  const load = async () => {
    const [sch, reqs] = await Promise.all([
      custApi.get("/me/schedule"),
      custApi.get("/me/pickup-requests"),
    ]);
    setSchedule(sch.data);
    setRequests(reqs.data);
  };

  useEffect(() => {
    load();
    // wasteTypes via public catalog endpoint (no auth)
    custApi.get("/public/catalog").then((r) => setWasteTypes(r.data.waste_types || [])).catch(() => {});
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await custApi.post("/me/pickup-requests", {
        ...form,
        preferred_date: form.preferred_date || null,
      });
      toast.success("Pickup request sent");
      setOpen(false);
      setForm({ waste_type_ids: [], preferred_date: "", preferred_slot: "anytime", notes: "" });
      load();
    } catch (err) { toast.error(formatErr(err)); }
    setSubmitting(false);
  };

  const cancel = async (id) => {
    if (!window.confirm("Cancel this pickup request?")) return;
    try { await custApi.delete(`/me/pickup-requests/${id}`); load(); }
    catch (e) { toast.error(formatErr(e)); }
  };

  const toggleWaste = (id) => setForm((f) => ({
    ...f,
    waste_type_ids: f.waste_type_ids.includes(id)
      ? f.waste_type_ids.filter((x) => x !== id)
      : [...f.waste_type_ids, id],
  }));

  return (
    <div className="space-y-5" data-testid="me-bookings">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Bookings</div>
          <h1 className="font-heading text-xl text-[#1A1A1A]">Your pickups</h1>
        </div>
        <button
          data-testid="me-new-pickup"
          onClick={() => setOpen(true)}
          className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center gap-1.5"
        ><Plus size={14} weight="bold" />Request</button>
      </div>

      {/* Upcoming schedule */}
      <section>
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Upcoming scheduled</div>
        <div className="bg-white border border-[#E5E2D9] rounded-lg divide-y divide-[#E5E2D9]" data-testid="me-sched-list">
          {!schedule && <div className="p-4 text-xs text-[#8A8780]">Loading…</div>}
          {schedule && schedule.upcoming.length === 0 && (
            <div className="p-4 text-xs text-[#8A8780] text-center">No regular schedule for your zone yet.</div>
          )}
          {schedule && schedule.upcoming.slice(0, 6).map((u, i) => (
            <div key={i} className="px-4 py-3 flex items-center gap-3">
              <div className="w-9 h-9 rounded-md bg-[#D4E0D1] flex items-center justify-center">
                <Calendar size={15} color="#2D5A27" weight="fill" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="font-medium text-sm">{u.date}</div>
                <div className="text-xs text-[#5C5A55] capitalize">{u.weekday} · {u.start_time || "—"} to {u.end_time || "—"}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Pickup requests */}
      <section>
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Your requests</div>
        <div className="space-y-2" data-testid="me-requests-list">
          {requests.length === 0 && (
            <div className="bg-white border border-[#E5E2D9] rounded-lg p-6 text-center">
              <Hourglass size={26} className="inline-block mb-2 opacity-40" />
              <div className="text-xs text-[#8A8780]">No pickup requests yet. Tap "Request" above.</div>
            </div>
          )}
          {requests.map((r) => (
            <div key={r.id} className="bg-white border border-[#E5E2D9] rounded-lg p-4" data-testid={`me-req-${r.id}`}>
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[r.status] || "bg-[#E5E2D9]"}`}>{r.status}</span>
                    <span className="text-[10px] text-[#8A8780]">{new Date(r.created_at).toLocaleDateString()}</span>
                  </div>
                  <div className="font-medium text-sm mt-1.5">
                    {r.preferred_date ? `Preferred ${r.preferred_date}` : "Anytime"} · {r.preferred_slot}
                  </div>
                  {r.notes && <div className="text-xs text-[#5C5A55] mt-1 break-words">{r.notes}</div>}
                  {r.waste_type_ids?.length > 0 && (
                    <div className="flex gap-1 mt-2 flex-wrap">
                      {r.waste_type_ids.map((wid) => {
                        const w = wasteTypes.find((x) => x.id === wid);
                        return <span key={wid} className="text-[9px] px-1.5 py-0.5 bg-[#F7F6F2] border border-[#E5E2D9] rounded">{w?.name || wid}</span>;
                      })}
                    </div>
                  )}
                </div>
                {(r.status === "pending" || r.status === "accepted") && (
                  <button data-testid={`me-cancel-${r.id}`} onClick={() => cancel(r.id)}
                          className="text-[11px] text-[#C25D38] underline">Cancel</button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {open && (
        <div className="fixed inset-0 z-40 bg-black/50 flex items-end sm:items-center justify-center" onClick={() => setOpen(false)}>
          <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <div>
                <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">New request</div>
                <div className="font-heading text-lg">On-demand pickup</div>
              </div>
              <button onClick={() => setOpen(false)} className="p-1.5 hover:bg-[#F7F6F2] rounded"><X size={16} /></button>
            </div>
            <form onSubmit={submit} className="space-y-4" data-testid="me-pickup-form">
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">Preferred date (optional)</label>
                <input
                  type="date"
                  data-testid="me-pref-date"
                  value={form.preferred_date}
                  min={new Date().toISOString().slice(0, 10)}
                  onChange={(e) => setForm((f) => ({ ...f, preferred_date: e.target.value }))}
                  className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md"
                />
              </div>
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">Slot</label>
                <div className="grid grid-cols-4 gap-2" data-testid="me-slots">
                  {["anytime", "morning", "afternoon", "evening"].map((s) => (
                    <button
                      type="button"
                      key={s}
                      onClick={() => setForm((f) => ({ ...f, preferred_slot: s }))}
                      className={`h-10 rounded-md text-xs capitalize border transition-colors ${
                        form.preferred_slot === s ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white text-[#5C5A55] border-[#E5E2D9]"
                      }`}
                    >{s}</button>
                  ))}
                </div>
              </div>
              {wasteTypes.length > 0 && (
                <div>
                  <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">Waste types (tap to select)</label>
                  <div className="flex flex-wrap gap-2" data-testid="me-waste-picker">
                    {wasteTypes.map((w) => {
                      const on = form.waste_type_ids.includes(w.id);
                      return (
                        <button
                          type="button"
                          key={w.id}
                          onClick={() => toggleWaste(w.id)}
                          className={`px-3 h-9 rounded-full text-xs border transition-colors ${
                            on ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white text-[#5C5A55] border-[#E5E2D9]"
                          }`}
                        >{on && <Check size={10} className="inline mr-1" weight="bold" />}{w.name}</button>
                      );
                    })}
                  </div>
                </div>
              )}
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">Notes (optional)</label>
                <textarea
                  data-testid="me-notes"
                  value={form.notes}
                  onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))}
                  placeholder="e.g., bulky item, gate code 1234…"
                  rows={3}
                  className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"
                />
              </div>
              <button
                data-testid="me-submit-pickup"
                disabled={submitting}
                type="submit"
                className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium"
              >{submitting ? "Sending…" : "Send request"}</button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
