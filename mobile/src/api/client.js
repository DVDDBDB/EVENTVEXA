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
  if (e?.response?.status === 502) {
    const url = e?.config?.url || "";
    const data = typeof e?.config?.data === "string" ? e.config.data : "";
    const isOtpDelivery = url.includes("/auth/register")
      || url.includes("/auth/resend-otp")
      || url.includes("/auth/login")
      || url.includes("/auth/forgot-password")
      || url.includes("/auth/change-contact/request")
      || url.includes("/auth/mobile/request")
      || url.includes("/auth/mobile/signup")
      || url.includes("/organizer/onboarding/mobile/request");
    if (!isOtpDelivery) {
      const detail = e?.response?.data?.detail;
      if (detail) return typeof detail === "string" ? detail : JSON.stringify(detail);
      return "Service temporarily unavailable. Please try again.";
    }
    const isSms = url.includes("/mobile/")
      || url.includes("/organizer/onboarding/mobile")
      || data.includes('"field":"mobile"');
    return isSms
      ? "Unable to send OTP SMS. Please try again."
      : "Unable to send OTP email. Please try again.";
  }
  const d = e?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x?.msg || JSON.stringify(x)).join(" ");
  if (d && typeof d === "object") return d.message || d.msg || JSON.stringify(d);
  return e?.message || "Network error";
}

export default api;
