import axios from "axios";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
export const API_BASE = `${BACKEND_URL}/api`;

export const api = axios.create({
  baseURL: API_BASE,
  timeout: 20000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("rescigo_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (r) => r,
  (err) => {
    const path = window.location.pathname;
    const skipRedirect = path.startsWith("/adentry") ||
                         path.startsWith("/register") ||
                         path.startsWith("/gov/login") ||
                         path.startsWith("/me/login") ||
                         path.startsWith("/staff-app/login") ||
                         path === "/" ||
                         path === "/government";
    if (err?.response?.status === 401 && !skipRedirect) {
      localStorage.removeItem("rescigo_token");
      localStorage.removeItem("rescigo_user");
      window.location.href = "/adentry";
    }
    return Promise.reject(err);
  }
);

export function formatApiError(err) {
  const d = err?.response?.data?.detail;
  if (!d) return err?.message || "Something went wrong.";
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map(e => e?.msg || JSON.stringify(e)).join("; ");
  return String(d);
}
