import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Truck, Gear, CalendarCheck, ShieldCheck, Headset, Tag, ArrowsClockwise, Cube, SealCheck, Biohazard,
  HandGrabbing, Virus, TShirt, Heartbeat, DotsThree, Package, FileText, Percent, UserCircle, Pill, FirstAid,
  Bone, Drop, Wind, Bandaids, Flask, CloudArrowUp, ShoppingCartSimple, MapPin, Lifebuoy, CircleNotch,
} from "@phosphor-icons/react";
import { custApi } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";
import RxUploadSheet, { RxThumb } from "../../../components/RxUploadSheet";
import { RxStatus } from "../../../components/RxStatus";
import {
  Hero, FeatureStrip, SectionHead, PictureTile, IconTile, PromoBanner, ActionRow, ListLink,
  SearchBar, ProductCard, ART,
} from "./HubUI";

const RENTAL = "/me/services/equipment_rental";
const STORE = "/me/services/biohazard_store";
const PHARMA = "/me/services/pharmacy";

function useShop(subcategory, type) {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  useEffect(() => {
    setRows(null);
    custApi.get("/me/shop/products", { params: { subcategory, type, q: q || undefined, limit: q ? 24 : 8 } })
      .then((r) => setRows(r.data.products || [])).catch(() => setRows([]));
  }, [subcategory, type, q]);
  return { rows, q, setQ };
}

function ProductRail({ rows, q, empty, testid }) {
  if (rows === null) return <div className="px-5 py-6 text-[13px] text-[#6B7280] flex items-center gap-2"><CircleNotch className="animate-spin"/>Loading products…</div>;
  if (!rows.length) return <div className="mx-4 rounded-2xl bg-[#F9FAFB] p-5 text-center text-[13px] text-[#6B7280]" data-testid={`${testid}-empty`}>{q ? `No products match “${q}”.` : empty}</div>;
  return (
    <div className="px-4 flex gap-3 overflow-x-auto snap-x pb-2 -mb-2 [scrollbar-width:none]" data-testid={testid}>
      {rows.map((p) => <ProductCard key={p.id} p={p}/>)}
    </div>
  );
}

export function MeRentals() {
  const cats = [
    ["rent_bed", "Hospital Beds", "red"], ["rent_wheelchair", "Wheelchairs", "orange"], ["rent_concentrator", "Oxygen Concentrators", "blue"],
    ["rent_cylinder", "Oxygen Cylinders", "red"], ["rent_monitor", "Patient Monitors", "blue"], ["rent_infusion", "Infusion Pumps", "purple"],
    ["rent_suction", "Suction Machines", "orange"], ["rent_nebulizer", "Nebulizers", "purple"],
  ];
  const shop = useShop("equipment_rental", "rental");
  return (
    <div className="font-body pb-6" data-testid="me-rentals">
      <div className="px-4 pt-2"><BackButton testid="rentals-back"/></div>
      <Hero testid="rentals-hero" t1="Medical Equipment" t2="Rentals Made Easy" img={ART("hero_rentals")}
            sub="Rent hospital-grade equipment at affordable rates with home delivery, setup and support."/>
      <FeatureStrip testid="rentals-features" items={[
        { icon: Truck, label: "Home\nDelivery" }, { icon: Gear, label: "Installation\n& Setup" }, { icon: CalendarCheck, label: "Flexible\nRental Plans" },
        { icon: ShieldCheck, label: "Well-Maintained\n& Sanitized" }, { icon: Headset, label: "Support\n& Assistance" }]}/>
      <SectionHead title="Browse Rental Categories" to={RENTAL} testid="rentals-view-all"/>
      <div className="px-4 grid grid-cols-4 gap-2" data-testid="rentals-categories">
        {cats.map(([img, label, tone]) => <PictureTile key={img} to={RENTAL} img={ART(img)} label={label} tone={tone} testid={`rentals-cat-${img}`}/>)}
      </div>
      {shop.rows?.length > 0 && (<><SectionHead title="Available to Rent" to={RENTAL}/><ProductRail rows={shop.rows} q="" testid="rentals-products"/></>)}
      <PromoBanner testid="rentals-plans" icon={Tag} title="Flexible Rental Plans" text="Daily, Weekly or Monthly rentals with easy booking and quick delivery."
                   cta="Book a Rental Now" to={RENTAL}/>
      <SectionHead title="My Rentals"/>
      <ActionRow testid="rentals-mine" items={[
        { to: "/me/orders?category=equipment_rental", icon: CalendarCheck, label: "My Rental\nBookings", testid: "rentals-my-bookings" },
        { to: "/me/orders?category=equipment_rental", icon: ArrowsClockwise, label: "Renew\nRental", testid: "rentals-renew" },
        { to: "/me/customer-care", icon: Cube, label: "Return\nEquipment", testid: "rentals-return" },
        { to: "/me/chat", icon: Headset, label: "Rental\nSupport", testid: "rentals-support" }]}/>
    </div>
  );
}

