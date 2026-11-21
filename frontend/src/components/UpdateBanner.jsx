import { useEffect, useState } from "react";

// Detects a newer deployed build (index.html points at a different main.*.js) and offers a reload.
const currentMain = () => [...document.scripts].map(s => s.src).find(s => /\/static\/js\/main\.[\w]+\.js/.test(s));

export function UpdateBanner() {
  const [stale, setStale] = useState(false);
  useEffect(() => {
    const mine = currentMain();
    if (!mine) return undefined;
    const check = async () => {
      if (document.hidden) return;
      try {
        const html = await (await fetch(`/index.html?v=${Date.now()}`, { cache: "no-store" })).text();
        const m = html.match(/\/static\/js\/main\.[\w]+\.js/);
        if (m && !mine.endsWith(m[0])) setStale(true);
      } catch { /* offline */ }
    };
    check();
    const t = setInterval(check, 5 * 60 * 1000);
    document.addEventListener("visibilitychange", check);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", check); };
  }, []);
  if (!stale) return null;
  return (
    <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-[100] bg-[#1A1A1A] text-white text-sm rounded-full shadow-xl pl-4 pr-1.5 py-1.5 flex items-center gap-3"
         data-testid="update-banner">
      A new version of Rescigo is available.
      <button onClick={() => window.location.reload()} data-testid="update-banner-reload"
              className="h-8 px-4 rounded-full bg-[#2D5A27] font-semibold hover:bg-[#3A7333]">Update now</button>
    </div>
  );
}
