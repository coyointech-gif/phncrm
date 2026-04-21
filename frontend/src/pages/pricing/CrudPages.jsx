import React from "react";
import CrudPage from "../common/CrudPage";

export const ServicesPage = () => (
  <CrudPage schema={{
    title: "Service Types", subtitle: "Service & Pricing", path: "/services",
    columns: [
      { key: "name", label: "Name" },
      { key: "type", label: "Type", render: (r) => <span className="px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] bg-[#D4E0D1] text-[#1A3317] rounded">{r.type}</span> },
      { key: "base_charge", label: "Base ₹", render: (r) => <span className="font-mono">₹{Number(r.base_charge).toFixed(2)}</span> },
      { key: "status", label: "Status" },
    ],
    fields: [
      { key: "name", label: "Name", type: "text", required: true },
      { key: "type", label: "Type", type: "select",
        options: [{ value: "regular", label: "Regular" }, { value: "emergency", label: "Emergency" }, { value: "drop", label: "Drop" }] },
      { key: "base_charge", label: "Base charge ₹", type: "number", required: true },
      { key: "status", label: "Status", type: "select",
        options: [{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }] },
    ],
  }}/>
);

export const WasteTypesPage = () => (
  <CrudPage schema={{
    title: "Waste Types", subtitle: "Service & Pricing", path: "/waste-types",
    columns: [
      { key: "category", label: "Category" },
      { key: "subcategory", label: "Subcategory" },
      { key: "waste_name", label: "Name" },
      { key: "rate_per_kg", label: "Rate/kg", render: (r) => <span className="font-mono">₹{Number(r.rate_per_kg).toFixed(2)}</span> },
      { key: "co2_factor", label: "CO₂ factor", render: (r) => <span className="font-mono text-[#2D5A27]">{Number(r.co2_factor).toFixed(2)}</span> },
    ],
    fields: [
      { key: "category", label: "Category", type: "text", required: true },
      { key: "subcategory", label: "Subcategory", type: "text" },
      { key: "waste_name", label: "Waste name", type: "text", required: true },
      { key: "rate_per_kg", label: "Rate per kg ₹", type: "number", required: true },
      { key: "co2_factor", label: "CO₂ factor (kg saved per kg)", type: "number" },
    ],
  }}/>
);

export const ChargesPage = () => (
  <CrudPage schema={{
    title: "Extra Charges", subtitle: "Service & Pricing", path: "/charges",
    columns: [
      { key: "type", label: "Type" },
      { key: "amount", label: "Amount ₹", render: (r) => <span className="font-mono">₹{Number(r.amount).toFixed(2)}</span> },
      { key: "description", label: "Description" },
    ],
    fields: [
      { key: "type", label: "Type", type: "text", required: true },
      { key: "amount", label: "Amount ₹", type: "number", required: true },
      { key: "description", label: "Description", type: "text" },
    ],
  }}/>
);

export const ProductsPage = () => (
  <CrudPage schema={{
    title: "Products", subtitle: "Service & Pricing", path: "/products",
    columns: [
      { key: "name", label: "Name" },
      { key: "price", label: "Price", render: (r) => <span className="font-mono">₹{Number(r.price).toFixed(2)}</span> },
      { key: "stock", label: "Stock" },
    ],
    fields: [
      { key: "name", label: "Name", type: "text", required: true },
      { key: "price", label: "Price ₹", type: "number", required: true },
      { key: "stock", label: "Stock", type: "number" },
    ],
  }}/>
);
