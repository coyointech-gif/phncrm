import React, { useState } from "react";
import { addDays, addMonths, format, parseISO } from "date-fns";
import { Calendar } from "../ui/calendar";
import { istTodayDate } from "./DatePick";

const QUICK = [["+1 week", (d) => addDays(d, 7)], ["+2 weeks", (d) => addDays(d, 14)], ["+1 month", (d) => addMonths(d, 1)], ["+3 months", (d) => addMonths(d, 3)]];

export const ReschedDialog = ({ item, onClose, onSave }) => {
  const today = istTodayDate();
  const cur = item.due_date ? parseISO(item.due_date) : today;
  const [day, setDay] = useState(cur < today ? today : cur);
  const base = cur < today ? today : cur;
  const [month, setMonth] = useState(base);
  const pick = (d) => { setDay(d); setMonth(d); };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="fu-resched-dialog">
      <div className="bg-white rounded-2xl w-full max-w-sm p-5 space-y-3">
        <div>
          <div className="text-lg font-bold">Reschedule follow-up</div>
          <div className="text-sm text-[#6B7280]">{item.patient_name} · currently {item.due_date ? format(parseISO(item.due_date), "d MMM yyyy") : "not set"}</div>
        </div>
        <div className="flex flex-wrap gap-2">
          {QUICK.map(([l, fn]) => (
            <button key={l} type="button" onClick={() => pick(fn(base))} className="h-8 px-3 rounded-full border text-xs font-semibold hover:border-[#E11D2A] hover:text-[#E11D2A] transition-colors" data-testid={`fu-resched-quick-${l.replace(/[^a-z0-9]/gi, "")}`}>{l}</button>
          ))}
        </div>
        <div className="flex justify-center border rounded-xl" data-testid="fu-resched-calendar">
          <Calendar mode="single" selected={day} onSelect={(d) => d && setDay(d)} month={month} onMonthChange={setMonth} disabled={{ before: today }} />
        </div>
        <div className="text-sm">New date: <b data-testid="fu-resched-selected">{format(day, "EEE, d MMM yyyy")}</b></div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="h-10 px-4 rounded-xl border" data-testid="fu-resched-cancel">Cancel</button>
          <button type="button" onClick={() => onSave(format(day, "yyyy-MM-dd"))} className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="fu-resched-save">Reschedule</button>
        </div>
      </div>
    </div>
  );
};
