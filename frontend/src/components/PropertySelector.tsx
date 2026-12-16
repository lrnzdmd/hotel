import { Building2, CalendarClock, LogOut } from "lucide-react";
import type { ReactNode } from "react";

import type { Role, UserMembership } from "@/lib/api/client";

const ROLE_LABELS: Record<Role, string> = {
  front_desk: "Front Desk",
  back_office: "Back Office",
  manager: "Direzione",
};

export function formatRoleLabel(role: Role): string {
  return ROLE_LABELS[role];
}

interface PropertyHeaderProps {
  userName: string;
  memberships: UserMembership[];
  selectedPropertyId: string | null;
  onSelectProperty: (propertyId: string) => void;
  onLogout: () => void;
  isLoggingOut: boolean;
  quickSearchSlot?: ReactNode;
}

export function PropertyHeader({
  userName,
  memberships,
  selectedPropertyId,
  onSelectProperty,
  onLogout,
  isLoggingOut,
  quickSearchSlot,
}: PropertyHeaderProps) {
  const activeMembership =
    memberships.find((m) => m.property.id === selectedPropertyId) ?? memberships[0] ?? null;

  const todayDisplay = new Date().toLocaleDateString("it-IT", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-slate-100 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 lg:px-6">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400 ring-1 ring-amber-400/30">
              <Building2 className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm font-semibold leading-tight tracking-tight text-white">
                Hotel Copilot
              </p>
              <p className="text-[11px] text-slate-400">PMS &amp; Operations Hub</p>
            </div>
          </div>

          {memberships.length > 0 && activeMembership && (
            <div className="flex items-center gap-2 pl-1">
              <label htmlFor="property-selector" className="sr-only">
                Struttura:
              </label>
              <select
                id="property-selector"
                aria-label="Seleziona struttura"
                value={activeMembership.property.id}
                onChange={(e) => onSelectProperty(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-100 focus:border-amber-400 focus:outline-none focus:ring-2 focus:ring-amber-400/20"
              >
                {memberships.map((m) => (
                  <option key={m.property.id} value={m.property.id}>
                    {m.property.name} ({formatRoleLabel(m.role)})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {quickSearchSlot && <div className="w-full sm:w-auto sm:flex-1 sm:max-w-md">{quickSearchSlot}</div>}

        <div className="flex items-center gap-3">
          <span
            className="hidden items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] font-medium text-slate-300 md:inline-flex"
            title="Data operativa (Business Date)"
          >
            <CalendarClock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            Business Date: {todayDisplay}
          </span>

          <div className="hidden h-5 w-px bg-slate-700 sm:block" aria-hidden="true" />

          <div className="flex items-center gap-2.5">
            <div className="text-right">
              <p className="text-xs font-medium text-white">{userName}</p>
              {activeMembership && (
                <p className="text-[11px] text-slate-400">
                  {formatRoleLabel(activeMembership.role)} · {activeMembership.department}
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={onLogout}
              disabled={isLoggingOut}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-100 transition-colors hover:bg-slate-700 disabled:opacity-50"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              Esci
            </button>
          </div>
        </div>
      </div>
    </header>
  );
}
