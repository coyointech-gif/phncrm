import React from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "./auth";

function _hasScope(perms, scope) {
  if (!scope) return true;
  if (!Array.isArray(perms)) return true;   // permissions not loaded yet
  if (perms.length === 0) return false;
  if (perms.includes("*") || perms.includes(scope) || perms.includes(`${scope}.*`)) return true;
  const prefix = `${scope}.`;
  return perms.some(p => p.startsWith(prefix));
}

/**
 * Best-effort URL → permission-scope mapping so we can enforce access
 * without touching every <Route> definition.  Kept intentionally coarse —
 * fine-grained per-capability enforcement still lives on the backend.
 */
function _scopeFromPath(pathname) {
  if (!pathname) return null;
  if (pathname.startsWith("/master/") || pathname === "/master") return "master";
  if (pathname.startsWith("/pricing/")) return "master";
  if (pathname.startsWith("/crm/")) return "crm";
  if (pathname.startsWith("/customers/verify")) return "customers";
  if (pathname.startsWith("/customers/referrals")) return "customers";
  if (pathname === "/customers") return "customers";
  if (pathname.startsWith("/operations/") || pathname === "/operations") return "operations";
  if (pathname === "/live") return "operations";
  if (pathname.startsWith("/qr")) return "operations";
  if (pathname.startsWith("/disposal")) return "operations";
  if (pathname.startsWith("/finance/")) return "finance";
  if (pathname.startsWith("/staff") || pathname.startsWith("/workforce/")) return "workforce";
  if (pathname.startsWith("/admin/staff-mgmt")) return "workforce";
  if (pathname.startsWith("/fleet")) return "workforce";
  if (pathname.startsWith("/analytics") || pathname.startsWith("/certificates"))
    return "reports";
  if (pathname === "/audit-logs" || pathname === "/settings" ||
      pathname.startsWith("/settings/") || pathname.startsWith("/admin/otp-settings") ||
      pathname.startsWith("/admin/data-sync"))
    return "settings";
  return null;
}

export default function ProtectedRoute({ children, roles, perm }) {
  const { user, bootstrapped, can } = useAuth();
  const location = useLocation();
  if (!bootstrapped) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F6F2]">
        <div className="text-[#5C5A55]">Loading…</div>
      </div>
    );
  }
  // /adentry is intentionally only reachable by direct URL entry. Show a
  // generic 404 instead of auto-redirecting the user there.
  if (!user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F6F2]">
        <div className="text-center max-w-md px-6">
          <div className="text-[11px] uppercase tracking-[0.25em] text-[#8A8780]">404</div>
          <h2 className="text-2xl font-heading mt-2">Page not found</h2>
          <p className="text-sm text-[#5C5A55] mt-3">
            This page requires a signed-in session. Please head back to the home page.
          </p>
          <a href="/" className="inline-flex items-center gap-2 mt-5 h-10 px-4 rounded-md bg-[#2D5A27] hover:bg-[#3A7033] text-white text-sm font-medium">
            Go to home
          </a>
        </div>
      </div>
    );
  }
  if (roles && !can(roles)) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F6F2]">
        <div className="text-center">
          <h2 className="text-2xl font-heading">403 — Access denied</h2>
          <p className="text-sm text-[#5C5A55] mt-2">
            Your role ({user.role}) cannot access this page.
          </p>
        </div>
      </div>
    );
  }
  // Fine-grained module-scope check — enforced when the caller supplies a
  // `perm` (e.g. "master", "workforce") OR when the URL falls under one of
  // the known module prefixes (via `_scopeFromPath`).  Superadmin
  // (perms includes "*") always passes.
  const scope = perm || _scopeFromPath(location.pathname);
  if (scope && !_hasScope(user.permissions, scope)) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F6F2]">
        <div className="text-center max-w-md px-6">
          <h2 className="text-2xl font-heading">Access revoked</h2>
          <p className="text-sm text-[#5C5A55] mt-2">
            Your role ({user.role}) no longer has access to this module.
            An administrator has removed this capability.
          </p>
        </div>
      </div>
    );
  }
  return children;
}
