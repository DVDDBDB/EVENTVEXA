import axios from "axios";
import { API_URL } from "../config";

let authToken = null;
export const setAuthToken = (t) => { authToken = t; };

const api = axios.create({ baseURL: `${API_URL}/api`, timeout: 60000 });

api.interceptors.request.use((cfg) => {
  if (authToken) cfg.headers.Authorization = `Bearer ${authToken}`;
  return cfg;
});

export function apiErr(e) {
  const d = e?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x?.msg || JSON.stringify(x)).join(" ");
  if (d && typeof d === "object") return d.message || d.msg || JSON.stringify(d);
  return e?.message || "Network error";
}

export default api;
