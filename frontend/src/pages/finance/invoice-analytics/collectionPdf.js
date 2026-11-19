import { jsPDF } from "jspdf";
import autoTable from "jspdf-autotable";
import QRCode from "qrcode";
import { dmy } from "../../../lib/dates";

const rs = (v) => `Rs. ${Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const ebillUrl = (b) => b.ebill_url || `${window.location.origin}/ebill/${b.invoice_no}`;
export const mapUrl = (c) => (c.lat && c.lng ? `https://www.google.com/maps/search/?api=1&query=${c.lat},${c.lng}`
  : `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent([c.address, c.ward, c.lsgd].filter(Boolean).join(", "))}`);

// `print` = a window opened synchronously in the click handler (avoids popup blockers), or false to download.
export async function collectionSheetPdf(d, customers, f, print = false) {
  const doc = new jsPDF();
  const W = doc.internal.pageSize.getWidth(), H = doc.internal.pageSize.getHeight();
  doc.setFillColor(210, 50, 71); doc.rect(0, 0, W, 20, "F");
  doc.setTextColor(255); doc.setFontSize(14); doc.text("Rescigo Health · Payment collection sheet", 10, 9);
  doc.setFontSize(9); doc.text(`Staff: ${d.staff}`, 10, 16);
  doc.text(`Bills dated ${dmy(f.from)} to ${dmy(f.to)} · printed ${new Date().toLocaleString("en-IN")}`, W - 10, 16, { align: "right" });
  doc.setTextColor(30);
  const t = { customers: customers.length, bills: customers.reduce((s, c) => s + c.bills.length, 0),
    due: customers.reduce((s, c) => s + c.due, 0), wallet: customers.reduce((s, c) => s + c.wallet_balance, 0) };
  autoTable(doc, { startY: 24, head: [["Customers", "Bills", "Total due", "Wallet balance (total)"]],
    body: [[t.customers, t.bills, rs(t.due), rs(t.wallet)]], theme: "grid",
    styles: { fontSize: 9, halign: "center" }, headStyles: { fillColor: [26, 26, 26] }, margin: { left: 10, right: 10 } });
  let y = doc.lastAutoTable.finalY + 6;
  for (const [n, c] of customers.entries()) {
    if (y > H - 60) { doc.addPage(); y = 12; }
    const qrs = await Promise.all(c.bills.map(b => QRCode.toDataURL(ebillUrl(b), { margin: 0, width: 120 })));
    doc.setDrawColor(229, 226, 217); doc.setFillColor(247, 246, 242); doc.roundedRect(10, y, W - 20, 30, 2, 2, "FD");
    doc.setFontSize(11); doc.setFont(undefined, "bold");
    doc.text(`${n + 1}. ${c.name}${c.customer_code ? `  (${c.customer_code})` : ""}`, 13, y + 6);
    doc.setFont(undefined, "normal"); doc.setFontSize(8.5);
    doc.text(`Phone: ${c.phone || "-"}${c.alt_phone ? ` / ${c.alt_phone}` : ""}`, 13, y + 11);
    doc.text(`LSGD: ${c.lsgd || "-"}   Ward: ${c.ward || "-"}`, 13, y + 15.5);
    doc.text(doc.splitTextToSize(`Address: ${[c.address, c.landmark].filter(Boolean).join(", ") || "-"}`, W - 120).slice(0, 2), 13, y + 20);
    doc.setTextColor(26, 115, 232); doc.textWithLink("Open in Google Maps", 13, y + 28, { url: mapUrl(c) }); doc.setTextColor(30);
    doc.setFontSize(9);
    doc.text(`Total due: ${rs(c.due)}`, W - 14, y + 8, { align: "right" });
    doc.text(`Wallet: ${rs(c.wallet_balance)}`, W - 14, y + 13, { align: "right" });
    doc.text(`Bills: ${c.bills.length}`, W - 14, y + 18, { align: "right" });
    autoTable(doc, {
      startY: y + 31, head: [["Invoice", "Invoice date", "Service date", "Bill total", "Due", "Scan to pay"]],
      body: c.bills.map((b, i) => [b.invoice_no, dmy(b.date), dmy(b.service_date), rs(b.total), rs(b.due), { content: "", qr: qrs[i] }]),
      styles: { fontSize: 8, cellPadding: 1.2, valign: "middle" }, headStyles: { fillColor: [92, 90, 85] },
      bodyStyles: { minCellHeight: 20 },
      columnStyles: { 3: { halign: "right" }, 4: { halign: "right", fontStyle: "bold" }, 5: { cellWidth: 22 } },
      margin: { left: 10, right: 10 },
      didDrawCell: (h) => {
        const img = h.section === "body" && h.column.index === 5 && h.cell.raw && h.cell.raw.qr;
        if (img) doc.addImage(img, "PNG", h.cell.x + 2.5, h.cell.y + 1.5, 17, 17);
      },
    });
    y = doc.lastAutoTable.finalY + 6;
  }
  const name = `collection-sheet_${String(d.staff).replace(/\s+/g, "-")}_${f.from}_to_${f.to}.pdf`;
  if (print && print.location) { doc.autoPrint(); print.location.href = doc.output("bloburl"); } else doc.save(name);
}
