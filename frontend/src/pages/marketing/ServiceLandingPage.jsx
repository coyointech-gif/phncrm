/* eslint-disable react-hooks/exhaustive-deps */
/**
 * Dynamic SEO landing pages: /services/:serviceSlug[/:citySlug]
 *
 * Purpose: target long-tail city + service queries like
 *   "biomedical waste collection Trivandrum"
 *   "diaper waste disposal Kochi"
 *   "expired medicine disposal Kerala"
 * with dedicated URLs, unique meta, JSON-LD Service + LocalBusiness +
 * FAQPage, and a coherent conversion path (WhatsApp / Book service).
 */
import React from "react";
import { Link, useParams, Navigate } from "react-router-dom";
import { motion } from "framer-motion";
import {
  ArrowRight, WhatsappLogo, MapPin, ShieldCheck, Recycle, CheckCircle,
  Phone, Clock, Package, Truck,
} from "@phosphor-icons/react";
import { MarketingNav, MarketingFooter, Eyebrow, BTN_GREEN } from "./_shared";
import SEO, {
  PROD_ORIGIN, CITY_BRANCHES, organizationSchema, localBusinessSchema,
  serviceSchema, faqSchema,
} from "../../lib/seo";

// ============================================================
// Service catalogue — the primary keyword targets. Each service has
// its own SEO copy, FAQs and dedicated pillar page.
// ============================================================
export const SERVICES = {
  "biomedical-waste-collection": {
    name: "Biomedical Waste Collection",
    short: "biomedical waste collection",
    tagline: "CPCB & BMW-2016 compliant. Homes, clinics, labs.",
    heroTitle: "Biomedical waste collection service",
    metaKeywords:
      "biomedical waste collection, biomedical waste pickup, BMW disposal, biomedical waste management, CPCB compliant waste service",
    intro:
      "Rescigo runs Kerala's largest doorstep biomedical waste collection network for households, clinics, dental offices, diagnostic labs and small hospitals. Each pickup is logged, geo-tagged and disposed at a CPCB-authorised common bio-medical waste treatment facility (CBMWTF).",
    features: [
      "Colour-coded segregation (yellow / red / blue / white) as per BMW 2016",
      "Weekly or on-demand pickup, GPS-tracked pickup vehicle",
      "Digital consignment note & annual compliance certificate",
      "Serving 5,000+ households and 100+ healthcare institutions",
    ],
    icon: Recycle,
    faqs: [
      { q: "Is biomedical waste collection legally required at home?",
        a: "Yes — under CPCB & Kerala State Pollution Control Board rules, any household or facility generating BMW (used syringes, expired medicines, incontinence pads with medical content) must dispose it through an authorised collector. Rescigo handles the full compliance chain on your behalf." },
      { q: "How often does Rescigo collect biomedical waste?",
        a: "Home subscribers get a weekly pickup by default. Clinics and labs can opt for 2×/week or daily pickup based on volume." },
      { q: "Do you provide colour-coded bags & sharps containers?",
        a: "Yes — every subscription includes segregation bags (yellow, red, blue, white puncture-proof) and a sharps container refreshed at each pickup." },
      { q: "What happens to the waste after pickup?",
        a: "Waste is transported in dedicated BMW vehicles to a CPCB-authorised CBMWTF for autoclaving, shredding, deep-burial or incineration depending on category." },
    ],
    price: "Starts at ₹99/month for households",
  },
  "diaper-waste-disposal": {
    name: "Diaper Waste Disposal",
    short: "diaper waste disposal",
    tagline: "Baby & adult diapers — hygienic, doorstep pickup.",
    heroTitle: "Diaper waste disposal service",
    metaKeywords:
      "diaper waste disposal, adult diaper collection, baby diaper pickup, incontinence waste management",
    intro:
      "Used diapers (baby or adult) are classified as biomedical waste under Indian rules when they contain body fluids. Rescigo picks up sealed diaper waste in colour-coded bags on a schedule that fits your family — no more overflowing bins, no more smell, and full peace of mind on compliance.",
    features: [
      "Odour-locked pickup bags provided free of cost",
      "Weekly or twice-weekly frequency",
      "Discreet, uniformed collection staff",
      "Diapers dispatched to authorised incineration only",
    ],
    icon: Package,
    faqs: [
      { q: "Are diapers considered biomedical waste in India?",
        a: "Yes — soiled diapers containing body fluids fall under BMW category (yellow bag) per BMW 2016. Municipal solid-waste bins are not authorised for this category." },
      { q: "Do I need a separate bin at home?",
        a: "Rescigo provides a sealed diaper bag (odour-locked) at every pickup — you just tie it up and hand it over. No dedicated bin needed." },
      { q: "Is the service available in my city?",
        a: "Yes across Trivandrum, Kochi and Kottayam. Other Kerala LSGDs are added continuously — check availability at /register." },
    ],
    price: "Starts at ₹149/month for weekly pickup",
  },
  "sanitary-waste-disposal": {
    name: "Sanitary Waste Disposal",
    short: "sanitary napkin waste disposal",
    tagline: "Sanitary napkins & tampons collected discreetly.",
    heroTitle: "Sanitary napkin waste disposal",
    metaKeywords:
      "sanitary waste disposal, sanitary napkin disposal, menstrual waste collection, women's hygiene waste",
    intro:
      "Sanitary napkins and tampons are BMW yellow-bag waste and must be incinerated, not mixed with municipal garbage. Rescigo's sanitary waste programme picks up sealed napkin bags weekly, with 100% discreet handling.",
    features: [
      "Sealed odour-lock disposal bags at every pickup",
      "Weekly collection · fixed pickup time",
      "Disposed via CPCB-authorised incineration",
      "Available for homes, offices, girls' hostels & schools",
    ],
    icon: Package,
    faqs: [
      { q: "Why can't I throw sanitary pads in regular garbage?",
        a: "Under BMW 2016 rules, sanitary napkins with menstrual content are yellow-category BMW and must be incinerated, not landfilled with domestic garbage." },
      { q: "Does Rescigo serve offices and hostels?",
        a: "Yes — we run institutional plans for corporates, girls' hostels and residential schools with daily or twice-daily pickup." },
    ],
    price: "Starts at ₹99/month for homes",
  },
  "home-biomedical-waste-collection": {
    name: "Home Biomedical Waste Collection",
    short: "home biomedical waste collection",
    tagline: "For households with sick or elderly patients at home.",
    heroTitle: "Home biomedical waste collection",
    metaKeywords:
      "home biomedical waste collection, doorstep BMW pickup, household medical waste disposal, home healthcare waste",
    intro:
      "If you're caring for a family member at home — dialysis, diabetes injections, wound care, ostomy bags, catheters — the used medical items are biomedical waste and must be disposed through an authorised collector. Rescigo's Home BMW plan gives you compliant, doorstep pickup of all sharps, syringes and dressings.",
    features: [
      "Sharps container provided free",
      "Yellow + Red + Blue bags refreshed weekly",
      "Perfect for diabetes, dialysis, elderly home-care",
      "Digital pickup receipt after every visit",
    ],
    icon: Truck,
    faqs: [
      { q: "What items go into the home BMW bag?",
        a: "Used syringes and needles (sharps container), IV sets, gloves, wound dressings, catheters, ostomy bags, expired medicines and diagnostic-strip waste." },
      { q: "How do I subscribe?",
        a: "Sign up at /register — pick 'Home BMW plan' and we'll assign a route within 24 hours. Your first pickup happens within a week." },
    ],
    price: "Starts at ₹199/month",
  },
  "expired-medicine-disposal": {
    name: "Expired Medicine Disposal",
    short: "expired medicine disposal",
    tagline: "Safely dispose expired tablets, syrups, ointments.",
    heroTitle: "Expired medicine disposal service",
    metaKeywords:
      "expired medicine disposal, expired drug pickup, unused medicine collection, pharmaceutical waste disposal",
    intro:
      "Expired or unused medicines are hazardous — flushed pills contaminate water; landfilled tablets get picked up by animals or children. Rescigo collects expired medication (tablets, syrups, ointments, insulin pens) and routes them to CPCB-authorised incineration under the BMW 2016 framework.",
    features: [
      "Pickup from home, clinic or pharmacy",
      "All dosage forms accepted — tablets, liquids, ointments, injections",
      "Digital certificate for each disposal batch",
      "Free monthly disposal drives with select LSGDs",
    ],
    icon: Recycle,
    faqs: [
      { q: "Can I mix expired medicines with regular BMW waste?",
        a: "Yes — expired medicines fall under the same BMW yellow-bag category. Rescigo's regular biomedical pickup accepts them at no extra cost." },
      { q: "What about controlled substances or narcotics?",
        a: "Controlled substances require Drug Controller intervention. Contact us and we'll co-ordinate the pickup with the required authorities." },
    ],
    price: "Free with any Rescigo BMW plan",
  },
};

