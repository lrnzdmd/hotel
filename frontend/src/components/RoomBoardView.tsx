import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BedDouble,
  CheckCircle2,
  RefreshCw,
  Sparkles,
  UserRound,
  Wrench,
} from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type HousekeepingStatus,
  listPmsRooms,
  listPmsTickets,
  type RoomCategory,
  type RoomResponse,
  type TicketDepartment,
  type TicketPriority,
  type TicketStatus,
  updatePmsTicketStatus,
  updateRoomHousekeeping,
} from "@/lib/api/client";

const CATEGORY_LABELS: Record<RoomCategory, string> = {
  standard: "Standard",
  superior: "Superior",
  deluxe: "Deluxe",
  suite: "Suite",
};

const HK_META: Record<HousekeepingStatus, { label: string; badge: string; border: string }> = {
  clean: {
    label: "Pulita",
    badge: "bg-emerald-50 text-emerald-800",
    border: "border-emerald-200",
  },
  dirty: {
    label: "Da pulire",
    badge: "bg-amber-100 text-amber-900",
    border: "border-amber-300",
  },
  inspecting: {
    label: "In controllo",
    badge: "bg-sky-50 text-sky-800",
    border: "border-sky-200",
  },
  out_of_order: {
    label: "Fuori servizio",
    badge: "bg-red-100 text-red-900",
    border: "border-red-300",
  },
};

const PRIORITY_BADGE: Record<TicketPriority, { label: string; className: string }> = {
  low: { label: "Bassa", className: "bg-stone-100 text-stone-700" },
  normal: { label: "Normale", className: "bg-blue-50 text-blue-800" },
  high: { label: "Alta", className: "bg-amber-100 text-amber-900" },
  urgent: { label: "Urgente", className: "bg-red-100 text-red-900" },
};

const TICKET_STATUS_LABEL: Record<TicketStatus, string> = {
  open: "Aperto",
  in_progress: "In corso",
  done: "Completato",
};

interface RoomBoardViewProps {
  propertyId: string;
}