export function MeCareStore() {
  const shop = useShop("biohazard_store,equipment_sale", "sale");
  const cats = [
    [Biohazard, "Biohazard\nBags", "#E11D2E", "#FFF1F2"], [HandGrabbing, "Gloves\n(PPE)", "#7C3AED", "#F5F3FF"],
    [Virus, "Masks &\nRespirators", "#2563EB", "#EFF6FF"], [TShirt, "Apparel\n(Gowns, Kits)", "#16A34A", "#ECFDF5"],
    [Heartbeat, "Medical\nEquipment", "#EA580C", "#FFF7ED"], [DotsThree, "More\nCategories", "#7C3AED", "#F5F3FF"]];
  return (
    <div className="font-body pb-6" data-testid="me-care-store">
      <div className="px-4 pt-2"><BackButton testid="store-back"/></div>
      <Hero testid="store-hero" t1="Medical & Hygiene" t2="Supplies Store" img={ART("hero_store")} sub="Biohazard bags, PPE, disposables, medical devices and more."/>
      <SearchBar testid="store-search" placeholder="Search for biohazard bags, gloves, masks…" onSearch={shop.setQ}/>
      <div className="px-4 mt-4 grid grid-cols-3 min-[400px]:grid-cols-6 gap-2" data-testid="store-categories">
        {cats.map(([Icon, label, c, bg]) => <IconTile key={label} to={STORE} icon={Icon} label={label} color={c} bg={bg} testid={`store-cat-${label.split("\n")[0].toLowerCase().replace(/\W+/g, "-").replace(/-+$/, "")}`}/>)}
      </div>
      {!shop.q && <PromoBanner testid="store-essentials" title="Essential Hygiene &" t2="Safety Supplies" text="Reliable, compliant and ready for your facility." cta="Shop Now" to={STORE} img={ART("banner_essentials")}/>}
      <SectionHead title={shop.q ? `Results for “${shop.q}”` : "Popular Products"} to={STORE} testid="store-view-all"/>
      <ProductRail rows={shop.rows} q={shop.q} empty="Products will appear here once our store partners add them." testid="store-products"/>
      <div className="mt-5"><FeatureStrip testid="store-trust" items={[
        { icon: ShieldCheck, label: "Genuine\nProducts" }, { icon: SealCheck, label: "Quality\nAssured" },
        { icon: Truck, label: "Reliable\nDelivery" }, { icon: Headset, label: "Support &\nReturns" }]}/></div>
      <div className="px-4 mt-4 space-y-2.5">
        <ListLink to="/me/orders" icon={Package} title="My Orders" note="Track orders, invoices and re-orders" testid="store-my-orders"/>
        <ListLink to="/me/customer-care" icon={FileText} title="Bulk / Institutional Orders" note="For hospitals, clinics and labs" testid="store-bulk"/>
      </div>
    </div>
  );
}

