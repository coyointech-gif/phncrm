/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { toast } from "sonner";
import {
  Leaf, Pill, Wheelchair, FirstAid, Stethoscope, TestTube, Truck, Warning,
  ArrowRight, MagnifyingGlass, MapPin, Clock, Phone, Storefront,
  ArrowLeft, House, Sparkle,
} from "@phosphor-icons/react";

// Icon map keyed by tile.icon string from backend
const ICONS = {
  Leaf, Pill, Wheelchair, FirstAid, Stethoscope, TestTube,
  Ambulance: Truck, Warning,
};

const CAT_COLOR = {
  retail: "#0B2B66",
  health: "#2D5A27",
  delivery: "#C25D38",
};

// ====================================================================
//  Hub: /me/services  — six tiles
// ====================================================================
export function MeServicesHub() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    custApi.get("/me/services-overview")
      .then((r) => setData(r.data))
      .catch((e) => setErr(e?.response?.data?.detail || "Could not load services"));
  }, []);

  if (err) return <Empty msg={err}/>;
  if (!data) return <Skeleton/>;

  return (
    <div className="space-y-5" data-testid="me-services">
      <header>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">
          Rescigo · Services
        </div>
        <h1 className="font-heading text-3xl text-[#1A1A1A] mt-1">
          Everything you need <span className="italic text-[#2D5A27]">in one place.</span>
        </h1>
        <p className="text-sm text-[#5C5A55] mt-1.5 max-w-xl">
          From waste pickups to medicine delivery and ambulance — book trusted
          partners near you, all from one account.
        </p>
      </header>

      <section className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
        {(data.tiles || []).map((t) => <ServiceTile key={t.key} tile={t}/>)}
      </section>

      <footer className="text-[11px] text-[#8A8780] italic">
        Don't see a service you need? <Link to="/contact" className="underline">Let us know</Link> — we're constantly adding partners.
      </footer>
    </div>
  );
}

function ServiceTile({ tile }) {
  const Icon = ICONS[tile.icon] || Storefront;
  const count = tile.available_count;
  const isWaste = tile.key === "waste";
  const to = isWaste
    ? "/me/bookings"
    : `/me/services/${tile.subcategory}`;
  const unavailable = !isWaste && count === 0;
  return (
    <Link to={unavailable ? "#" : to}
          data-testid={`service-tile-${tile.key}`}
          onClick={(e) => unavailable && e.preventDefault()}
          className={`group bg-white border rounded-xl p-4 transition flex flex-col gap-3 relative overflow-hidden ${
            unavailable
              ? "border-[#F0ECE3] opacity-60 cursor-not-allowed"
              : "border-[#E5E2D9] hover:border-[#2D5A27] hover:shadow-sm"
          }`}>
      <div className="absolute -right-4 -top-4 opacity-5 group-hover:opacity-10 transition">
        <Icon size={80} weight="duotone"/>
      </div>
      <div className="w-9 h-9 rounded-md grid place-items-center bg-[#F0F7EE] text-[#2D5A27]">
        <Icon size={16} weight="duotone"/>
      </div>
      <div className="relative">
        <div className="font-heading text-base text-[#1A1A1A] leading-tight">{tile.label}</div>
        <div className="text-[11px] text-[#5C5A55] mt-1 leading-snug">{tile.blurb}</div>
      </div>
      <div className="flex items-center justify-between mt-auto pt-2 border-t border-[#F0ECE3]">
        {isWaste ? (
          <span className="text-[10px] uppercase tracking-[0.18em] text-[#2D5A27] font-medium">
            <Sparkle size={9} weight="fill" className="inline mr-1"/> Active
          </span>
        ) : count > 0 ? (
          <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">
            {count} partner{count > 1 ? "s" : ""} nearby
          </span>
        ) : (
          <span className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Coming soon</span>
        )}
        {!unavailable && <ArrowRight size={11} weight="bold" className="text-[#2D5A27] group-hover:translate-x-0.5 transition"/>}
      </div>
    </Link>
  );
}

