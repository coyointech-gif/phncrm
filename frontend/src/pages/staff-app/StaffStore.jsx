import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import QRCode from "qrcode";
import { Html5Qrcode } from "html5-qrcode";
import { Storefront, QrCode, MagnifyingGlass, Check, X, Copy } from "@phosphor-icons/react";
import { staffApi, formatStaffErr } from "../../lib/staffApi";

function Scanner({ onCode, onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    const sc = new Html5Qrcode("store-qr-reader", { verbose: false });
    ref.current = sc;
    sc.start({ facingMode: "environment" }, { fps: 10, qrbox: 220 }, (txt) => { onCode(txt.trim()); })
      .catch(() => toast.error("Camera not available — type the code instead"));
    return () => { sc.isScanning && sc.stop().catch(() => {}); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="fixed inset-0 z-[90] bg-black/80 flex flex-col items-center justify-center p-4" data-testid="store-scanner">
      <div id="store-qr-reader" className="w-full max-w-sm bg-black rounded-lg overflow-hidden"/>
      <button onClick={onClose} className="mt-4 h-11 px-6 rounded-full bg-white text-sm font-semibold" data-testid="store-scanner-close">Close</button>
    </div>
  );
}

function CustomerPicker({ customer, setCustomer, onScan }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return undefined; }
    const t = setTimeout(() => staffApi.get(`/staff-app/customers/search?q=${encodeURIComponent(q.trim())}`)
      .then(r => setRows(r.data || [])).catch(() => {}), 350);
    return () => clearTimeout(t);
  }, [q]);
  if (customer) {
    return (
      <div className="flex items-center gap-2 p-3 rounded-lg bg-[#EEF3FB] border border-[#CFE3C8]" data-testid="store-customer">
        <div className="flex-1 text-sm"><b>{customer.name}</b><div className="text-xs text-[#5C5A55]">{customer.phone} · {customer.customer_code}</div></div>
        <button onClick={() => setCustomer(null)} data-testid="store-customer-clear"><X size={18}/></button>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <div className="flex-1 relative">
          <MagnifyingGlass size={16} className="absolute left-3 top-3 text-[#8A8780]"/>
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Phone, name or customer ID"
                 className="w-full h-10 pl-9 pr-3 border border-[#E5E2D9] rounded-lg text-sm" data-testid="store-customer-search"/>
        </div>
        <button onClick={onScan} className="h-10 px-3 rounded-lg border border-[#E5E2D9] inline-flex items-center gap-1 text-xs" data-testid="store-customer-scan">
          <QrCode size={16}/>Scan ID</button>
      </div>
      {rows.map(c => (
        <button key={c.id} onClick={() => { setCustomer(c); setQ(""); }} data-testid={`store-customer-opt-${c.id}`}
                className="w-full text-left p-2 rounded-lg border border-[#F0ECE3] text-sm hover:bg-[#FBFAF7]">
          <b>{c.name}</b> <span className="text-xs text-[#5C5A55]">· {c.phone} · {c.customer_code}</span>
        </button>
      ))}
    </div>
  );
}

