import React from "react";
import { Helmet } from "react-helmet-async";

// Canonical production domain — every page canonicalises here so preview
// deployments never accidentally rank.
export const PROD_ORIGIN = "https://www.rescigo.in";

const DEFAULTS = {
  siteName: "Rescigo Health",
  defaultTitle: "Rescigo Health · Biomedical waste collection & Smart civic services",
  defaultDescription:
    "Rescigo delivers CPCB-compliant biomedical waste collection, sanitary-napkin & diaper disposal, expired-medicine pickup and health services across Kerala — Trivandrum, Kochi, Kottayam and 12+ cities.",
  defaultImage: `${PROD_ORIGIN}/brand/og-cover.jpg`,
  twitter: "@rescigo",
};

/**
 * SEO — drop-in meta + Open Graph + Twitter + optional JSON-LD.
 * Use once per top-level marketing page.
 */
export default function SEO({
  title,
  description,
  path = "/",
  image,
  noIndex = false,
  keywords,
  jsonLd,                     // Object OR array of JSON-LD objects
  breadcrumbs,                // [{name, path}] — added as BreadcrumbList
}) {
  const fullTitle = title
    ? `${title} · ${DEFAULTS.siteName}`
    : DEFAULTS.defaultTitle;
  const desc = description || DEFAULTS.defaultDescription;
  const url = `${PROD_ORIGIN}${path}`;
  const img = image || DEFAULTS.defaultImage;

  const scripts = [];
  if (breadcrumbs && breadcrumbs.length) {
    scripts.push({
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: breadcrumbs.map((b, i) => ({
        "@type": "ListItem",
        position: i + 1,
        name: b.name,
        item: `${PROD_ORIGIN}${b.path}`,
      })),
    });
  }
  if (jsonLd) {
    if (Array.isArray(jsonLd)) scripts.push(...jsonLd);
    else scripts.push(jsonLd);
  }

  return (
    <Helmet>
      <title>{fullTitle}</title>
      <meta name="description" content={desc}/>
      {keywords && <meta name="keywords" content={keywords}/>}
      <link rel="canonical" href={url}/>
      {noIndex ? (
        <meta name="robots" content="noindex, nofollow"/>
      ) : (
        <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1"/>
      )}

      {/* Open Graph */}
      <meta property="og:type" content="website"/>
      <meta property="og:site_name" content={DEFAULTS.siteName}/>
      <meta property="og:title" content={fullTitle}/>
      <meta property="og:description" content={desc}/>
      <meta property="og:url" content={url}/>
      <meta property="og:image" content={img}/>
      <meta property="og:locale" content="en_IN"/>

      {/* Twitter */}
      <meta name="twitter:card" content="summary_large_image"/>
      <meta name="twitter:site" content={DEFAULTS.twitter}/>
      <meta name="twitter:title" content={fullTitle}/>
      <meta name="twitter:description" content={desc}/>
      <meta name="twitter:image" content={img}/>

      {scripts.map((s, i) => (
        <script key={i} type="application/ld+json">
          {JSON.stringify(s)}
        </script>
      ))}
    </Helmet>
  );
}

// ============================================================
// Common structured-data snippets
// ============================================================

/** Emit a LocalBusiness entry per branch — keeps map & knowledge-panel
 *  potential open in each city. */
export const CITY_BRANCHES = [
  {
    slug: "trivandrum",
    name: "Rescigo Health — Trivandrum",
    city: "Thiruvananthapuram",
    aliases: ["Trivandrum", "Thiruvananthapuram", "TVM"],
    region: "Kerala",
    postal: "695001",
    street: "Rescigo Head Office, Trivandrum",
    phone: "+91-70259-67117",
    email: "hello@rescigo.in",
    lat: 8.5241, lng: 76.9366,
  },
  {
    slug: "kochi",
    name: "Rescigo Health — Kochi",
    city: "Kochi",
    aliases: ["Kochi", "Ernakulam", "Cochin"],
    region: "Kerala",
    postal: "682001",
    street: "Rescigo Kochi Branch",
    phone: "+91-70259-67117",
    email: "kochi@rescigo.in",
    lat: 9.9312, lng: 76.2673,
  },
  {
    slug: "kottayam",
    name: "Rescigo Health — Kottayam",
    city: "Kottayam",
    aliases: ["Kottayam"],
    region: "Kerala",
    postal: "686001",
    street: "Rescigo Kottayam Branch",
    phone: "+91-70259-67117",
    email: "kottayam@rescigo.in",
    lat: 9.5916, lng: 76.5222,
  },
];

export function organizationSchema() {
  return {
    "@context": "https://schema.org",
    "@type": "Organization",
    "@id": `${PROD_ORIGIN}/#organization`,
    "name": "Rescigo Health",
    "url": PROD_ORIGIN,
    "logo": `${PROD_ORIGIN}/brand/rescigo-logo.png`,
    "description":
      "Rescigo — Kerala's leading biomedical, sanitary and diaper waste collection service for homes, healthcare institutions and civic bodies. CPCB/BMW 2016 compliant.",
    "sameAs": [
      "https://www.facebook.com/rescigo",
      "https://www.instagram.com/rescigo",
      "https://www.linkedin.com/company/rescigo",
    ],
    "contactPoint": [{
      "@type": "ContactPoint",
      "telephone": "+91-70259-67117",
      "contactType": "customer service",
      "areaServed": "IN",
      "availableLanguage": ["English", "Malayalam", "Hindi"],
    }],
    "founder": {
      "@type": "Person",
      "name": "Lekshmi Manjunath",
    },
  };
}

export function localBusinessSchema(branch) {
  return {
    "@context": "https://schema.org",
    "@type": "LocalBusiness",
    "@id": `${PROD_ORIGIN}/branches/${branch.slug}#business`,
    "name": branch.name,
    "image": `${PROD_ORIGIN}/brand/og-cover.jpg`,
    "url": `${PROD_ORIGIN}/services/biomedical-waste-collection/${branch.slug}`,
    "telephone": branch.phone,
    "email": branch.email,
    "priceRange": "₹₹",
    "address": {
      "@type": "PostalAddress",
      "streetAddress": branch.street,
      "addressLocality": branch.city,
      "addressRegion": branch.region,
      "postalCode": branch.postal,
      "addressCountry": "IN",
    },
    "geo": { "@type": "GeoCoordinates",
              "latitude": branch.lat, "longitude": branch.lng },
    "areaServed": [branch.city, branch.region, "India"],
    "openingHoursSpecification": [{
      "@type": "OpeningHoursSpecification",
      "dayOfWeek": ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"],
      "opens": "08:00", "closes": "20:00",
    }],
  };
}

export function serviceSchema({ name, description, path, areaServed, provider }) {
  return {
    "@context": "https://schema.org",
    "@type": "Service",
    "name": name,
    "description": description,
    "url": `${PROD_ORIGIN}${path}`,
    "provider": { "@type": "Organization", "name": provider || "Rescigo Health",
                   "url": PROD_ORIGIN },
    "areaServed": Array.isArray(areaServed) ? areaServed.map(a =>
      ({ "@type": "AdministrativeArea", "name": a })) : areaServed,
    "serviceType": name,
  };
}

export function faqSchema(faqs) {
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "mainEntity": faqs.map(f => ({
      "@type": "Question",
      "name": f.q,
      "acceptedAnswer": { "@type": "Answer", "text": f.a },
    })),
  };
}
