import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  BedDouble,
  Building2,
  CalendarDays,
  FolderOpen,
  MoonStar,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Star,
  TrendingUp,
  Users,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";

import { DeskCopilotView } from "@/components/DeskCopilotView";
import { DocumentsArchiveView } from "@/components/DocumentsArchiveView";
import { FrontDeskView } from "@/components/FrontDeskView";
import { InstantSearchView } from "@/components/InstantSearchView";
import { LoginScreen } from "@/components/LoginScreen";
import { ManagementInsightsView } from "@/components/ManagementInsightsView";
import { NightAuditView } from "@/components/NightAuditView";
import { OccupancyCalendarView } from "@/components/OccupancyCalendarView";
import { formatRoleLabel, PropertyHeader } from "@/components/PropertySelector";
import { PropertySettingsView } from "@/components/PropertySettingsView";
import { ReservationFolioModal } from "@/components/ReservationFolioModal";
import { RevenueDashboardView } from "@/components/RevenueDashboardView";
import { RoomBoardView } from "@/components/RoomBoardView";
import {
  type AuthMeResponse,
  fetchCurrentUser,
  getFrontDeskToday,
  logout,
  type ReservationResponse,
} from "@/lib/api/client";

type WorkspaceTab =
  | "front_desk"
  | "calendar"
  | "rooms"
  | "night_audit"
  | "revenue"
  | "copilot"
  | "search"
  | "documents"
  | "management"
  | "settings";

type NavGroup = "front_office" | "cashier_mgmt" | "copilot_sop";

interface NavItem {
  id: WorkspaceTab;
  label: string;
  group: NavGroup;
  icon: typeof Users;
  managerOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { id: "front_desk", label: "Front Desk", group: "front_office", icon: Users },
  { id: "calendar", label: "Calendario", group: "front_office", icon: CalendarDays },
  { id: "rooms", label: "Quadro Camere", group: "front_office", icon: BedDouble },
  { id: "night_audit", label: "Chiusura Giornata", group: "cashier_mgmt", icon: MoonStar },
  { id: "revenue", label: "Introiti & POS", group: "cashier_mgmt", icon: TrendingUp },
  {
    id: "management",
    label: "Management Insights",
    group: "cashier_mgmt",
    icon: BarChart3,
    managerOnly: true,
  },
  {
    id: "settings",
    label: "Impostazioni Struttura",
    group: "cashier_mgmt",
    icon: Settings,
    managerOnly: true,
  },
  { id: "copilot", label: "Desk Copilot", group: "copilot_sop", icon: Sparkles },
  { id: "search", label: "Ricerca Istantanea", group: "copilot_sop", icon: Search },
  { id: "documents", label: "Archivio Documenti", group: "copilot_sop", icon: FolderOpen },
];

const NAV_GROUPS: Array<{ id: NavGroup; title: string }> = [
  { id: "front_office", title: "Front Office" },
  { id: "cashier_mgmt", title: "Cassa & Direzione" },
  { id: "copilot_sop", title: "Copilot & SOP" },
];

function resShortId(id: string): string {
  return id.slice(0, 8).toUpperCase();
}

interface GlobalOmniboxProps {
  propertyId: string;
  onOpenReservation: (reservationId: string) => void;
}