export function RoomBoardView({ propertyId }: RoomBoardViewProps) {
  const queryClient = useQueryClient();
  const [deptFilter, setDeptFilter] = useState<TicketDepartment | "">("");
  const [showCompletedTickets, setShowCompletedTickets] = useState(false);

  const roomsQuery = useQuery({
    queryKey: ["pms", "rooms", propertyId],
    queryFn: () => listPmsRooms(propertyId),
  });

  const ticketsQuery = useQuery({
    queryKey: ["pms", "tickets", propertyId, deptFilter],
    queryFn: () =>
      listPmsTickets(propertyId, {
        department: deptFilter || undefined,
      }),
  });

  const hkMutation = useMutation({
    mutationFn: ({ roomId, status }: { roomId: string; status: HousekeepingStatus }) =>
      updateRoomHousekeeping(propertyId, roomId, status),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
    },
  });

  const ticketMutation = useMutation({
    mutationFn: ({ ticketId, status }: { ticketId: string; status: TicketStatus }) =>
      updatePmsTicketStatus(propertyId, ticketId, status),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pms", "tickets", propertyId] });
      void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
    },
  });

  const rooms = roomsQuery.data ?? [];
  const allTickets = ticketsQuery.data ?? [];
  const visibleTickets = showCompletedTickets
    ? allTickets
    : allTickets.filter((t) => t.status !== "done");

  const occupiedCount = rooms.filter((r) => r.is_occupied).length;
  const readyFreeCount = rooms.filter(
    (r) => !r.is_occupied && r.housekeeping_status === "clean",
  ).length;
  const dirtyCount = rooms.filter((r) => r.housekeeping_status === "dirty").length;
  const openTicketsCount = allTickets.filter((t) => t.status !== "done").length;

  const floors = Array.from(new Set(rooms.map((r) => r.floor))).sort((a, b) => a - b);

  return (
    <section className="space-y-6">
      <div className="grid gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-stone-500">Camere occupate</p>
          <p className="mt-1 text-2xl font-semibold text-stone-900">
            {occupiedCount} <span className="text-sm font-normal text-stone-500">/ {rooms.length}</span>
          </p>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
          <p className="text-xs font-medium text-emerald-800">Libere e pulite</p>
          <p className="mt-1 text-2xl font-semibold text-emerald-900">{readyFreeCount}</p>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 shadow-sm">
          <p className="text-xs font-medium text-amber-800">Da pulire</p>
          <p className="mt-1 text-2xl font-semibold text-amber-900">{dirtyCount}</p>
        </div>
        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-stone-500">Ticket aperti</p>
          <p className="mt-1 text-2xl font-semibold text-stone-900">{openTicketsCount}</p>
        </div>
      </div>

      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <BedDouble className="h-5 w-5 text-stone-700" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-stone-900">Quadro Camere Live</h2>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void roomsQuery.refetch();
              void ticketsQuery.refetch();
            }}
            disabled={roomsQuery.isFetching}
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Aggiorna
          </Button>
        </div>

        {roomsQuery.isPending && (
          <p className="mt-4 text-sm text-stone-600">Caricamento quadro camere...</p>
        )}

        {roomsQuery.isSuccess && rooms.length === 0 && (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            Nessuna camera configurata per questa struttura.
          </p>
        )}

        {floors.map((floor) => {
          const floorRooms = rooms.filter((r) => r.floor === floor);
          return (
            <div key={floor} className="mt-5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                Piano {floor}
              </h3>
              <div className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {floorRooms.map((room: RoomResponse) => {
                  const hk = HK_META[room.housekeeping_status];
                  return (
                    <div
                      key={room.id}
                      className={`flex flex-col justify-between rounded-xl border ${hk.border} bg-white p-4 shadow-xs`}
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xl font-bold text-stone-900">{room.number}</span>
                          <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs font-medium text-stone-700">
                            {CATEGORY_LABELS[room.category]}
                          </span>
                        </div>

                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-xs font-medium ${hk.badge}`}
                          >
                            {hk.label}
                          </span>
                          <span
                            className={
                              room.is_occupied
                                ? "rounded-full bg-stone-900 px-2 py-0.5 text-xs font-medium text-white"
                                : "rounded-full bg-stone-100 px-2 py-0.5 text-xs font-medium text-stone-600"
                            }
                          >
                            {room.is_occupied ? "Occupata" : "Libera"}
                          </span>
                          {room.open_ticket_count > 0 && (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                              {room.open_ticket_count} ticket
                            </span>
                          )}
                        </div>

                        {room.active_reservation && (
                          <div className="mt-3 rounded-lg bg-stone-50 p-2.5 text-xs text-stone-700">
                            <p className="flex items-center gap-1.5 font-semibold text-stone-900">
                              <UserRound className="h-3.5 w-3.5" aria-hidden="true" />
                              {room.active_reservation.guest_name}
                            </p>
                            <p className="mt-0.5 text-stone-500">
                              Out: {room.active_reservation.check_out} ·{" "}
                              {room.active_reservation.rate_plan}
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="mt-3 border-t border-stone-100 pt-2.5">
                        <label className="sr-only" htmlFor={`hk-${room.id}`}>
                          Stato pulizia camera {room.number}
                        </label>
                        <select
                          id={`hk-${room.id}`}
                          aria-label={`Stato pulizia camera ${room.number}`}
                          value={room.housekeeping_status}
                          disabled={hkMutation.isPending}
                          onChange={(e) =>
                            hkMutation.mutate({
                              roomId: room.id,
                              status: e.target.value as HousekeepingStatus,
                            })
                          }
                          className="w-full rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 text-xs font-medium text-stone-800"
                        >
                          <option value="clean">Pulita</option>
                          <option value="dirty">Da pulire</option>
                          <option value="inspecting">In controllo</option>
                          <option value="out_of_order">Fuori servizio</option>
                        </select>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Wrench className="h-5 w-5 text-stone-700" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-stone-900">
              Ticket Housekeeping & Manutenzione
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                { value: "", label: "Tutti" },
                { value: "housekeeping", label: "Housekeeping" },
                { value: "maintenance", label: "Manutenzione" },
              ] as const
            ).map((f) => (
              <button
                key={f.value || "all"}
                type="button"
                onClick={() => setDeptFilter(f.value)}
                className={
                  deptFilter === f.value
                    ? "rounded-full bg-stone-900 px-3 py-1 text-xs font-medium text-white"
                    : "rounded-full border border-stone-200 bg-stone-50 px-3 py-1 text-xs font-medium text-stone-700 hover:bg-stone-100"
                }
              >
                {f.label}
              </button>
            ))}

            <label className="ml-2 inline-flex cursor-pointer items-center gap-1.5 text-xs text-stone-700">
              <input
                type="checkbox"
                checked={showCompletedTickets}
                onChange={(e) => setShowCompletedTickets(e.target.checked)}
                className="h-4 w-4 rounded border-stone-300"
              />
              Mostra completati
            </label>
          </div>
        </div>

        {visibleTickets.length === 0 ? (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            Nessun ticket aperto al momento.
          </p>
        ) : (
          <ul className="mt-4 divide-y divide-stone-100">
            {visibleTickets.map((ticket) => {
              const prio = PRIORITY_BADGE[ticket.priority];
              return (
                <li
                  key={ticket.id}
                  className="flex flex-wrap items-center justify-between gap-4 py-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-md bg-stone-900 px-2 py-0.5 text-xs font-semibold text-white">
                        Camera {ticket.room_number}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                        {ticket.department === "housekeeping" ? (
                          <Sparkles className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Wrench className="h-3 w-3" aria-hidden="true" />
                        )}
                        {ticket.department === "housekeeping" ? "Housekeeping" : "Manutenzione"}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-xs font-medium ${prio.className}`}
                      >
                        Priorità {prio.label}
                      </span>
                      <span className="text-xs font-medium text-stone-500">
                        {TICKET_STATUS_LABEL[ticket.status]}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm text-stone-800">{ticket.summary}</p>
                  </div>

                  <div className="flex items-center gap-2">
                    {ticket.status === "open" && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={ticketMutation.isPending}
                        onClick={() =>
                          ticketMutation.mutate({ ticketId: ticket.id, status: "in_progress" })
                        }
                      >
                        Prendi in carico
                      </Button>
                    )}
                    {ticket.status !== "done" && (
                      <Button
                        size="sm"
                        disabled={ticketMutation.isPending}
                        onClick={() =>
                          ticketMutation.mutate({ ticketId: ticket.id, status: "done" })
                        }
                      >
                        <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                        Completa
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
