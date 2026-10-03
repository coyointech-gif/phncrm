import React, { useEffect, useRef, useState } from "react";
import { MapPin, ArrowClockwise, Info } from "@phosphor-icons/react";
import axios from "axios";

/**
 * LocationGate — platform-wide location-permission wall.
 *
 * Wraps every authenticated layout (admin / staff / customer / partner).
 * Behaviour:
 *   1. On mount, requests GPS permission via watchPosition.
 *   2. If granted → renders children AND starts a 30-second ticker that
 *      POSTs {lat, lng, accuracy_m} to `pingPath` (role-specific).
 *   3. If denied/unavailable → blocks with a permission-required screen.
 *      When the user flips the permission on and clicks "Retry", we
 *      re-check and unlock.
 *   4. If permission is revoked mid-session, we immediately return to
 *      the blocked screen and (via `onRevoked`) can log the user out.
 *
 * The ticker uses the raw REACT_APP_BACKEND_URL + a token picker so the
 * same component works for admin (rescigo_token), customer
 * (customer_token), partner (partner_token), and staff (staff_token)
 * sessions without pulling four axios instances through props.
 */
const PING_INTERVAL_MS = 30_000;

const BACKEND = process.env.REACT_APP_BACKEND_URL;

function _getToken(tokenKey) {
  try { return localStorage.getItem(tokenKey) || ""; } catch { return ""; }
}

export default function LocationGate({
  children,
  pingPath,          // e.g. "/api/findgps/ping/user" | "/api/me/location/ping" | "/api/findgps/ping/partner" | "/api/staff-app/ping"
  tokenKey = "rescigo_token",
  bodyShape = "universal",   // "universal" {lat,lng} · "customer" {lat,lng} · "staff" {latitude,longitude,staff_id}
  staffId = null,            // required when bodyShape === "staff"
  onRevoked,                 // optional callback — called when a running session loses permission
  label = "Rescigo",
}) {
  const [status, setStatus] = useState("prompt"); // "prompt" | "granted" | "denied" | "unavailable"
  const [coords, setCoords] = useState(null);
  const watchIdRef = useRef(null);
  const tickerRef = useRef(null);
  const [attempt, setAttempt] = useState(0);

  // ------------------------------------------------------------
  // Permission probe
  // ------------------------------------------------------------
  useEffect(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setStatus("unavailable");
      return;
    }
    let cancelled = false;
    try {
      watchIdRef.current = navigator.geolocation.watchPosition(
        (pos) => {
          if (cancelled) return;
          setStatus("granted");
          setCoords({
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: pos.coords.accuracy || null,
          });
        },
        (err) => {
          if (cancelled) return;
          // code 1 = PERMISSION_DENIED, 2 = POSITION_UNAVAILABLE, 3 = TIMEOUT
          if (err.code === 1) {
            setStatus("denied");
            if (onRevoked) try { onRevoked(); } catch { /* noop */ }
          } else if (err.code === 2) {
            setStatus("unavailable");
          } else {
            // transient timeout — keep waiting
            setStatus((s) => s === "granted" ? s : "prompt");
          }
        },
        { enableHighAccuracy: true, maximumAge: 15_000, timeout: 20_000 },
      );
    } catch {
      setStatus("unavailable");
    }
    return () => {
      cancelled = true;
      if (watchIdRef.current != null) {
        try { navigator.geolocation.clearWatch(watchIdRef.current); } catch { /* noop */ }
      }
    };
  }, [attempt, onRevoked]);

  // ------------------------------------------------------------
  // 30-second ping ticker (only while granted + we have a token)
  // ------------------------------------------------------------
  useEffect(() => {
    if (status !== "granted" || !coords || !pingPath) return;
    let cancelled = false;
    const sendOne = async () => {
      if (cancelled) return;
      const tok = _getToken(tokenKey);
      if (!tok) return;
      let body;
      if (bodyShape === "staff") {
        body = {
          staff_id: staffId,
          latitude: coords.lat,
          longitude: coords.lng,
          accuracy_m: coords.accuracy_m,
        };
      } else if (bodyShape === "customer") {
        body = { lat: coords.lat, lng: coords.lng, accuracy_m: coords.accuracy_m };
      } else {
        body = { lat: coords.lat, lng: coords.lng, accuracy_m: coords.accuracy_m };
      }
      try {
        await axios.post(`${BACKEND}${pingPath}`, body, {
          headers: { Authorization: `Bearer ${tok}` },
          timeout: 12_000,
        });
      } catch {
        // Pings are best-effort — a stale ping doesn't block the UI.
      }
    };
    // first ping immediately so superadmin sees the dot right away
    sendOne();
    tickerRef.current = setInterval(sendOne, PING_INTERVAL_MS);
    return () => {
      cancelled = true;
      if (tickerRef.current) clearInterval(tickerRef.current);
    };
  }, [status, coords, pingPath, tokenKey, bodyShape, staffId]);

  // ------------------------------------------------------------
  // Rendering
  // ------------------------------------------------------------
  if (status === "granted") return <>{children}</>;

  return (
    <div className="min-h-screen bg-[#F7F6F2] flex items-center justify-center p-6"
          data-testid="location-gate">
      <div className="max-w-md w-full bg-white rounded-2xl shadow-xl border border-[#E5E2D9] p-8 text-center">
        <div className="w-16 h-16 mx-auto rounded-full bg-[#F0EEE4] flex items-center justify-center">
          <MapPin size={32} weight="duotone" className="text-[#2D5A27]" />
        </div>
        <h2 className="text-2xl font-heading mt-4" data-testid="location-gate-title">
          Location access required
        </h2>
        <p className="text-sm text-[#5C5A55] mt-2 leading-relaxed">
          {label} needs your live location to coordinate dispatch, safety and SOS
          responses. Please enable location sharing in your browser or device
          settings and try again.
        </p>
        <div className="mt-5 flex flex-col gap-2">
          <button
            type="button"
            onClick={() => setAttempt((a) => a + 1)}
            data-testid="location-gate-retry"
            className="h-11 rounded-md bg-[#2D5A27] hover:bg-[#3A7033] text-white text-sm font-medium flex items-center justify-center gap-2"
          >
            <ArrowClockwise size={16} weight="bold" />
            Enable location & retry
          </button>
          <a
            href="https://support.google.com/chrome/answer/142065"
            target="_blank" rel="noreferrer"
            data-testid="location-gate-learn"
            className="h-10 rounded-md text-xs text-[#5C5A55] hover:text-[#2D5A27] flex items-center justify-center gap-1"
          >
            <Info size={14} /> How to enable location
          </a>
        </div>
        <div className="mt-5 text-[11px] text-[#8A8780] leading-relaxed">
          {status === "denied" && "Permission was denied for this site."}
          {status === "unavailable" && "Your device cannot provide a location fix right now."}
          {status === "prompt" && "Waiting for your browser's permission prompt…"}
        </div>
      </div>
    </div>
  );
}
