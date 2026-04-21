import React from "react";
import Sidebar from "./Sidebar";
import Topbar from "./Topbar";

export default function AppShell({ title, subtitle, actions, children }) {
  return (
    <div className="min-h-screen flex bg-[#F7F6F2]">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0">
        <Topbar title={title} subtitle={subtitle} actions={actions} />
        <main className="flex-1 p-6 sm:p-8" data-testid="main-content">
          {children}
        </main>
      </div>
    </div>
  );
}