// ============================================================
// Cities — dynamic content per Kerala district. Aliases power keyword
// coverage (e.g. "Trivandrum" AND "Thiruvananthapuram").
// ============================================================
export const CITIES = {
  "trivandrum": {
    name: "Trivandrum",
    aliases: "Thiruvananthapuram, TVM",
    region: "Kerala",
    intro:
      "Rescigo runs Kerala's largest doorstep biomedical waste collection network from its Trivandrum HQ. We serve 15+ wards across Kazhakoottam, Sreekaryam, Pattom, Kowdiar, Vazhuthacaud and beyond.",
    branch: CITY_BRANCHES.find(b => b.slug === "trivandrum"),
  },
  "kochi": {
    name: "Kochi",
    aliases: "Ernakulam, Cochin",
    region: "Kerala",
    intro:
      "Rescigo's Kochi branch covers Ernakulam district — Panampilly Nagar, Kaloor, Edapally, Kakkanad, Fort Kochi and neighbourhoods. Weekly and on-demand pickup available.",
    branch: CITY_BRANCHES.find(b => b.slug === "kochi"),
  },
  "kottayam": {
    name: "Kottayam",
    aliases: "",
    region: "Kerala",
    intro:
      "Rescigo's Kottayam branch serves the city and adjoining LSGDs (Changanassery, Ettumanoor) with weekly biomedical, diaper and sanitary waste collection.",
    branch: CITY_BRANCHES.find(b => b.slug === "kottayam"),
  },
  "kerala": {
    name: "Kerala",
    aliases: "",
    region: "Kerala",
    intro:
      "Rescigo operates across Kerala — Trivandrum, Kochi, Kottayam and 12+ cities and municipalities. Every pickup is CPCB & BMW-2016 compliant, geo-tagged and dispatched to a Kerala State Pollution Control Board-authorised treatment facility.",
    branch: null,
  },
  "india": {
    name: "India",
    aliases: "",
    region: "India",
    intro:
      "Rescigo's India-wide compliance framework helps hospitals, clinics and homes stay BMW 2016 & CPCB compliant. Doorstep collection is currently live across Kerala with rollout planned to Karnataka and Tamil Nadu.",
    branch: null,
  },
};

