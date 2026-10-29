import React from "react";
import AppShell from "../../components/layout/AppShell";
import TaskBoard from "../../components/tasks/TaskBoard";
import { api } from "../../lib/api";
import { saveBlob } from "../finance/invoice-analytics/iaUtils";

export default function CrmTasks() {
  return (
    <AppShell title="Tasks" subtitle="CRM · team tasks & assigned tickets">
      <div className="max-w-5xl"><TaskBoard client={api} ticketLink="/crm/tickets?tab=assigned" onSave={saveBlob} /></div>
    </AppShell>
  );
}