function PaymentResult({ res, onNew }) {
  const [img, setImg] = useState("");
  const url = res.payment_link_url.startsWith("http") ? res.payment_link_url : `${window.location.origin}${res.payment_link_url}`;
  useEffect(() => { QRCode.toDataURL(url, { width: 260, margin: 1 }).then(setImg).catch(() => {}); }, [url]);
  return (
    <div className="space-y-3 text-center" data-testid="store-result">
      <div className="text-lg font-bold text-[#0B2B66]">Challan {res.challan_no} created</div>
      <div className="text-sm text-[#5C5A55]">{res.customer_name} · {res.packets} packet(s) · {res.bags} bags<br/>{res.ranges}</div>
      <div className="text-3xl font-extrabold" data-testid="store-result-total">₹{Number(res.total).toFixed(2)}</div>
      {img && <img src={img} alt="Payment QR" className="mx-auto rounded-lg border" data-testid="store-pay-qr"/>}
      <div className="text-xs text-[#5C5A55]">Ask the customer to scan and pay, or share the link.</div>
      <div className="flex gap-2 justify-center">
        <button onClick={() => { navigator.clipboard?.writeText(url); toast.success("Link copied"); }} data-testid="store-copy-link"
                className="h-10 px-4 rounded-lg border border-[#E5E2D9] text-sm inline-flex items-center gap-1"><Copy size={14}/>Copy link</button>
        <a href={`https://wa.me/?text=${encodeURIComponent(`Please pay ₹${res.total} for your Rescigo bags (${res.invoice_no}): ${url}`)}`}
           target="_blank" rel="noreferrer" className="h-10 px-4 rounded-lg bg-[#25D366] text-white text-sm inline-flex items-center" data-testid="store-whatsapp">WhatsApp</a>
      </div>
      <button onClick={onNew} className="w-full h-11 rounded-lg bg-[#0B2B66] text-white font-semibold" data-testid="store-new-sale">New sale</button>
    </div>
  );
}

