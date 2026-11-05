import React, { createContext, useContext, useEffect, useState, useCallback } from "react";
import * as SecureStore from "expo-secure-store";
import api, { setAuthToken } from "../api/client";
import { registerForPush } from "../lib/push";

const TOKEN_KEY = "eventra_token";
const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const persist = useCallback(async (t) => {
    setAuthToken(t || null);
    if (t) await SecureStore.setItemAsync(TOKEN_KEY, t);
    else await SecureStore.deleteItemAsync(TOKEN_KEY);
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      const { data } = await api.get("/auth/me");
      setUser(data);
      return data;
    } catch {
      await persist(null);
      setUser(null);
      return null;
    }
  }, [persist]);

  useEffect(() => {
    (async () => {
      try {
        const t = await SecureStore.getItemAsync(TOKEN_KEY);
        if (t) { setAuthToken(t); await refreshUser(); }
      } finally {
        setLoading(false);
      }
    })();
  }, [refreshUser]);

  useEffect(() => {
    if (user?.id) registerForPush();
  }, [user?.id]);

  const applyAuth = useCallback(async (data) => {
    await persist(data.token);
    setUser(data.user);
    return data.user;
  }, [persist]);

  const login = async (email, password) => {
    const { data } = await api.post("/auth/login", { email, password });
    return applyAuth(data);
  };
  const register = async (payload) => {
    const { data } = await api.post("/auth/register", payload);
    return data;
  };
  const verifyOtp = async (email, otp) => {
    const { data } = await api.post("/auth/verify-email-otp", { email, otp });
    return applyAuth(data);
  };
  const resendOtp = async (email) => {
    const { data } = await api.post("/auth/resend-otp", { email, purpose: "email_verify" });
    return data;
  };
  const mobileRequest = async (mobile) => {
    const { data } = await api.post("/auth/mobile/request", { mobile });
    return data;
  };
  const mobileVerify = async (mobile, otp) => {
    const { data } = await api.post("/auth/mobile/verify", { mobile, otp });
    return applyAuth(data);
  };
  const googleIdToken = async (id_token, role) => {
    const { data } = await api.post("/auth/google/id-token", { id_token, role: role || null });
    return applyAuth(data);
  };
  const googleMobileExchange = useCallback(async (code) => {
    const { data } = await api.post("/auth/google/mobile/exchange", { code });
    return applyAuth(data);
  }, [applyAuth]);
  const logout = async () => {
    try { await api.post("/auth/logout"); } catch {}
    await persist(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        setUser,
        loading,
        login,
        register,
        verifyOtp,
        resendOtp,
        mobileRequest,
        mobileVerify,
        googleIdToken,
        googleMobileExchange,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
