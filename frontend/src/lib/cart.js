import { useEffect, useState } from "react";

const KEY = "rescigo_cart";
const EVT = "rescigo:cart";

const read = () => {
  try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch { return []; }
};
const write = (lines) => {
  localStorage.setItem(KEY, JSON.stringify(lines));
  window.dispatchEvent(new CustomEvent(EVT));
};

export const cart = {
  add(product, qty = 1) {
    const lines = read();
    const hit = lines.find((l) => l.product.id === product.id);
    const max = product.stock ?? Infinity;
    if (hit) hit.qty = Math.min(max, hit.qty + qty);
    else lines.push({ product, qty: Math.min(max, qty) });
    write(lines);
  },
  setQty(id, qty) {
    write(read().map((l) => (l.product.id === id ? { ...l, qty } : l)).filter((l) => l.qty > 0));
  },
  removePartner(pid) { write(read().filter((l) => l.product.partner_id !== pid)); },
  clear() { write([]); },
};

export function useCart() {
  const [lines, setLines] = useState(read);
  useEffect(() => {
    const on = () => setLines(read());
    window.addEventListener(EVT, on);
    window.addEventListener("storage", on);
    return () => { window.removeEventListener(EVT, on); window.removeEventListener("storage", on); };
  }, []);
  return { lines, count: lines.reduce((n, l) => n + l.qty, 0) };
}
