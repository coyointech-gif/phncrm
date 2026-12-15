import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const KEY = "rescigo_partner_token";

export const partnerApi = axios.create({ baseURL: API });
partnerApi.interceptors.request.use((cfg) => {
  const t = localStorage.getItem(KEY);
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

partnerApi.interceptors.response.use((r) => r, (e) => {
  const d = e?.response?.data?.detail;
  if (e?.response?.status === 403 && typeof d === "string" && d.startsWith("PASSWORD_CHANGE_REQUIRED") && !window.location.pathname.endsWith("/change-password")) {
    window.location.assign("/service-partner/change-password");
  }
  const path = window.location.pathname;
  if (e?.response?.status === 401 && localStorage.getItem(KEY) && path.startsWith("/service-partner") && !path.endsWith("/login")) {
    localStorage.removeItem(KEY);
    sessionStorage.setItem("rescigo_partner_session_msg", typeof d === "string" ? d : "Your session ended — please log in again");
    window.location.assign("/service-partner/login");
  }
  return Promise.reject(e);
});

export const setPartnerToken = (t) => localStorage.setItem(KEY, t);
export const getPartnerToken = () => localStorage.getItem(KEY);
export const clearPartnerToken = () => localStorage.removeItem(KEY);
export const isPartnerAuthed = () => !!localStorage.getItem(KEY);

export function fmtPartnerErr(e) {
  const d = e?.response?.data?.detail;
  if (Array.isArray(d)) return d.map(x => x?.msg || JSON.stringify(x)).join("; ");
  return (typeof d === "string" ? d.replace(/^PASSWORD_CHANGE_REQUIRED: /, "") : d) || e?.message || "Request failed";
}
