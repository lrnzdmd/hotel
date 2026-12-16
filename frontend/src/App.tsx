import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  BedDouble,
  Building2,
  FolderOpen,
  Search,
  ShieldCheck,
  Sparkles,
  Star,
} from "lucide-react";
import { useState } from "react";

import { DeskCopilotView } from "@/components/DeskCopilotView";
import { DocumentsArchiveView } from "@/components/DocumentsArchiveView";
import { InstantSearchView } from "@/components/InstantSearchView";
import { LoginScreen } from "@/components/LoginScreen";
import { ManagementInsightsView } from "@/components/ManagementInsightsView";
import { formatRoleLabel, PropertyHeader } from "@/components/PropertySelector";
import { RoomBoardView } from "@/components/RoomBoardView";
import { type AuthMeResponse, fetchCurrentUser, logout } from "@/lib/api/client";

type WorkspaceTab = "copilot" | "search" | "rooms" | "documents" | "management";

export function App() {
  const queryClient = useQueryClient();
  const [selectedPropertyId, setSelectedPropertyId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("copilot");

  const authQuery = useQuery({
    queryKey: ["auth", "me"],
    queryFn: fetchCurrentUser,
    retry: false,
  });

  const logoutMutation = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      setSelectedPropertyId(null);
      setActiveTab("copilot");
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
          setActiveTab("copilot");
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
    activeTab === "management" && !isManager ? "copilot" : activeTab;

  function handleSelectProperty(nextPropertyId: string) {
    setSelectedPropertyId(nextPropertyId);
    const nextMembership = auth?.memberships.find((m) => m.property.id === nextPropertyId);
    if (activeTab === "management" && nextMembership?.role !== "manager") {
      setActiveTab("copilot");
    }
  }

  return (
    <div className="min-h-screen bg-stone-50">
      <PropertyHeader
        userName={auth.user.full_name}
        memberships={auth.memberships}
        selectedPropertyId={activeMembership?.property.id ?? null}
        onSelectProperty={handleSelectProperty}
        onLogout={() => logoutMutation.mutate()}
        isLoggingOut={logoutMutation.isPending}
      />

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        {activeMembership ? (
          <>
            <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-200 bg-white px-6 py-4 shadow-sm">
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="text-xl font-semibold tracking-tight text-stone-900">
                  {activeMembership.property.name}
                </h1>
                <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                  <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-500" aria-hidden="true" />
                  {activeMembership.property.star_rating} stelle
                </span>
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  {formatRoleLabel(activeMembership.role)}
                </span>
              </div>

              <nav aria-label="Sezioni operative" className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab("copilot")}
                  className={
                    effectiveTab === "copilot"
                      ? "inline-flex items-center gap-2 rounded-lg bg-stone-900 px-3.5 py-2 text-sm font-medium text-stone-50"
                      : "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-100"
                  }
                >
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                  Desk Copilot
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("search")}
                  className={
                    effectiveTab === "search"
                      ? "inline-flex items-center gap-2 rounded-lg bg-stone-900 px-3.5 py-2 text-sm font-medium text-stone-50"
                      : "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-100"
                  }
                >
                  <Search className="h-4 w-4" aria-hidden="true" />
                  Ricerca Istantanea
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("rooms")}
                  className={
                    effectiveTab === "rooms"
                      ? "inline-flex items-center gap-2 rounded-lg bg-stone-900 px-3.5 py-2 text-sm font-medium text-stone-50"
                      : "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-100"
                  }
                >
                  <BedDouble className="h-4 w-4" aria-hidden="true" />
                  Quadro Camere
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("documents")}
                  className={
                    effectiveTab === "documents"
                      ? "inline-flex items-center gap-2 rounded-lg bg-stone-900 px-3.5 py-2 text-sm font-medium text-stone-50"
                      : "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-100"
                  }
                >
                  <FolderOpen className="h-4 w-4" aria-hidden="true" />
                  Archivio Documenti
                </button>
                {isManager && (
                  <button
                    type="button"
                    onClick={() => setActiveTab("management")}
                    className={
                      effectiveTab === "management"
                        ? "inline-flex items-center gap-2 rounded-lg bg-stone-900 px-3.5 py-2 text-sm font-medium text-stone-50"
                        : "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-100"
                    }
                  >
                    <BarChart3 className="h-4 w-4" aria-hidden="true" />
                    Management Insights
                  </button>
                )}
              </nav>
            </section>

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
            {effectiveTab === "rooms" && <RoomBoardView propertyId={activeMembership.property.id} />}
            {effectiveTab === "documents" && (
              <DocumentsArchiveView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
            {effectiveTab === "management" && isManager && (
              <ManagementInsightsView
                propertyId={activeMembership.property.id}
                role={activeMembership.role}
              />
            )}
          </>
        ) : (
          <section className="rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
            <Building2 className="mx-auto h-10 w-10 text-stone-400" aria-hidden="true" />
            <h1 className="mt-3 text-lg font-semibold text-stone-900">
              Nessuna struttura assegnata
            </h1>
            <p className="mt-1 text-sm text-stone-600">
              Chiedi alla Direzione di abilitare il tuo account su una struttura dell&apos;hotel.
            </p>
          </section>
        )}
      </main>
    </div>
  );
}
