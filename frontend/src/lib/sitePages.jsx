import React, { createContext, useContext, useEffect, useState } from "react";
import axios from "axios";

const Ctx = createContext({ enabled: {}, ready: false });

export function SitePagesProvider({ children }) {
  const [enabled, setEnabled] = useState({});
  const [ready, setReady] = useState(false);
  useEffect(() => {
    axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/public/site-pages`)
      .then(r => setEnabled(r.data || {}))
      .catch(() => setEnabled({}))
      .finally(() => setReady(true));
  }, []);
  return <Ctx.Provider value={{ enabled, ready }}>{children}</Ctx.Provider>;
}

export const useSitePages = () => useContext(Ctx);

/** Returns true if the page at `path` should be rendered/linked. Defaults to
 *  true while the config is still loading, so first-paint is not blocked. */
export function useIsPageEnabled(path) {
  const { enabled, ready } = useSitePages();
  if (!ready) return true;
  if (!(path in enabled)) return true;
  return !!enabled[path];
}