// ====================================================================
//  Subcategory list: /me/services/:subcategory
// ====================================================================
export function MeServicePartners() {
  const { subcategory } = useParams();
  const [list, setList] = useState(null);
  const [q, setQ] = useState("");
  const [gps, setGps] = useState(null);
  const [tile, setTile] = useState(null);

  const load = async () => {
    try {
      const params = new URLSearchParams({ subcategory });
      if (q) params.set("q", q);
      if (gps) { params.set("near_lat", gps.lat); params.set("near_lng", gps.lng); }
      const r = await custApi.get(`/me/partners?${params}`);
      setList(r.data);
    } catch (e) { toast.error(e?.response?.data?.detail || "Failed to load partners"); }
  };
  useEffect(() => {
    custApi.get("/me/services-overview")
      .then(r => setTile((r.data.tiles || []).find(x => x.subcategory === subcategory)))
      .catch(() => {});
  }, [subcategory]);
  useEffect(() => { load(); }, [subcategory, gps]);

  const requestGps = () => {
    if (!navigator.geolocation) {
      toast.error("Geolocation not supported on this browser");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => setGps({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      (err) => toast.error(`Location denied: ${err.message}`),
    );
  };

  const onSearch = (e) => {
    e.preventDefault();
    load();
  };

  const TileIcon = ICONS[tile?.icon] || Storefront;
  const accent = CAT_COLOR[tile?.category] || "#2D5A27";

  return (
    <div className="space-y-5" data-testid="me-service-partners">
      <Link to="/me/services" className="inline-flex items-center gap-1 text-xs text-[#5C5A55] hover:text-[#2D5A27]">
        <ArrowLeft size={11}/> Back to all services
      </Link>

      <header className="flex items-start gap-3">
        <div className="w-11 h-11 rounded-lg grid place-items-center text-white"
              style={{ background: accent }}>
          <TileIcon size={18} weight="duotone"/>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">
            Rescigo · {tile ? capitalize(tile.category) : "Service"}
          </div>
          <h1 className="font-heading text-2xl text-[#1A1A1A]">
            {tile?.label || prettyLabel(subcategory)}
          </h1>
          {tile && <p className="text-xs text-[#5C5A55] mt-1">{tile.blurb}</p>}
        </div>
      </header>

      <form onSubmit={onSearch} className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[220px]">
          <MagnifyingGlass size={13} className="absolute left-3 top-3 text-[#8A8780]"/>
          <input value={q} onChange={(e) => setQ(e.target.value)} data-testid="partner-search"
                  placeholder="Search by partner name or business"
                  className="w-full h-10 pl-9 pr-3 border border-[#E5E2D9] rounded-md bg-white text-sm outline-none focus:border-[#2D5A27]"/>
        </div>
        <button type="submit"
                className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-xs font-medium">
          Search
        </button>
        <button type="button" onClick={requestGps} data-testid="use-location"
                className={`h-10 px-3 inline-flex items-center gap-1.5 rounded-md text-xs font-medium border ${
                  gps ? "border-[#2D5A27] text-[#2D5A27] bg-[#F0F7EE]"
                       : "border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2]"
                }`}>
          <MapPin size={11} weight={gps ? "fill" : "regular"}/>
          {gps ? "Sorting by nearest" : "Sort by nearest"}
        </button>
      </form>

      {!list ? <Skeleton/> : list.partners.length === 0 ? (
        <Empty msg="No partners listed in your area yet. Check back soon."/>
      ) : (
        <div className="grid sm:grid-cols-2 gap-3">
          {list.partners.map((p) => (
            <PartnerCard key={p.id} p={p} accent={accent}/>
          ))}
        </div>
      )}
    </div>
  );
}

function PartnerCard({ p, accent }) {
  const today = new Date().toLocaleDateString("en-US", { weekday: "short" }).slice(0, 3).toLowerCase();
  const isOpenToday = (p.days_open || []).map(d => d.slice(0, 3)).includes(today);
  return (
    <Link to={`/me/services/partner/${p.id}`}
          data-testid={`partner-card-${p.id}`}
          className="bg-white border border-[#E5E2D9] rounded-xl p-4 hover:border-[#2D5A27] hover:shadow-sm transition flex flex-col gap-2 group">
      <div className="flex items-start gap-3">
        <div className="w-10 h-10 rounded-md grid place-items-center text-white flex-none"
              style={{ background: accent }}>
          <Storefront size={14} weight="duotone"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-heading text-base text-[#1A1A1A] truncate group-hover:text-[#2D5A27]">{p.name}</div>
          {p.business_name && <div className="text-[11px] text-[#5C5A55] truncate">{p.business_name}</div>}
        </div>
        {p.distance_km != null && (
          <span className={`text-[10px] uppercase tracking-[0.15em] font-mono px-1.5 py-0.5 rounded ${
            p.in_radius ? "bg-[#D4E0D1] text-[#1A3317]" : "bg-[#F4C7B9] text-[#7A2E18]"
          }`}>
            {p.distance_km} km
          </span>
        )}
      </div>
      <div className="grid grid-cols-2 gap-y-1.5 text-[11px] text-[#5C5A55] mt-1">
        {p.address && (
          <div className="col-span-2 flex items-start gap-1.5">
            <MapPin size={10} className="mt-0.5 flex-none text-[#8A8780]"/>
            <span className="truncate">{p.address}</span>
          </div>
        )}
        {p.hours_open && (
          <div className="flex items-center gap-1.5">
            <Clock size={10} className="text-[#8A8780]"/>
            <span>{p.hours_open} – {p.hours_close}</span>
          </div>
        )}
        <div className="flex items-center gap-1.5">
          <Sparkle size={10} className={isOpenToday ? "text-[#2D5A27]" : "text-[#8A8780]"}/>
          <span>{isOpenToday ? "Open today" : "Closed today"}</span>
        </div>
      </div>
      <div className="flex items-center justify-between mt-1 pt-2 border-t border-[#F0ECE3]">
        <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">
          {prettyLabel(p.service_mode)}
        </span>
        <span className="inline-flex items-center gap-1 text-[11px] text-[#2D5A27] group-hover:translate-x-0.5 transition">
          View <ArrowRight size={11} weight="bold"/>
        </span>
      </div>
    </Link>
  );
}

// ====================================================================
//  Partner detail: /me/services/partner/:id
// ====================================================================
export function MePartnerDetail() {
  const { id } = useParams();
  const [p, setP] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    custApi.get(`/me/partners/${id}`)
      .then(r => setP(r.data))
      .catch(e => setErr(e?.response?.data?.detail || "Could not load partner"));
  }, [id]);

  if (err) return <Empty msg={err}/>;
  if (!p) return <Skeleton/>;
  const accent = CAT_COLOR[p.category] || "#2D5A27";

  return (
    <div className="space-y-5" data-testid="me-partner-detail">
      <Link to={`/me/services/${p.subcategory}`} className="inline-flex items-center gap-1 text-xs text-[#5C5A55] hover:text-[#2D5A27]">
        <ArrowLeft size={11}/> Back to {prettyLabel(p.subcategory)} partners
      </Link>

      <header className="bg-white rounded-xl border border-[#E5E2D9] p-6 relative overflow-hidden">
        <div className="absolute -right-12 -top-12 w-48 h-48 rounded-full opacity-5" style={{ background: accent }}/>
        <div className="relative flex items-start gap-4">
          <div className="w-14 h-14 rounded-lg grid place-items-center text-white" style={{ background: accent }}>
            <Storefront size={22} weight="duotone"/>
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">
              {capitalize(p.category)} · {prettyLabel(p.subcategory)}
            </div>
            <h1 className="font-heading text-3xl text-[#1A1A1A]">{p.name}</h1>
            {p.business_name && <p className="text-sm text-[#5C5A55]">{p.business_name}</p>}
          </div>
        </div>
        <dl className="mt-5 grid sm:grid-cols-2 gap-y-3 gap-x-6 text-sm relative">
          <Info icon={Phone} k="Phone" v={p.phone}/>
          <Info icon={MapPin} k="Address" v={p.address || "—"}/>
          <Info icon={Clock} k="Hours" v={p.hours_open ? `${p.hours_open} – ${p.hours_close}` : "Not specified"}/>
          <Info icon={House} k="Service mode" v={prettyLabel(p.service_mode)}/>
          <Info icon={MapPin} k="Coverage" v={`${p.service_radius_km} km radius`}/>
          <Info icon={Sparkle} k="Open days" v={(p.days_open || []).map(d => d[0].toUpperCase() + d.slice(1)).join(" · ") || "—"}/>
        </dl>
      </header>

      <section className="bg-[#F7F6F2] border border-[#E5E2D9] rounded-xl p-6">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">Booking</div>
        <h2 className="font-heading text-xl mt-1 text-[#1A1A1A]">Catalog & checkout coming soon</h2>
        <p className="text-sm text-[#5C5A55] mt-1.5 max-w-md">
          {p.name} is onboarded. Once their listings &amp; pricing go live (Phase 3),
          you'll be able to order, schedule, or rent directly from here.
        </p>
        <div className="mt-4 flex gap-2 flex-wrap">
          {p.phone && (
            <a href={`tel:${p.phone}`} data-testid="partner-call"
                className="inline-flex items-center gap-1.5 h-10 px-4 rounded-md text-xs font-medium border border-[#E5E2D9] bg-white hover:border-[#2D5A27]">
              <Phone size={11} weight="bold"/> Call partner directly
            </a>
          )}
          <Link to="/contact" className="inline-flex items-center gap-1.5 h-10 px-4 rounded-md text-xs font-medium bg-[#2D5A27] hover:bg-[#3A7033] text-white">
            Notify me on launch <ArrowRight size={11} weight="bold"/>
          </Link>
        </div>
      </section>
    </div>
  );
}

// ====================================================================
//  Shared
// ====================================================================
const Skeleton = () => (
  <div className="space-y-3">
    {[...Array(3)].map((_, i) => (
      <div key={i} className="h-20 bg-[#F0ECE3] rounded animate-pulse"/>
    ))}
  </div>
);
const Empty = ({ msg }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-xl p-8 text-center text-sm text-[#8A8780]">
    {msg}
  </div>
);
const Info = ({ icon: Icon, k, v }) => (
  <div className="flex items-start gap-2.5">
    <Icon size={13} className="mt-1 text-[#8A8780]"/>
    <div>
      <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">{k}</div>
      <div className="text-[#1A1A1A]">{v || "—"}</div>
    </div>
  </div>
);

function prettyLabel(s) {
  if (!s) return "";
  return s.split("_").map(w => w[0].toUpperCase() + w.slice(1)).join(" ");
}
function capitalize(s) {
  return s ? s[0].toUpperCase() + s.slice(1) : "";
}
