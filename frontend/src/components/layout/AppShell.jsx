import React from "react";
import Sidebar from "./Sidebar";
import Topbar from "./Topbar";

export default function AppShell({ title, subtitle, actions, children }) {
  return (
    <div className="min-h-screen flex bg-[#F7F6F2]">
      <div className="print:hidden"><Sidebar /></div>
      <div className="flex-1 flex flex-col min-w-0">
        <div className="print:hidden"><Topbar title={title} subtitle={subtitle} actions={actions} /></div>
        <div className="hidden print:block px-6 pt-6">
          <h1 className="font-heading text-3xl">{title}</h1>
          {subtitle && <p className="text-sm text-[#5C5A55] mt-1">{subtitle}</p>}
        </div>
        <main className="flex-1 p-6 sm:p-8" data-testid="main-content">
          {children}
        </main>
      </div>
    </div>
  );
}
