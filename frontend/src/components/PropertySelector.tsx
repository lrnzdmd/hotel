import { Building2, LogOut } from "lucide-react";

import { Button } from "@/components/ui/button";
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
}

export function PropertyHeader({
  userName,
  memberships,
  selectedPropertyId,
  onSelectProperty,
  onLogout,
  isLoggingOut,
}: PropertyHeaderProps) {
  const activeMembership =
    memberships.find((m) => m.property.id === selectedPropertyId) ?? memberships[0] ?? null;

  return (
    <header className="border-b border-stone-200 bg-white">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-stone-900 text-stone-50">
            <Building2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <p className="text-base font-semibold leading-tight text-stone-900">Hotel Copilot</p>
            <p className="text-xs text-stone-500">Assistente locale per il turno</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {memberships.length > 0 && activeMembership && (
            <div className="flex items-center gap-2">
              <label htmlFor="property-selector" className="text-sm font-medium text-stone-600">
                Struttura:
              </label>
              <select
                id="property-selector"
                aria-label="Seleziona struttura"
                value={activeMembership.property.id}
                onChange={(e) => onSelectProperty(e.target.value)}
                className="rounded-lg border border-stone-300 bg-stone-50 px-3 py-2 text-sm font-medium text-stone-900 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/15"
              >
                {memberships.map((m) => (
                  <option key={m.property.id} value={m.property.id}>
                    {m.property.name} ({formatRoleLabel(m.role)})
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="hidden h-6 w-px bg-stone-200 sm:block" aria-hidden="true" />

          <div className="flex items-center gap-3">
            <div className="text-right">
              <p className="text-sm font-medium text-stone-900">{userName}</p>
              {activeMembership && (
                <p className="text-xs text-stone-500">
                  {formatRoleLabel(activeMembership.role)} · {activeMembership.department}
                </p>
              )}
            </div>
            <Button variant="outline" size="sm" onClick={onLogout} disabled={isLoggingOut}>
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Esci
            </Button>
          </div>
        </div>
      </div>
    </header>
  );
}