function StoreSummary({ s }) {
  const tile = (label, a, b, tone, id) => (
    <div className="rounded-lg border border-[#E5E2D9] bg-white p-2.5" data-testid={`store-summary-${id}`}>
      <div className="text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">{label}</div>
      <div className="text-lg font-bold font-mono" style={{ color: tone }}>{a}</div>
      <div className="text-[10px] text-[#5C5A55]">{b}</div>
    </div>
  );
  return (
    <div className="space-y-2" data-testid="store-summary">
      <div className="grid grid-cols-3 gap-2">
        {tile("In stock", s.in_stock_packets, `${s.in_stock_bags} bags`, "#0B2B66", "stock")}
        {tile("Sold", s.sold_packets, `${s.sold_bags} bags`, "#7A2E18", "sold")}
        {tile("Returned", s.returned_packets, `${s.returned_bags} bags`, "#5C5A55", "returned")}
      </div>
      {s.in_stock_packets === 0 && (
        <div className="p-3 rounded-lg bg-[#FDF2E9] text-xs text-[#7A2E18]" data-testid="store-summary-empty">
          0 packets in stock · {s.sold_packets} sold ({s.sold_bags} bags). Ask the office to allot new stock.
        </div>
      )}
      {(s.recent_sales || []).length > 0 && (
        <details className="rounded-lg border border-[#E5E2D9] bg-white" data-testid="store-recent-sales">
          <summary className="px-3 py-2 text-xs font-semibold cursor-pointer">Recent sales ({s.recent_sales.length})</summary>
          {s.recent_sales.map(r => (
            <div key={r.challan_no} className="px-3 py-1.5 border-t border-[#F0ECE3] text-[11px] flex justify-between gap-2">
              <span className="truncate">{r.customer_name} · {r.ranges || ""}</span>
              <span className="font-mono shrink-0">{r.count} · ₹{Number(r.total_cost || 0).toFixed(0)}</span>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}

export default function StaffStore() {
  const [packets, setPackets] = useState([]);
  const [picked, setPicked] = useState([]);
  const [customer, setCustomer] = useState(null);
  const [scan, setScan] = useState(null); // "customer" | "bag"
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [summary, setSummary] = useState(null);
  const load = () => {
    staffApi.get("/staff-app/store/packets").then(r => setPackets(r.data || [])).catch(e => toast.error(formatStaffErr(e)));
    staffApi.get("/staff-app/store/summary").then(r => setSummary(r.data)).catch(() => {});
  };
  useEffect(() => { load(); }, []);

  const toggle = (id) => setPicked(p => (p.includes(id) ? p.filter(x => x !== id) : [...p, id]));
  const onCode = async (code) => {
    const kind = scan;
    setScan(null);
    if (kind === "customer") {
      const r = await staffApi.get(`/staff-app/customers/search?q=${encodeURIComponent(code)}`).catch(() => null);
      const c = r?.data?.[0];
      c ? setCustomer(c) : toast.error(`No customer found for ${code}`);
    } else {
      try {
        const r = await staffApi.get(`/staff-app/store/resolve?code=${encodeURIComponent(code)}`);
        setPicked(p => (p.includes(r.data.id) ? p : [...p, r.data.id]));
        toast.success(`Packet ${r.data.first_code} → ${r.data.last_code} added`);
      } catch (e) { toast.error(formatStaffErr(e)); }
    }
  };
  const chosen = packets.filter(p => picked.includes(p.id));
  const bags = chosen.reduce((a, p) => a + p.count, 0);
  const gross = (p) => p.count * p.price_per_bag * (p.gst_inclusive === false ? 1 + (p.gst_rate || 0) / 100 : 1);
  const total = chosen.reduce((a, p) => a + gross(p), 0);
  const sell = async () => {
    setBusy(true);
    try {
      const r = await staffApi.post("/staff-app/store/sell", { customer_id: customer.id, packet_ids: picked });
      setRes(r.data); setPicked([]); load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  if (res) return <div className="p-4"><PaymentResult res={res} onNew={() => { setRes(null); setCustomer(null); }}/></div>;
  return (
    <div className="p-4 pb-28 space-y-4" data-testid="staff-store">
      <div className="flex items-center gap-2 text-lg font-bold"><Storefront size={22} color="#0B2B66"/>Bag store</div>
      {summary && <StoreSummary s={summary}/>}
      <section className="space-y-2"><div className="text-xs uppercase tracking-[0.16em] text-[#5C5A55]">1 · Customer</div>
        <CustomerPicker customer={customer} setCustomer={setCustomer} onScan={() => setScan("customer")}/></section>
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="text-xs uppercase tracking-[0.16em] text-[#5C5A55]">2 · Packets in your stock ({packets.length})</div>
          <button onClick={() => setScan("bag")} className="h-8 px-3 rounded-lg border border-[#E5E2D9] text-xs inline-flex items-center gap-1" data-testid="store-scan-packet">
            <QrCode size={14}/>Scan bag</button>
        </div>
        {packets.length === 0 && <div className="text-sm text-[#8A8780] italic">No packets assigned to you yet.</div>}
        {packets.map(p => (
          <button key={p.id} onClick={() => toggle(p.id)} data-testid={`store-packet-${p.id}`}
                  className={`w-full flex items-center gap-3 p-3 rounded-lg border text-left ${picked.includes(p.id) ? "border-[#0B2B66] bg-[#EEF3FB]" : "border-[#E5E2D9]"}`}>
            <span className={`h-5 w-5 rounded border flex items-center justify-center ${picked.includes(p.id) ? "bg-[#0B2B66] border-[#0B2B66] text-white" : "border-[#B7B3A6]"}`}>
              {picked.includes(p.id) && <Check size={12}/>}</span>
            <span className="flex-1 text-sm"><b className="font-mono">{p.first_code} → {p.last_code}</b>
              <span className="block text-xs text-[#5C5A55]">{p.count} bags · {p.waste_category} · {(p.colour_code || "").toUpperCase()} · {p.packet_no}</span></span>
            <span className="font-mono text-sm">₹{gross(p).toFixed(0)}</span>
          </button>
        ))}
      </section>
      <div className="fixed bottom-16 left-0 right-0 p-3 bg-white border-t border-[#E5E2D9]">
        <div className="text-xs text-[#5C5A55] mb-2" data-testid="store-selection-total">{chosen.length} packet(s) · {bags} bags · <b className="text-[#1A1A1A]">₹{total.toFixed(2)}</b></div>
        <button onClick={sell} disabled={busy || !customer || !chosen.length} data-testid="store-sell"
                className="w-full h-12 rounded-lg bg-[#0B2B66] text-white font-semibold disabled:opacity-40">
          {busy ? "Creating…" : "Create delivery challan & payment link"}</button>
      </div>
      {scan && <Scanner onCode={onCode} onClose={() => setScan(null)}/>}
    </div>
  );
}
