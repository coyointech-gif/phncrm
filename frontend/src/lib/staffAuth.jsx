import React, { createContext, useContext, useEffect, useState } from "react";
import { staffApi, STAFF_TOKEN_KEY, STAFF_USER_KEY, getDeviceId } from "./staffApi";

const StaffAuthCtx = createContext(null);

/**
 * Staff auth context.
 * Iter 46 · Session storage strategy:
 *   - token + user are stored in sessionStorage (cleared on browser close
 *     per the mobile-login spec).
 *   - `device_id` STAYS in localStorage — it's a stable device fingerprint
 *     used to link this browser to any PIN/biometric credentials the user
 *     enrolled here.
 */
export function StaffAuthProvider({ children }) {
  const [staff, setStaff] = useState(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    // Migrate legacy localStorage tokens over to sessionStorage once, so
    // existing signed-in users don't get bounced when they refresh after
    // the deploy.
    const legacyToken = localStorage.getItem(STAFF_TOKEN_KEY);
    const legacyUser = localStorage.getItem(STAFF_USER_KEY);
    if (legacyToken && !sessionStorage.getItem(STAFF_TOKEN_KEY)) {
      sessionStorage.setItem(STAFF_TOKEN_KEY, legacyToken);
      if (legacyUser) sessionStorage.setItem(STAFF_USER_KEY, legacyUser);
    }
    localStorage.removeItem(STAFF_TOKEN_KEY);
    localStorage.removeItem(STAFF_USER_KEY);

    const raw = sessionStorage.getItem(STAFF_USER_KEY);
    const token = sessionStorage.getItem(STAFF_TOKEN_KEY);
    if (raw && token) {
      try { setStaff(JSON.parse(raw)); } catch { /* ignore */ }
    }
    setReady(true);
  }, []);

  /** Legacy OTP login — kept for existing UI paths. */
  const login = async (phone, otp) => {
    const device_id = getDeviceId();
    const r = await staffApi.post("/public/staff/login/verify", { phone, otp, device_id });
    return storeSession(r.data.token, r.data.staff);
  };

  /**
   * Iter 46 · used by password / PIN / biometric flows. Accepts a token
   * + user object already validated server-side.
   */
  const loginWithToken = (token, staffObj) => storeSession(token, staffObj);

  const storeSession = (token, staffObj) => {
    sessionStorage.setItem(STAFF_TOKEN_KEY, token);
    sessionStorage.setItem(STAFF_USER_KEY, JSON.stringify(staffObj));
    setStaff(staffObj);
    return staffObj;
  };

  const logout = async () => {
    try {
      if (sessionStorage.getItem(STAFF_TOKEN_KEY)) {
        await staffApi.post("/staff-app/logout");
        await staffApi.post("/mobile-auth/logout").catch(() => {});
      }
    } catch { /* ignore — always clear local state */ }
    sessionStorage.removeItem(STAFF_TOKEN_KEY);
    sessionStorage.removeItem(STAFF_USER_KEY);
    setStaff(null);
  };

  return (
    <StaffAuthCtx.Provider value={{ staff, login, loginWithToken, logout, ready }}>
      {children}
    </StaffAuthCtx.Provider>
  );
}

export function useStaffAuth() {
  const ctx = useContext(StaffAuthCtx);
  if (!ctx) throw new Error("useStaffAuth must be used inside StaffAuthProvider");
  return ctx;
}