// ============================================================
// The landing page
// ============================================================
export default function ServiceLandingPage() {
  const { serviceSlug, citySlug } = useParams();
  const service = SERVICES[serviceSlug];
  const city = CITIES[citySlug || "kerala"];

  if (!service) return <Navigate to="/" replace/>;

  // ============================================================
  // Copy & SEO strings
  // ============================================================
  const cityLabel = city.name;
  const pathBase = `/services/${serviceSlug}${citySlug ? `/${citySlug}` : ""}`;
  const title = citySlug
    ? `${service.name} in ${cityLabel}${city.aliases ? ` (${city.aliases})` : ""}`
    : `${service.name} · Kerala & India`;
  const description = citySlug
    ? `${service.name} in ${cityLabel} by Rescigo Health. CPCB & BMW-2016 compliant doorstep pickup for homes, clinics, labs and offices. Book online — starts ₹99/month.`
    : `${service.name} across Kerala by Rescigo. CPCB-compliant doorstep pickup with GPS-tracked vehicles, colour-coded segregation and annual compliance certificate.`;
  const keywords = `${service.metaKeywords}${citySlug ? `, ${service.short} ${cityLabel}${city.aliases ? `, ${service.short} ${city.aliases}` : ""}` : ""}, ${service.short} Kerala, ${service.short} India`;

  // JSON-LD stack — everything Google needs to place us in local + service KG.
  const jsonLd = [organizationSchema()];
  if (city.branch) jsonLd.push(localBusinessSchema(city.branch));
  jsonLd.push(serviceSchema({
    name: `${service.name}${citySlug ? ` in ${cityLabel}` : ""}`,
    description,
    path: pathBase,
    areaServed: citySlug ? [cityLabel, city.region, "India"] : ["Kerala", "India"],
  }));
  jsonLd.push(faqSchema(service.faqs));

  const breadcrumbs = [
    { name: "Home", path: "/" },
    { name: "Services", path: "/services" },
    { name: service.name, path: `/services/${serviceSlug}` },
  ];
  if (citySlug) breadcrumbs.push({ name: cityLabel, path: pathBase });

  const ServiceIcon = service.icon;
  const otherCities = Object.keys(CITIES).filter(c => c !== (citySlug || "kerala") && c !== "india");

  return (
    <div className="min-h-screen bg-white" data-testid="page-service-landing">
      <SEO title={title} description={description} path={pathBase}
            keywords={keywords} jsonLd={jsonLd} breadcrumbs={breadcrumbs}/>
      <MarketingNav/>

      {/* Hero */}
      <section className="relative pt-32 pb-16 overflow-hidden">
        <div aria-hidden className="absolute inset-0">
          <div className="absolute -top-32 -left-20 w-[420px] h-[420px] rounded-full opacity-20 blur-3xl"
                style={{ background: "radial-gradient(circle, #2D5A27 0%, transparent 60%)" }}/>
        </div>
        <div className="relative max-w-7xl mx-auto px-6 lg:px-12">
          <nav className="mb-4 text-xs text-slate-500" aria-label="Breadcrumb">
            {breadcrumbs.map((b, i) => (
              <span key={i}>
                {i > 0 && " › "}
                <Link to={b.path} className="hover:text-slate-900">{b.name}</Link>
              </span>
            ))}
          </nav>
          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
            <Eyebrow>{citySlug ? `Kerala · ${cityLabel}` : "Kerala & India"}</Eyebrow>
            <h1 className="font-heading text-4xl md:text-5xl lg:text-6xl mt-4 text-slate-900 leading-[1.05] max-w-4xl">
              {service.heroTitle}
              {citySlug && <> in <span className="italic text-[#2D5A27]">{cityLabel}</span></>}
            </h1>
            <p className="text-lg text-slate-600 mt-5 max-w-2xl leading-relaxed">
              {city.intro} {citySlug ? "" : service.tagline}
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link to="/register" data-testid="landing-cta-primary" className={BTN_GREEN}>
                Book service <ArrowRight size={14} weight="bold"/>
              </Link>
              <a href="https://wa.me/917025967117" target="_blank" rel="noreferrer"
                  data-testid="landing-cta-whatsapp"
                  className="inline-flex items-center gap-2 h-12 px-5 rounded-full border-2 border-[#25D366] text-[#128C7E] hover:bg-[#25D366]/10 text-sm font-medium">
                <WhatsappLogo size={16} weight="fill"/> WhatsApp us
              </a>
              <a href="tel:+917025967117" data-testid="landing-cta-call"
                  className="inline-flex items-center gap-2 h-12 px-5 rounded-full border border-slate-300 hover:bg-slate-50 text-sm font-medium text-slate-800">
                <Phone size={14} weight="bold"/> +91-70259-67117
              </a>
            </div>
            <div className="mt-6 flex flex-wrap gap-4 text-xs text-slate-500">
              <span className="inline-flex items-center gap-1.5"><ShieldCheck size={12} color="#2D5A27"/> CPCB Authorised</span>
              <span className="inline-flex items-center gap-1.5"><Clock size={12} color="#0B2B66"/> Weekly / on-demand</span>
              <span className="inline-flex items-center gap-1.5"><MapPin size={12} color="#7A2E18"/> {cityLabel} + 12 cities</span>
            </div>
          </motion.div>
        </div>
      </section>

      {/* Service intro */}
      <section className="py-16 bg-slate-50">
        <div className="max-w-5xl mx-auto px-6 lg:px-12 grid md:grid-cols-3 gap-8">
          <div className="md:col-span-1">
            <div className="w-14 h-14 rounded-xl bg-[#2D5A27] text-white grid place-items-center mb-3">
              <ServiceIcon size={22} weight="duotone"/>
            </div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-slate-500">Service</div>
            <div className="font-heading text-2xl mt-1 text-slate-900">{service.name}</div>
            <div className="text-sm text-[#2D5A27] mt-2 font-medium">{service.price}</div>
          </div>
          <div className="md:col-span-2 text-slate-600 leading-relaxed">
            <p>{service.intro}</p>
            <ul className="mt-5 space-y-2">
              {service.features.map((f, i) => (
                <li key={i} className="flex items-start gap-2 text-sm">
                  <CheckCircle size={16} weight="fill" color="#2D5A27" className="flex-none mt-0.5"/>
                  <span>{f}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* City coverage grid */}
      <section className="py-16 bg-white">
        <div className="max-w-5xl mx-auto px-6 lg:px-12">
          <Eyebrow>Coverage</Eyebrow>
          <h2 className="font-heading text-2xl md:text-3xl mt-3 text-slate-900">
            {service.name} — served across Kerala
          </h2>
          <div className="mt-6 grid grid-cols-2 md:grid-cols-3 gap-3">
            {otherCities.map(slug => (
              <Link key={slug} to={`/services/${serviceSlug}/${slug}`}
                     className={`p-4 rounded-xl border transition-all ${(slug === (citySlug || "kerala")) ? "border-[#2D5A27] bg-[#F4F8F2]" : "border-slate-200 hover:border-[#2D5A27] hover:shadow"}`}>
                <div className="text-sm font-medium text-slate-900">{CITIES[slug].name}</div>
                {CITIES[slug].aliases && (
                  <div className="text-[11px] text-slate-500 mt-0.5">{CITIES[slug].aliases}</div>
                )}
              </Link>
            ))}
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="py-16 bg-slate-50">
        <div className="max-w-4xl mx-auto px-6 lg:px-12">
          <Eyebrow>Frequently asked</Eyebrow>
          <h2 className="font-heading text-2xl md:text-3xl mt-3 text-slate-900">
            Everything you'd ask about {service.name.toLowerCase()}
          </h2>
          <dl className="mt-8 space-y-6">
            {service.faqs.map((f, i) => (
              <div key={i} className="bg-white border border-slate-200 rounded-xl p-5">
                <dt className="font-heading text-base text-slate-900">{f.q}</dt>
                <dd className="text-sm text-slate-600 mt-2 leading-relaxed">{f.a}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      {/* Related services */}
      <section className="py-16 bg-white">
        <div className="max-w-5xl mx-auto px-6 lg:px-12">
          <Eyebrow>Related services</Eyebrow>
          <div className="mt-6 grid md:grid-cols-3 gap-3">
            {Object.entries(SERVICES).filter(([k]) => k !== serviceSlug).slice(0, 3).map(([slug, s]) => (
              <Link key={slug} to={`/services/${slug}${citySlug ? `/${citySlug}` : ""}`}
                     className="p-5 rounded-xl border border-slate-200 hover:border-[#2D5A27] hover:shadow transition-all">
                <div className="font-heading text-base text-slate-900">{s.name}</div>
                <div className="text-xs text-slate-500 mt-1">{s.tagline}</div>
                <div className="text-xs text-[#2D5A27] mt-3 inline-flex items-center gap-1">
                  Explore <ArrowRight size={10} weight="bold"/>
                </div>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <MarketingFooter/>
    </div>
  );
}

// ============================================================
// Services hub — /services (index page)
// ============================================================
export function ServicesHub() {
  const jsonLd = [
    organizationSchema(),
    ...CITY_BRANCHES.map(localBusinessSchema),
  ];
  const breadcrumbs = [
    { name: "Home", path: "/" },
    { name: "Services", path: "/services" },
  ];
  return (
    <div className="min-h-screen bg-white" data-testid="page-services-hub">
      <SEO title="All services — Biomedical, Diaper, Sanitary waste"
            description="Rescigo services: biomedical waste collection, diaper disposal, sanitary napkin disposal, home BMW pickup and expired medicine disposal — across Kerala and India."
            path="/services"
            keywords="biomedical waste Kerala, diaper waste Kerala, sanitary waste Kerala, expired medicine disposal Kerala, home biomedical waste"
            jsonLd={jsonLd} breadcrumbs={breadcrumbs}/>
      <MarketingNav/>
      <section className="pt-32 pb-16 max-w-6xl mx-auto px-6 lg:px-12">
        <Eyebrow>Our services</Eyebrow>
        <h1 className="font-heading text-4xl md:text-5xl mt-4 text-slate-900 max-w-3xl leading-tight">
          CPCB-compliant waste collection <span className="italic text-[#2D5A27]">for every home in Kerala.</span>
        </h1>
        <p className="text-lg text-slate-600 mt-4 max-w-2xl">
          Pick a service — we'll route you to the compliance track that fits.
        </p>
        <div className="mt-10 grid md:grid-cols-2 lg:grid-cols-3 gap-4">
          {Object.entries(SERVICES).map(([slug, s]) => {
            const Icon = s.icon;
            return (
              <Link key={slug} to={`/services/${slug}`}
                     className="p-6 rounded-xl border border-slate-200 hover:border-[#2D5A27] hover:shadow-lg transition-all group">
                <div className="w-11 h-11 rounded-lg bg-[#2D5A27]/10 text-[#2D5A27] grid place-items-center mb-4 group-hover:bg-[#2D5A27] group-hover:text-white transition-colors">
                  <Icon size={20} weight="duotone"/>
                </div>
                <div className="font-heading text-lg text-slate-900">{s.name}</div>
                <div className="text-xs text-slate-500 mt-1">{s.tagline}</div>
                <div className="mt-3 text-xs text-[#2D5A27] inline-flex items-center gap-1">
                  Learn more <ArrowRight size={10} weight="bold"/>
                </div>
              </Link>
            );
          })}
        </div>
      </section>
      <MarketingFooter/>
    </div>
  );
}