function MyPrescriptions({ refresh }) {
  const [rows, setRows] = useState([]);
  useEffect(() => { custApi.get("/me/prescriptions").then((r) => setRows(r.data.prescriptions || [])).catch(() => setRows([])); }, [refresh]);
  if (!rows.length) return null;
  return (<>
    <SectionHead title="My Prescriptions"/>
    <div className="px-4 space-y-2" data-testid="pharmacy-my-rx">
      {rows.slice(0, 5).map((rx) => (
        <div key={rx.id} className="rounded-[18px] bg-white border border-[#F1EFEC] shadow-[0_4px_14px_rgba(17,24,39,0.05)] p-2.5 flex items-center gap-3" data-testid={`pharmacy-rx-${rx.id}`}>
          <RxThumb rx={rx} className="w-14 h-14 rounded-xl shrink-0"/>
          <div className="flex-1 min-w-0">
            <div className="text-[13px] font-semibold text-[#0B1340] truncate">{rx.patient_name} · {rx.doctor_name}</div>
            <div className="text-[11px] text-[#6B7280]">{rx.rx_no} · {new Date(rx.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}{rx.order_no ? ` · ${rx.order_no}` : ""}</div>
            {rx.reply_note && <div className="text-[11px] text-[#14532D] mt-0.5 line-clamp-2">Pharmacy: {rx.reply_note}{rx.quote_amount != null ? ` · ₹${rx.quote_amount}` : ""}</div>}
          </div>
          {["draft", "submitted", "quoted", "rejected"].includes(rx.status) && !rx.order_id
            ? <Link to={`/me/care/prescription/${rx.id}`} className={`text-[11px] font-semibold px-2.5 py-1 rounded-full ${rx.status === "quoted" ? "bg-[#DC2626] text-white" : "border border-[#DC2626] text-[#DC2626]"}`} data-testid={`pharmacy-rx-open-${rx.id}`}>{rx.status === "quoted" ? "Review & pay" : "Order"}</Link>
            : <RxStatus s={rx.status}/>}
        </div>
      ))}
    </div>
  </>);
}

export function MePharmacy() {
  const shop = useShop("pharmacy", "sale");
  const [rxOn, setRxOn] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => { custApi.get("/me/prescriptions/settings").then((r) => setRxOn(!!r.data.enabled)).catch(() => setRxOn(false)); }, []);
  const openRx = rxOn ? () => setSheet(true) : undefined;
  const cats = [
    [Pill, "Prescription\nMedicines", "#E11D2E"], [FirstAid, "OTC\nMedicines", "#0D9488"], [Bone, "Pain &\nJoint Care", "#2563EB"],
    [Heartbeat, "Diabetes\nCare", "#E11D2E"], [Drop, "BP &\nHeart", "#2563EB"], [Wind, "Respiratory\nCare", "#DB2777"],
    [Flask, "Digestive\nCare", "#EA580C"], [Bandaids, "Vitamins", "#F59E0B"], [HandGrabbing, "Personal\nCare", "#C026D3"],
    [DotsThree, "More\nCategories", "#E11D2E"]];
  return (
    <div className="font-body pb-6" data-testid="me-pharmacy">
      <div className="px-4 pt-2"><BackButton testid="pharmacy-back"/></div>
      <Hero testid="pharmacy-hero" t1="Rescigo" t2="Pharmacy" img={ART("hero_pharmacy")}
            sub="Order genuine medicines, health essentials and wellness products, with convenience and trust."/>
      <FeatureStrip tint testid="pharmacy-features" items={[
        { icon: ShieldCheck, label: "Genuine\nMedicines" }, { icon: Truck, label: "Home\nDelivery" },
        { icon: Percent, label: "Great\nOffers" }, { icon: UserCircle, label: "Pharmacist\nSupport" }]}/>
      <SearchBar testid="pharmacy-search" placeholder="Search medicines, health products or brands…" onSearch={shop.setQ}/>
      {shop.q ? (<>
        <SectionHead title={`Results for “${shop.q}”`}/>
        <ProductRail rows={shop.rows} q={shop.q} testid="pharmacy-results"/>
      </>) : (<>
        <SectionHead title="Shop by Category" to={PHARMA} testid="pharmacy-view-all"/>
        <div className="px-4 grid grid-cols-5 gap-2" data-testid="pharmacy-categories">
          {cats.map(([Icon, label, c]) => <IconTile key={label} to={PHARMA} icon={Icon} label={label} color={c} testid={`pharmacy-cat-${label.split("\n")[0].toLowerCase().replace(/\W+/g, "-").replace(/-+$/, "")}`}/>)}
        </div>
        {shop.rows?.length > 0 && (<><SectionHead title="Popular Medicines" to={PHARMA}/><ProductRail rows={shop.rows} q="" testid="pharmacy-products"/></>)}
      </>)}
      {rxOn && <PromoBanner testid="pharmacy-refill" title="Refill Your Medicines" t2="Easily" text="Upload your prescription and get your medicines delivered at home."
                   cta="Upload Prescription" onClick={openRx} img={ART("banner_refill")}/>}
      <SectionHead title="Quick Actions"/>
      <div className="px-4 grid grid-cols-5 gap-2" data-testid="pharmacy-quick">
        {rxOn && <IconTile onClick={openRx} icon={CloudArrowUp} label={"Upload\nPrescription"} testid="pharmacy-qa-upload"/>}
        <IconTile to="/me/orders" icon={ArrowsClockwise} label={"Refill\nMedicines"} testid="pharmacy-qa-refill"/>
        <IconTile to="/me/orders" icon={ShoppingCartSimple} label={"Order\nAgain"} testid="pharmacy-qa-again"/>
        <IconTile to="/me/orders" icon={MapPin} label={"Track\nOrder"} testid="pharmacy-qa-track"/>
        <IconTile to="/me/chat" icon={Lifebuoy} label={"Need\nHelp?"} testid="pharmacy-qa-help"/>
      </div>
      {rxOn && <MyPrescriptions refresh={tick}/>}
      {sheet && <RxUploadSheet onClose={() => setSheet(false)} onDone={() => { setSheet(false); setTick((t) => t + 1); }}/>}
    </div>
  );
}