function GlobalReservationOmnibox({ propertyId, onOpenReservation }: GlobalOmniboxProps) {
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);

  const todayQuery = useQuery({
    queryKey: ["pms", "front-desk", propertyId],
    queryFn: () => getFrontDeskToday(propertyId),
  });

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !todayQuery.data) return [];
    const seen = new Set<string>();
    const combined: ReservationResponse[] = [];
    for (const r of [
      ...todayQuery.data.arrivals,
      ...todayQuery.data.in_house,
      ...todayQuery.data.departures,
    ]) {
      if (seen.has(r.id)) continue;
      seen.add(r.id);
      const haystack = `${r.guest_name} ${r.room_number ?? ""} ${r.id.slice(0, 8)}`.toLowerCase();
      if (haystack.includes(q)) {
        combined.push(r);
      }
    }
    return combined.slice(0, 6);
  }, [query, todayQuery.data]);

  return (
    <div className="relative">
      <div className="relative flex items-center">
        <Search
          className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-slate-400"
          aria-hidden="true"
        />
        <input
          type="search"
          aria-label="Ricerca rapida prenotazione o camera"
          value={query}
          onFocus={() => setFocused(true)}
          onBlur={() => setTimeout(() => setFocused(false), 150)}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Cerca ospite, camera o codice (Omnibox)..."
          className="w-full rounded-lg border border-slate-700 bg-slate-800/90 py-1.5 pl-8 pr-7 text-xs text-white placeholder:text-slate-400 focus:border-amber-400 focus:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-amber-400/20"
        />
        {query && (
          <button
            type="button"
            aria-label="Svuota ricerca rapida"
            onClick={() => setQuery("")}
            className="absolute right-2 text-slate-400 hover:text-white"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>

      {focused && query.trim().length > 0 && (
        <div
          role="listbox"
          aria-label="Risultati ricerca rapida"
          className="absolute left-0 right-0 top-full z-40 mt-1.5 overflow-hidden rounded-xl border border-stone-200 bg-white text-stone-900 shadow-xl"
        >
          {matches.length === 0 ? (
            <p className="px-3.5 py-2.5 text-xs text-stone-500">
              Nessun ospite trovato nei movimenti di oggi per &ldquo;{query.trim()}&rdquo;.
            </p>
          ) : (
            <ul className="divide-y divide-stone-100">
              {matches.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      setQuery("");
                      setFocused(false);
                      onOpenReservation(r.id);
                    }}
                    className="flex w-full items-center justify-between gap-3 px-3.5 py-2 text-left text-xs hover:bg-stone-50"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-stone-900">{r.guest_name}</p>
                      <p className="text-[11px] text-stone-500">
                        <span className="font-mono">#{resShortId(r.id)}</span> · {r.check_in} →{" "}
                        {r.check_out}
                      </p>
                    </div>
                    <span className="shrink-0 rounded bg-slate-900 px-2 py-0.5 text-[11px] font-semibold text-white">
                      {r.room_number ? `Cam. ${r.room_number}` : "N/A"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export function App() {
  const queryClient = useQueryClient();
  const [selectedPropertyId, setSelectedPropertyId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("front_desk");
  const [omniboxReservationId, setOmniboxReservationId] = useState<string | null>(null);

  const authQuery = useQuery({
    queryKey: ["auth", "me"],
    queryFn: fetchCurrentUser,
    retry: false,
  });

  const logoutMutation = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      setSelectedPropertyId(null);
      setActiveTab("front_desk");
      setOmniboxReservationId(null);
      queryClient.setQueryData<AuthMeResponse | null>(["auth", "me"], null);
    },
  });

  if (authQuery.isPending) {
    return (
      <main className="flex min-h-screen items-center justify-center px-6">
        <p className="text-sm text-stone-600" role="status">
          Caricamento sessione locale...
        </p>
      </main>
    );
  }

  const auth = authQuery.data ?? null;

  if (!auth) {
    return (
      <LoginScreen
        onSuccess={(loggedIn) => {
          setSelectedPropertyId(loggedIn.memberships[0]?.property.id ?? null);
          setActiveTab("front_desk");
          queryClient.setQueryData<AuthMeResponse | null>(["auth", "me"], loggedIn);
        }}
      />
    );
  }

  const activeMembership =
    auth.memberships.find((m) => m.property.id === selectedPropertyId) ??
    auth.memberships[0] ??
    null;

  const isManager = activeMembership?.role === "manager";
  const effectiveTab: WorkspaceTab =
    (activeTab === "management" || activeTab === "settings") && !isManager
      ? "front_desk"
      : activeTab;

  function handleSelectProperty(nextPropertyId: string) {
    setSelectedPropertyId(nextPropertyId);
    setOmniboxReservationId(null);
    const nextMembership = auth?.memberships.find((m) => m.property.id === nextPropertyId);
    if (
      (activeTab === "management" || activeTab === "settings") &&
      nextMembership?.role !== "manager"
    ) {
      setActiveTab("front_desk");
    }
  }

  return (
    <div className="min-h-screen bg-stone-100/80">
      <PropertyHeader
        userName={auth.user.full_name}
        memberships={auth.memberships}
        selectedPropertyId={activeMembership?.property.id ?? null}
        onSelectProperty={handleSelectProperty}
        onLogout={() => logoutMutation.mutate()}
        isLoggingOut={logoutMutation.isPending}
        quickSearchSlot={
          activeMembership ? (
            <GlobalReservationOmnibox
              propertyId={activeMembership.property.id}
              onOpenReservation={setOmniboxReservationId}
            />
          ) : undefined
        }
      />

      {activeMembership ? (
        <div className="flex min-h-[calc(100vh-3.5rem)] flex-col lg:flex-row">
          {/* Left OPERA Redwood Operational Rail */}
          <aside className="w-full border-b border-stone-200 bg-white lg:w-60 lg:shrink-0 lg:border-b-0 lg:border-r">
            <div className="border-b border-stone-200 px-4 py-3.5">
              <h1 className="text-base font-bold tracking-tight text-stone-900">
                {activeMembership.property.name}
              </h1>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700">
                  <Star className="h-3 w-3 fill-amber-400 text-amber-500" aria-hidden="true" />
                  {activeMembership.property.star_rating} stelle
                </span>
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  {formatRoleLabel(activeMembership.role)}
                </span>
              </div>
            </div>

            <nav aria-label="Sezioni operative" className="space-y-4 p-3">
              {NAV_GROUPS.map((group) => {
                const items = NAV_ITEMS.filter(
                  (item) => item.group === group.id && (!item.managerOnly || isManager),
                );
                if (items.length === 0) return null;
                return (
                  <div key={group.id}>
                    <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
                      {group.title}
                    </p>
                    <div className="flex flex-wrap gap-1 lg:flex-col">
                      {items.map((item) => {
                        const Icon = item.icon;
                        const active = effectiveTab === item.id;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => setActiveTab(item.id)}
                            className={
                              active
                                ? "inline-flex items-center gap-2.5 rounded-lg bg-slate-900 px-3 py-2 text-left text-xs font-semibold text-white shadow-sm lg:w-full"
                                : "inline-flex items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-stone-700 transition-colors hover:bg-stone-100 lg:w-full"
                            }
                          >
                            <Icon
                              className={
                                active ? "h-4 w-4 text-amber-400" : "h-4 w-4 text-stone-500"
                              }
                              aria-hidden="true"
                            />
                            {item.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </nav>
          </aside>

          {/* Full-width Operational Workspace */}
          <main className="min-w-0 flex-1 p-4 sm:p-6">
            {effectiveTab === "front_desk" && (
              <FrontDeskView propertyId={activeMembership.property.id} />
            )}
            {effectiveTab === "calendar" && (
              <OccupancyCalendarView propertyId={activeMembership.property.id} />
            )}
            {effectiveTab === "rooms" && (
              <RoomBoardView propertyId={activeMembership.property.id} />
            )}
            {effectiveTab === "night_audit" && (
              <NightAuditView
                propertyId={activeMembership.property.id}
                onOpenReservation={setOmniboxReservationId}
              />
            )}
            {effectiveTab === "revenue" && (
              <RevenueDashboardView propertyId={activeMembership.property.id} />
            )}
            {effectiveTab === "copilot" && (
              <DeskCopilotView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
            {effectiveTab === "search" && (
              <InstantSearchView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
            {effectiveTab === "documents" && (
              <DocumentsArchiveView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
            {effectiveTab === "settings" && isManager && (
              <PropertySettingsView propertyId={activeMembership.property.id} />
            )}
            {effectiveTab === "management" && isManager && (
              <ManagementInsightsView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
          </main>

          {omniboxReservationId && (
            <ReservationFolioModal
              propertyId={activeMembership.property.id}
              reservationId={omniboxReservationId}
              onClose={() => setOmniboxReservationId(null)}
            />
          )}
        </div>
      ) : (
        <main className="mx-auto max-w-3xl px-6 py-10">
          <section className="rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
            <Building2 className="mx-auto h-10 w-10 text-stone-400" aria-hidden="true" />
            <h1 className="mt-3 text-lg font-semibold text-stone-900">
              Nessuna struttura assegnata
            </h1>
            <p className="mt-1 text-sm text-stone-600">
              Chiedi alla Direzione di abilitare il tuo account su una struttura dell&apos;hotel.
            </p>
          </section>
        </main>
      )}
    </div>
  );
}
