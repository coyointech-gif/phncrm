import React, { useState } from "react";
import { format, parseISO } from "date-fns";
import { CalendarBlank } from "@phosphor-icons/react";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";
import { Calendar } from "../ui/calendar";

export const istToday = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
export const istTodayDate = () => parseISO(istToday());

export const DatePick = ({ value, onChange, testid, placeholder = "Pick a date", className = "", past = false }) => {
  const [open, setOpen] = useState(false);
  const d = value ? parseISO(value) : undefined;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" className={`h-10 px-3 rounded-xl border border-[#E5E7EB] bg-white text-sm inline-flex items-center gap-2 text-left ${className}`} data-testid={testid}>
          <CalendarBlank size={16} className="text-[#E11D2A]" />
          <span className={d ? "text-[#111827]" : "text-[#9CA3AF]"}>{d ? format(d, "EEE, d MMM yyyy") : placeholder}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0 z-[60]" align="start">
        <Calendar mode="single" selected={d} defaultMonth={d} disabled={past ? { after: istTodayDate() } : { before: istTodayDate() }}
          onSelect={(x) => { onChange(x ? format(x, "yyyy-MM-dd") : ""); setOpen(false); }} data-testid={`${testid}-calendar`} />
        {value && !past && <button type="button" onClick={() => { onChange(""); setOpen(false); }} className="w-full py-2 text-xs text-[#DC2626] border-t" data-testid={`${testid}-clear`}>Clear date</button>}
      </PopoverContent>
    </Popover>
  );
};
