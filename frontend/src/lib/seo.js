import { useEffect } from "react";

/**
 * useJsonLd — injects a JSON-LD schema.org <script> tag into document.head,
 * scoped to the component lifecycle. Removes on unmount to prevent stale
 * markup on the client-side router.
 *
 * Usage:
 *   useJsonLd({ "@context": "https://schema.org", "@type": "Article", ... });
 */
export function useJsonLd(data, key = "default") {
  useEffect(() => {
    if (!data) return;
    const id = `jsonld-${key}`;
    let el = document.getElementById(id);
    if (!el) {
      el = document.createElement("script");
      el.type = "application/ld+json";
      el.id = id;
      document.head.appendChild(el);
    }
    el.textContent = JSON.stringify(data);
    return () => {
      const stale = document.getElementById(id);
      if (stale) stale.remove();
    };
  }, [JSON.stringify(data), key]);
}

/**
 * useMeta — updates document.title + meta description + og/twitter tags.
 * Restores previous title on unmount.
 */
export function useMeta({ title, description, image, url } = {}) {
  useEffect(() => {
    const prevTitle = document.title;
    if (title) document.title = title;
    const setMeta = (selector, attr, value) => {
      if (!value) return;
      let el = document.querySelector(selector);
      if (!el) {
        el = document.createElement("meta");
        const [key, val] = selector.replace(/[[\]"]/g, "").split("=");
        el.setAttribute(key, val);
        document.head.appendChild(el);
      }
      el.setAttribute(attr, value);
    };
    setMeta('meta[name="description"]', "content", description);
    setMeta('meta[property="og:title"]', "content", title);
    setMeta('meta[property="og:description"]', "content", description);
    setMeta('meta[property="og:image"]', "content", image);
    setMeta('meta[property="og:url"]', "content", url);
    setMeta('meta[property="og:type"]', "content", "article");
    setMeta('meta[name="twitter:card"]', "content", image ? "summary_large_image" : "summary");
    setMeta('meta[name="twitter:title"]', "content", title);
    setMeta('meta[name="twitter:description"]', "content", description);
    setMeta('meta[name="twitter:image"]', "content", image);
    return () => { document.title = prevTitle; };
  }, [title, description, image, url]);
}

export const ORG_SCHEMA = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: "Rescigo Health",
  legalName: "Rescigo Health Private Limited",
  url: "https://rescigo.in",
  logo: "https://rescigo.in/brand/rescigo-logo.png",
  description:
    "India's enterprise-grade waste intelligence, compliance, and public-health infrastructure platform for governments, enterprises, and healthcare facilities.",
  foundingDate: "2023",
  areaServed: { "@type": "Country", name: "India" },
  sameAs: [
    "https://www.linkedin.com/company/rescigo-health",
    "https://twitter.com/rescigohealth",
  ],
  contactPoint: [
    {
      "@type": "ContactPoint",
      contactType: "customer service",
      email: "hello@rescigo.health",
      availableLanguage: ["English", "Malayalam", "Hindi"],
    },
    {
      "@type": "ContactPoint",
      contactType: "investor relations",
      email: "investors@rescigo.health",
    },
    {
      "@type": "ContactPoint",
      contactType: "security",
      email: "security@rescigo.health",
    },
  ],
  address: {
    "@type": "PostalAddress",
    addressCountry: "IN",
    addressRegion: "Kerala",
    addressLocality: "Kochi",
  },
};

export function publicationSchema(p, fullUrl) {
  if (!p) return null;
  const isReport = p.kind === "white_paper" || p.kind === "research" || p.kind === "csr_report";
  const type = isReport ? "Report" : "BlogPosting";
  return {
    "@context": "https://schema.org",
    "@type": type,
    headline: p.seo_title || p.title,
    alternativeHeadline: p.subtitle || undefined,
    description: p.seo_description || p.summary,
    image: p.cover_url || undefined,
    datePublished: p.published_at,
    dateModified: p.updated_at || p.published_at,
    author: p.author
      ? { "@type": "Person", name: p.author }
      : { "@type": "Organization", name: "Rescigo Health" },
    publisher: {
      "@type": "Organization",
      name: "Rescigo Health",
      logo: {
        "@type": "ImageObject",
        url: "https://rescigo.in/brand/rescigo-logo.png",
      },
    },
    mainEntityOfPage: {
      "@type": "WebPage",
      "@id": fullUrl,
    },
    keywords: p.seo_keywords || p.category,
    articleSection: p.category || undefined,
    ...(isReport && p.pdf_url ? { url: p.pdf_url } : {}),
  };
}

export function breadcrumbSchema(items) {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: items.map((i, idx) => ({
      "@type": "ListItem",
      position: idx + 1,
      name: i.name,
      item: i.url,
    })),
  };
}

export function collectionSchema({ name, description, url, items }) {
  return {
    "@context": "https://schema.org",
    "@type": "CollectionPage",
    name,
    description,
    url,
    hasPart: (items || []).slice(0, 20).map(p => ({
      "@type": p.kind === "newsroom" ? "BlogPosting" : "Report",
      headline: p.title,
      description: p.summary,
      datePublished: p.published_at,
      url: `${url}/${p.slug}`,
      image: p.cover_url || undefined,
    })),
  };
}
