import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Package, Storefront, UserCircle, Truck } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmyhm } from "../../lib/dates";

const KINDS = [
  { k: "retailer", l: "Retailer (biohazard store)", icon: Storefront },
  { k: "field_staff", l: "Field staff", icon: UserCircle },
  { k: "delivery", l: "Delivery partner", icon: Truck },
];
const PACKS = [10, 20, 50];
const selCls = "w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white";
const lbl = "text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]";

const STATUS = {
  sold: (p) => [`Sold · ${p.customer_name || ""}`, "text-[#7A2E18]"],
  returned: (p) => [`Returned${p.return_reason ? ` · ${p.return_reason}` : ""}`, "text-[#8A8780]"],
  in_stock: () => ["In stock", "text-[#2D5A27]"],
};

function PacketTable({ rows, sel, setSel }) {
  const open = rows.filter(p => p.status === "in_stock");
  const toggle = (id) => setSel(prev => { const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n; });
  return (
    <table className="w-full text-xs" data-testid="qs-packets-table">
      <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.14em] text-[#5C5A55]">
        <tr>
          <th className="px-3 py-2 w-8">
            <input type="checkbox" className="accent-[#2D5A27]" data-testid="qs-packet-select-all"
                   checked={open.length > 0 && open.every(p => sel.has(p.id))}
                   onChange={e => setSel(e.target.checked ? new Set(open.map(p => p.id)) : new Set())}/>
          </th>
          <th className="text-left px-3 py-2">Packet</th><th className="text-left px-3 py-2">Holder</th>
          <th className="text-left px-3 py-2">Range</th><th className="text-right px-3 py-2">Bags</th>
          <th className="text-left px-3 py-2">Category / colour</th><th className="text-left px-3 py-2">Status</th>
          <th className="text-right px-3 py-2">Created</th></tr>
      </thead>
      <tbody>
        {rows.length === 0 && <tr><td colSpan={8} className="px-3 py-8 text-center text-[#8A8780]">No packets yet.</td></tr>}
        {rows.map(p => {
          const [label, cls] = (STATUS[p.status] || STATUS.in_stock)(p);
          return (
            <tr key={p.id} className={`border-t border-[#F0ECE3] ${sel.has(p.id) ? "bg-[#F0F7EE]" : ""}`} data-testid={`qs-packet-${p.packet_no}`}>
              <td className="px-3 py-2">
                {p.status === "in_stock" && (
                  <input type="checkbox" className="accent-[#2D5A27]" checked={sel.has(p.id)} onChange={() => toggle(p.id)}
                         data-testid={`qs-packet-select-${p.packet_no}`}/>
                )}
              </td>
              <td className="px-3 py-2 font-mono">{p.packet_no}</td>
              <td className="px-3 py-2">{p.holder_name}<span className="text-[#8A8780]"> · {p.holder_kind.replace("_", " ")}</span></td>
              <td className="px-3 py-2 font-mono">{p.first_code} → {p.last_code}</td>
              <td className="px-3 py-2 text-right">{p.count}</td>
              <td className="px-3 py-2">{p.waste_category} · {(p.colour_code || "").toUpperCase()}</td>
              <td className={`px-3 py-2 font-semibold ${cls}`} data-testid={`qs-packet-status-${p.packet_no}`}>{label}</td>
              <td className="px-3 py-2 text-right text-[#8A8780]">{dmyhm(p.created_at)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function ReturnBar({ ids, rows, onDone, onClear }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const bags = rows.filter(p => ids.includes(p.id)).reduce((a, p) => a + (p.count || 0), 0);
  const go = async () => {
    if (reason.trim().length < 2) { toast.error("Add a short reason"); return; }
    if (!window.confirm(`Take back ${ids.length} packet(s) · ${bags} bags into free stock?`)) return;
    setBusy(true);
    try {
      const r = await api.post("/qr-stock/packets/return", { packet_ids: ids, reason: reason.trim() });
      toast.success(`${r.data.returned.length} packet(s) · ${r.data.bags_returned} bags back in free stock`
        + (r.data.skipped.length ? ` · skipped ${r.data.skipped.join(", ")}` : ""));
      setReason(""); onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="px-4 py-3 border-b border-[#E5E2D9] bg-[#FDF2E9] flex flex-wrap items-center gap-2" data-testid="qs-return-bar">
      <span className="text-sm font-semibold text-[#7A2E18]">{ids.length} packet(s) · {bags} bags selected</span>
      <input value={reason} onChange={e => setReason(e.target.value)} maxLength={300} placeholder="Reason, e.g. staff left / damaged / stock recount"
             className="flex-1 min-w-[220px] h-9 px-3 border border-[#E5E2D9] rounded text-sm bg-white" data-testid="qs-return-reason"/>
      <button onClick={go} disabled={busy} data-testid="qs-return-submit"
              className="h-9 px-4 rounded bg-[#7A2E18] text-white text-sm font-semibold disabled:opacity-50 hover:bg-[#5f2412]">
        {busy ? "Returning…" : "Return to free stock"}
      </button>
      <button onClick={onClear} className="h-9 px-2 text-xs text-[#5C5A55] underline" data-testid="qs-return-clear">Clear</button>
    </div>
  );
}

export function StockAssignTab({ onDone }) {
  const [kind, setKind] = useState("field_staff");
  const [holders, setHolders] = useState([]);
  const [holderId, setHolderId] = useState("");
  const [batches, setBatches] = useState([]);
  const [cat, setCat] = useState("");
  const [colour, setColour] = useState("");
  const [batchId, setBatchId] = useState("");
  const [count, setCount] = useState(100);
  const [pack, setPack] = useState(10);
  const [busy, setBusy] = useState(false);
  const [packets, setPackets] = useState([]);
  const [sel, setSel] = useState(new Set());
  const [pkHolder, setPkHolder] = useState("");
  const [pkStatus, setPkStatus] = useState("");
  const holderOpts = [...new Map(packets.map(p => [p.holder_id, `${p.holder_name} · ${p.holder_kind.replace("_", " ")}`])).entries()];
  const shownPackets = packets.filter(p => (!pkHolder || p.holder_id === pkHolder) && (!pkStatus || p.status === pkStatus));

  const loadBatches = () => api.get("/qr-stock/batch-availability").then(r => setBatches(r.data)).catch(() => {});
  const [holderSum, setHolderSum] = useState([]);
  const loadPackets = () => {
    api.get("/qr-stock/packets").then(r => setPackets(r.data)).catch(() => {});
    api.get("/qr-stock/holder-summary").then(r => setHolderSum(r.data || [])).catch(() => {});
  };
  useEffect(() => { loadBatches(); loadPackets(); }, []);
  useEffect(() => {
    setHolderId(""); setHolders([]);
    let live = true;
    api.get(`/qr-stock/holders?kind=${kind}`).then(r => { if (live) setHolders(r.data); })
      .catch(e => live && toast.error(formatApiError(e)));
    return () => { live = false; };
  }, [kind]);

  const cats = useMemo(() => [...new Set(batches.map(b => b.waste_category).filter(Boolean))], [batches]);
  const colours = useMemo(() => [...new Set(batches.filter(b => !cat || b.waste_category === cat).map(b => b.colour_code).filter(Boolean))], [batches, cat]);
  const shownBatches = batches.filter(b => b.stock_only && b.available > 0 && (!cat || b.waste_category === cat) && (!colour || b.colour_code === colour));
  const batch = batches.find(b => b.id === batchId);
  const nPackets = Math.ceil((Number(count) || 0) / pack);

  const submit = async () => {
    if (!holderId || !batchId || !count) return toast.error("Choose holder, batch and count");
    setBusy(true);
    try {
      const r = await api.post("/qr-stock/allocate", { holder_kind: kind, holder_id: holderId, batch_id: batchId, count: Number(count), pack_size: pack });
      toast.success(`${r.data.packets.length} packets (${r.data.count} bags) added to ${r.data.holder.name}'s stock`);
      setBatchId(""); loadBatches(); loadPackets(); onDone?.();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <div className="space-y-5" data-testid="qr-stock-tab">
      <div className="bg-white border border-[#E5E2D9] rounded-md p-5 grid md:grid-cols-3 gap-4">
        <div className="md:col-span-3 flex flex-wrap gap-2">
          {KINDS.map(({ k, l, icon: I }) => (
            <button key={k} onClick={() => setKind(k)} data-testid={`qs-kind-${k}`}
                    className={`h-10 px-4 rounded-md border text-sm inline-flex items-center gap-2 ${kind === k ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "border-[#E5E2D9] bg-white"}`}>
              <I size={16}/>{l}</button>
          ))}
        </div>
        <label className="space-y-1"><span className={lbl}>{KINDS.find(x => x.k === kind).l}</span>
          <select value={holderId} onChange={e => setHolderId(e.target.value)} className={selCls} data-testid="qs-holder">
            <option value="">{holders.length ? "Choose…" : "None registered"}</option>
            {holders.map(h => <option key={h.id} value={h.id}>{h.name}{h.phone ? ` · ${h.phone}` : ""}</option>)}
          </select></label>
        <label className="space-y-1"><span className={lbl}>Waste category</span>
          <select value={cat} onChange={e => { setCat(e.target.value); setColour(""); setBatchId(""); }} className={selCls} data-testid="qs-category">
            <option value="">All categories</option>{cats.map(c => <option key={c} value={c}>{c}</option>)}
          </select></label>
        <label className="space-y-1"><span className={lbl}>Bag colour</span>
          <select value={colour} onChange={e => { setColour(e.target.value); setBatchId(""); }} className={selCls} data-testid="qs-colour">
            <option value="">All colours</option>{colours.map(c => <option key={c} value={c}>{c.toUpperCase()}</option>)}
          </select></label>
        <label className="space-y-1 md:col-span-2"><span className={lbl}>QR code batch (unassigned bags)</span>
          <select value={batchId} onChange={e => setBatchId(e.target.value)} className={selCls} data-testid="qs-batch">
            <option value="">{shownBatches.length ? "Choose batch…" : "No batch with free bags"}</option>
            {shownBatches.map(b => <option key={b.id} value={b.id}>{b.label || b.first_code} · {b.waste_category} · {(b.colour_code || "").toUpperCase()} · {b.available} free from {b.next_code} · ₹{b.price_per_bag}/bag</option>)}
          </select></label>
        <label className="space-y-1"><span className={lbl}>Count (bags)</span>
          <input type="number" min="1" max={batch?.available || 5000} value={count} onChange={e => setCount(e.target.value)}
                 className={selCls} data-testid="qs-count"/></label>
        <div className="space-y-1"><span className={lbl}>Packet size</span>
          <div className="flex gap-2">
            {PACKS.map(p => (
              <button key={p} onClick={() => setPack(p)} data-testid={`qs-pack-${p}`}
                      className={`flex-1 h-10 rounded-md border text-sm ${pack === p ? "bg-[#7A2E18] text-white border-[#7A2E18]" : "border-[#E5E2D9]"}`}>{p} pcs</button>
            ))}
          </div></div>
        <div className="md:col-span-2 flex items-end justify-between gap-3">
          <div className="text-xs text-[#5C5A55]" data-testid="qs-preview">
            <Package size={14} className="inline mr-1"/>
            {count && batch ? `${nPackets} packet${nPackets === 1 ? "" : "s"} of ${pack} bags from ${batch.next_code} · value ₹${(Number(count) * batch.price_per_bag).toFixed(0)}` : "Choose a batch to preview packets"}
            {batch && Number(count) > batch.available && <b className="text-[#B91C1C]"> · only {batch.available} free</b>}
          </div>
          <button onClick={submit} disabled={busy} data-testid="qs-submit"
                  className="h-10 px-5 rounded-md bg-[#2D5A27] text-white text-sm font-semibold disabled:opacity-50">
            {busy ? "Creating…" : "Assign & generate inventory"}</button>
        </div>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-md overflow-auto">
        <div className="px-4 py-3 border-b border-[#E5E2D9] flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold mr-auto">Packets in stock, sold and returned</span>
          <select value={pkHolder} onChange={e => { setPkHolder(e.target.value); setSel(new Set()); }} data-testid="qs-packets-holder-filter"
                  className="h-8 px-2 border border-[#E5E2D9] rounded text-xs bg-white">
            <option value="">All holders</option>
            {holderOpts.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
          </select>
          <select value={pkStatus} onChange={e => { setPkStatus(e.target.value); setSel(new Set()); }} data-testid="qs-packets-status-filter"
                  className="h-8 px-2 border border-[#E5E2D9] rounded text-xs bg-white">
            <option value="">All statuses</option><option value="in_stock">In stock</option>
            <option value="sold">Sold</option><option value="returned">Returned</option>
          </select>
        </div>
        {holderSum.length > 0 && (
          <div className="px-4 py-2 border-b border-[#E5E2D9] overflow-x-auto" data-testid="qs-holder-summary">
            <table className="w-full text-[11px]">
              <thead className="text-[10px] uppercase tracking-[0.12em] text-[#8A8780]">
                <tr><th className="text-left py-1">Holder</th><th className="text-right">In stock</th><th className="text-right">Sold</th><th className="text-right">Returned</th></tr>
              </thead>
              <tbody>
                {holderSum.map(h => (
                  <tr key={h.holder_id} className="border-t border-[#F0ECE3]" data-testid={`qs-holder-sum-${h.holder_id}`}>
                    <td className="py-1">{h.holder_name}<span className="text-[#8A8780]"> · {(h.holder_kind || "").replace("_", " ")}</span></td>
                    <td className="text-right font-mono text-[#2D5A27]">{h.in_stock_packets} pk · {h.in_stock_bags} bags</td>
                    <td className="text-right font-mono text-[#7A2E18]">{h.sold_packets} pk · {h.sold_bags} bags</td>
                    <td className="text-right font-mono text-[#5C5A55]">{h.returned_packets} pk · {h.returned_bags} bags</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {sel.size > 0 && <ReturnBar ids={[...sel]} rows={packets} onClear={() => setSel(new Set())}
                                    onDone={() => { setSel(new Set()); loadBatches(); loadPackets(); onDone?.(); }}/>}
        <PacketTable rows={shownPackets} sel={sel} setSel={setSel}/>
      </div>
    </div>
  );
}
