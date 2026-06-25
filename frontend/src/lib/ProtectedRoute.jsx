import React from "react";
import { useAuth } from "./auth";

export default function ProtectedRoute({ children, roles }) {
  const { user, bootstrapped, can } = useAuth();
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
  return children;
}
