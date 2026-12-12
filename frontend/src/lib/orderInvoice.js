// Printable invoice for a shop / pharmacy order (opens the browser print dialog; "Save as PDF" works too).
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function printOrderInvoice(o) {
  const pharmacy = o.partner_subcategory === "pharmacy" || !!o.prescription;
  const rx = o.prescription;
  const rows = (o.items || []).map((it, i) => `<tr><td>${i + 1}</td><td>${esc(it.name)}</td><td class="r">${it.qty}</td>
    <td class="r">${inr(it.type === "rental" ? it.rate_used : it.unit_price)}</td><td class="r">${inr(it.line_total)}</td></tr>`).join("");
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(o.order_no)} invoice</title><style>
    body{font-family:Arial,sans-serif;color:#111;margin:32px;font-size:13px} h1{margin:0;font-size:22px;color:#E11D2E}
    .muted{color:#666} table{width:100%;border-collapse:collapse;margin-top:16px} th,td{border-bottom:1px solid #eee;padding:8px;text-align:left}
    th{background:#FFF1F2} .r{text-align:right} .box{border:1px solid #eee;border-radius:8px;padding:10px 12px;margin-top:14px}
    .grid{display:flex;gap:24px;justify-content:space-between} .tot td{font-weight:bold;font-size:15px}</style></head><body>
    <div class="grid"><div><h1>${pharmacy ? "Pharmacy Invoice" : "Order Invoice"}</h1><div class="muted">${esc(o.partner_name)}</div></div>
      <div class="r"><b>${esc(o.order_no)}</b><div class="muted">${new Date(o.created_at).toLocaleString("en-IN")}</div></div></div>
    <div class="box"><b>Billed to:</b> ${esc(o.customer_name)} · ${esc(o.customer_phone)}<br/><span class="muted">${esc(o.delivery_address)}</span></div>
    ${rx ? `<div class="box"><b>Prescription ${esc(rx.rx_no)}</b><br/>Patient: ${esc(rx.patient_name)}${rx.patient_age ? `, ${rx.patient_age} yrs` : ""}<br/>Doctor: ${esc(rx.doctor_name)}</div>` : ""}
    <table><thead><tr><th>#</th><th>Item</th><th class="r">Qty</th><th class="r">Rate</th><th class="r">Amount</th></tr></thead><tbody>${rows}</tbody>
    <tfoot><tr><td colspan="4" class="r">Subtotal</td><td class="r">${inr(o.subtotal)}</td></tr>
    ${o.deposit_total > 0 ? `<tr><td colspan="4" class="r">Refundable deposit</td><td class="r">${inr(o.deposit_total)}</td></tr>` : ""}
    <tr class="tot"><td colspan="4" class="r">Total</td><td class="r">${inr(o.total)}</td></tr></tfoot></table>
    <p class="muted">Payment: ${esc(String(o.payment_method || "").toUpperCase())} · ${esc(o.payment_status)}</p>
    <script>window.onload=()=>window.print()</script></body></html>`;
  const w = window.open("", "_blank");
  if (!w) return false;
  w.document.write(html); w.document.close();
  return true;
}
