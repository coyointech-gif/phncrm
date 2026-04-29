import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./auth";

export default function ProtectedRoute({ children, roles }) {
  const { user, bootstrapped, can } = useAuth();
  const loc = useLocation();
  if (!bootstrapped) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F7F6F2]">
        <div className="text-[#5C5A55]">Loading…</div>
      </div>
    );
  }
  if (!user) return <Navigate to="/adentry" state={{ from: loc }} replace />;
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
