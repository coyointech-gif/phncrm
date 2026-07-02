import React, { createContext, useContext, useEffect, useState } from "react";
import { staffApi, STAFF_TOKEN_KEY, STAFF_USER_KEY, getDeviceId } from "./staffApi";

const StaffAuthCtx = createContext(null);

export function StaffAuthProvider({ children }) {
  const [staff, setStaff] = useState(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const raw = localStorage.getItem(STAFF_USER_KEY);
    const token = localStorage.getItem(STAFF_TOKEN_KEY);
    if (raw && token) {
      try { setStaff(JSON.parse(raw)); } catch { /* ignore */ }
    }
    setReady(true);
  }, []);

  const login = async (phone, otp) => {
    const device_id = getDeviceId();
    const r = await staffApi.post("/public/staff/login/verify", { phone, otp, device_id });
    localStorage.setItem(STAFF_TOKEN_KEY, r.data.token);
    localStorage.setItem(STAFF_USER_KEY, JSON.stringify(r.data.staff));
    setStaff(r.data.staff);
    return r.data.staff;
  };

  const logout = async () => {
    // Best-effort: ask the server to stop any active duty session before we
    // discard the token on-device.
    try {
      if (localStorage.getItem(STAFF_TOKEN_KEY)) {
        await staffApi.post("/staff-app/logout");
      }
    } catch { /* ignore — always clear local state */ }
    localStorage.removeItem(STAFF_TOKEN_KEY);
    localStorage.removeItem(STAFF_USER_KEY);
    setStaff(null);
  };

  return (
    <StaffAuthCtx.Provider value={{ staff, login, logout, ready }}>
      {children}
    </StaffAuthCtx.Provider>
  );
}

export function useStaffAuth() {
  const ctx = useContext(StaffAuthCtx);
  if (!ctx) throw new Error("useStaffAuth must be used inside StaffAuthProvider");
  return ctx;
}
