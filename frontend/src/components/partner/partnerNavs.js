import { CalendarDots, ArrowsClockwise, SealCheck, MagnifyingGlass, ShieldCheck, Pill, Wheelchair, IdentificationCard, Globe, UserCircle, House, Users, VideoCamera, Gear, UserPlus, Storefront, ShoppingBag, Truck, FirstAid, Package, Cube, ClipboardText, Flask, Money, Receipt, Browser } from "@phosphor-icons/react";

export const doctorNav = (d) => d?.role === "op_desk"
  ? [{ to: "/service-partner/care", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/care/queue", label: "Patient Queue", icon: Users }]
  : [{ to: "/service-partner/care", label: "Dashboard", icon: House, end: true },
     { to: "/service-partner/care/profile", label: "My Practice", icon: IdentificationCard },
     { to: "/service-partner/care/website", label: "My Public Website", icon: Browser },
     { to: "/service-partner/care/queue", label: "OP Queue", icon: Users },
     { to: "/service-partner/care/video", label: "Video Consultations", icon: VideoCamera, badge: d?.stats?.unread_chats },
     { to: "/service-partner/care/schedule", label: "My Schedule", icon: CalendarDots },
     { to: "/service-partner/care/followups", label: "Follow-ups", icon: ArrowsClockwise },
     { to: "/service-partner/care/verification", label: "Profile & Verification", icon: SealCheck },
     { to: "/service-partner/health", label: "Practice Settings", icon: Gear },
     { to: "/service-partner/care/staff", label: "Staff Management", icon: UserPlus },
     { to: "/service-partner/orders", label: "Orders", icon: Storefront },
     { to: "/service-partner/takings", label: "Daily Takings", icon: Money }, { to: "/service-partner/billing", label: "Billing Counter", icon: Receipt },
     { to: "/service-partner/website", label: "Website & Domain", icon: Globe },
     { to: "/service-partner/compliance", label: "Verification & Documents", icon: ShieldCheck },
     { to: "/service-partner/profile", label: "My Profile", icon: UserCircle }];

export const pharmacyNav = [{ to: "/service-partner/rx-quotes", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/rx-lookup", label: "Patient Prescriptions", icon: MagnifyingGlass }, { to: "/service-partner/orders", label: "Order Management", icon: Package }, { to: "/service-partner/takings", label: "Daily Takings", icon: Money }, { to: "/service-partner/billing", label: "Billing Counter", icon: Receipt },
  { to: "/service-partner/stock", label: "Medicine Stock", icon: Pill }, { to: "/service-partner/listings", label: "Shop Listings", icon: Cube }, { to: "/service-partner/compliance", label: "Verification & Documents", icon: ShieldCheck }, { to: "/service-partner/deliveries", label: "Deliveries", icon: Truck }, { to: "/service-partner/website", label: "Website & Domain", icon: Globe }, { to: "/service-partner/profile", label: "Business Profile", icon: Gear }];

export const labNav = [{ to: "/service-partner/lab", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/rx-lookup", label: "Patient Prescriptions", icon: MagnifyingGlass }, { to: "/service-partner/health", label: "Test Requests", icon: ClipboardText },
  { to: "/service-partner/listings", label: "Lab Tests", icon: Flask }, { to: "/service-partner/takings", label: "Daily Takings", icon: Money }, { to: "/service-partner/billing", label: "Billing Counter", icon: Receipt }, { to: "/service-partner/orders", label: "Orders", icon: ClipboardText }, { to: "/service-partner/compliance", label: "Verification & Documents", icon: ShieldCheck }, { to: "/service-partner/website", label: "Website & Domain", icon: Globe }, { to: "/service-partner/profile", label: "Business Profile", icon: Gear }];

export const genericNav = (p) => [
  { to: "/service-partner/dashboard", label: "Dashboard", icon: House, end: true },
  { to: "/service-partner/orders", label: "Orders", icon: ShoppingBag },
  { to: "/service-partner/listings", label: p?.category === "health" ? "Services & Listings" : "Listings", icon: Storefront },
  { to: "/service-partner/deliveries", label: "Deliveries", icon: Truck },
  ...(p?.category === "health" ? [{ to: "/service-partner/health", label: "Bookings & Schedule", icon: FirstAid }] : []),
  ...(["equipment_sale", "equipment_rental", "rental_delivery"].includes(p?.subcategory) ? [{ to: "/service-partner/equipment", label: "Equipment Units", icon: Wheelchair }] : []),
  ...(p?.subcategory === "medicine_delivery" ? [{ to: "/service-partner/stock", label: "Medicine Stock", icon: Pill }] : []),
  { to: "/service-partner/compliance", label: "Verification & Documents", icon: ShieldCheck },
  { to: "/service-partner/website", label: "Website & Domain", icon: Globe },
  { to: "/service-partner/profile", label: "Business Profile", icon: Gear },
];

export const navFor = (p, role) => p?.subcategory === "doctor" ? doctorNav({ role }) : p?.subcategory === "pharmacy" ? pharmacyNav : p?.subcategory === "lab" ? labNav : genericNav(p);
export const subFor = (p, role) => role === "op_desk" ? "Clinic OP Desk" : p?.subcategory === "doctor" ? "Doctor Workspace" : p?.subcategory === "pharmacy" ? "Pharmacy Partner Portal"
  : p?.subcategory === "lab" ? "Laboratory Partner" : `${String(p?.subcategory || p?.category || "Service").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} Partner`;
