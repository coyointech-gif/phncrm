import { IdentificationCard, Globe, UserCircle, House, Users, VideoCamera, Gear, UserPlus, Storefront, ShoppingBag, Truck, FirstAid, Package, Cube, ClipboardText, Flask } from "@phosphor-icons/react";

export const doctorNav = (d) => d?.role === "op_desk"
  ? [{ to: "/service-partner/care", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/care/queue", label: "Patient Queue", icon: Users }]
  : [{ to: "/service-partner/care", label: "Dashboard", icon: House, end: true },
     { to: "/service-partner/care/profile", label: "My Practice", icon: IdentificationCard },
     { to: "/service-partner/care/queue", label: "OP Queue", icon: Users },
     { to: "/service-partner/care/video", label: "Video Consultations", icon: VideoCamera, badge: d?.stats?.unread_chats },
     { to: "/service-partner/health", label: "Practice Settings", icon: Gear },
     { to: "/service-partner/care/staff", label: "Staff Management", icon: UserPlus },
     { to: "/service-partner/orders", label: "Orders", icon: Storefront },
     { to: "/service-partner/website", label: "Website & Domain", icon: Globe },
     { to: "/service-partner/profile", label: "My Profile", icon: UserCircle }];

export const pharmacyNav = [{ to: "/service-partner/rx-quotes", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/orders", label: "Order Management", icon: Package },
  { to: "/service-partner/listings", label: "Inventory", icon: Cube }, { to: "/service-partner/deliveries", label: "Deliveries", icon: Truck }, { to: "/service-partner/website", label: "Website & Domain", icon: Globe }, { to: "/service-partner/profile", label: "Business Profile", icon: Gear }];

export const labNav = [{ to: "/service-partner/lab", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/health", label: "Test Requests", icon: ClipboardText },
  { to: "/service-partner/listings", label: "Lab Tests", icon: Flask }, { to: "/service-partner/orders", label: "Orders", icon: ClipboardText }, { to: "/service-partner/website", label: "Website & Domain", icon: Globe }, { to: "/service-partner/profile", label: "Business Profile", icon: Gear }];

export const genericNav = (p) => [
  { to: "/service-partner/dashboard", label: "Dashboard", icon: House, end: true },
  { to: "/service-partner/orders", label: "Orders", icon: ShoppingBag },
  { to: "/service-partner/listings", label: p?.category === "health" ? "Services & Listings" : "Listings", icon: Storefront },
  { to: "/service-partner/deliveries", label: "Deliveries", icon: Truck },
  ...(p?.category === "health" ? [{ to: "/service-partner/health", label: "Bookings & Schedule", icon: FirstAid }] : []),
  { to: "/service-partner/website", label: "Website & Domain", icon: Globe },
  { to: "/service-partner/profile", label: "Business Profile", icon: Gear },
];

export const navFor = (p, role) => p?.subcategory === "doctor" ? doctorNav({ role }) : p?.subcategory === "pharmacy" ? pharmacyNav : p?.subcategory === "lab" ? labNav : genericNav(p);
export const subFor = (p, role) => role === "op_desk" ? "Clinic OP Desk" : p?.subcategory === "doctor" ? "Doctor Workspace" : p?.subcategory === "pharmacy" ? "Pharmacy Partner Portal"
  : p?.subcategory === "lab" ? "Laboratory Partner" : `${String(p?.subcategory || p?.category || "Service").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} Partner`;
