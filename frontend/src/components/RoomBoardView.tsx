import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BedDouble, CheckCircle2, RefreshCw, Sparkles, UserRound, Wrench } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type HousekeepingStatus,
  listPmsRooms,
  listPmsTickets,
  type RoomResponse,
  type TicketDepartment,
  type TicketPriority,
  type TicketStatus,
  updatePmsTicketStatus,
  updateRoomHousekeeping,
} from "@/lib/api/client";
import { formatDate, useI18n } from "@/i18n";

const HK_META: Record<HousekeepingStatus, { badge: string; border: string }> = {
  clean: { badge: "bg-emerald-50 text-emerald-800", border: "border-emerald-200" },
  dirty: { badge: "bg-amber-100 text-amber-900", border: "border-amber-300" },
  inspecting: { badge: "bg-sky-50 text-sky-800", border: "border-sky-200" },
  out_of_order: { badge: "bg-red-100 text-red-900", border: "border-red-300" },
};

const PRIORITY_BADGE: Record<TicketPriority, string> = {
  low: "bg-stone-100 text-stone-700",
  normal: "bg-blue-50 text-blue-800",
  high: "bg-amber-100 text-amber-900",
  urgent: "bg-red-100 text-red-900",
};

interface RoomBoardViewProps {
  propertyId: string;
}

export function RoomBoardView({ propertyId }: RoomBoardViewProps) {
  const { m } = useI18n();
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
          <p className="text-xs font-medium text-stone-500">{m.rooms.occupied}</p>
          <p className="mt-1 text-2xl font-semibold text-stone-900">
            {occupiedCount}{" "}
            <span className="text-sm font-normal text-stone-500">/ {rooms.length}</span>
          </p>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
          <p className="text-xs font-medium text-emerald-800">{m.rooms.freeClean}</p>
          <p className="mt-1 text-2xl font-semibold text-emerald-900">{readyFreeCount}</p>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 shadow-sm">
          <p className="text-xs font-medium text-amber-800">{m.rooms.toClean}</p>
          <p className="mt-1 text-2xl font-semibold text-amber-900">{dirtyCount}</p>
        </div>
        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-stone-500">{m.rooms.openTickets}</p>
          <p className="mt-1 text-2xl font-semibold text-stone-900">{openTicketsCount}</p>
        </div>
      </div>

      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <BedDouble className="h-5 w-5 text-stone-700" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-stone-900">{m.rooms.title}</h2>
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
            {m.rooms.refresh}
          </Button>
        </div>

        {roomsQuery.isPending && <p className="mt-4 text-sm text-stone-600">{m.rooms.loading}</p>}

        {roomsQuery.isSuccess && rooms.length === 0 && (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            {m.rooms.empty}
          </p>
        )}

        {floors.map((floor) => {
          const floorRooms = rooms.filter((r) => r.floor === floor);
          return (
            <div key={floor} className="mt-5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                {m.rooms.floor(floor)}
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
                            {m.roomCategories[room.category]}
                          </span>
                        </div>

                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-xs font-medium ${hk.badge}`}
                          >
                            {m.hk[room.housekeeping_status]}
                          </span>
                          <span
                            className={
                              room.is_occupied
                                ? "rounded-full bg-stone-900 px-2 py-0.5 text-xs font-medium text-white"
                                : "rounded-full bg-stone-100 px-2 py-0.5 text-xs font-medium text-stone-600"
                            }
                          >
                            {room.is_occupied ? m.rooms.isOccupied : m.rooms.isFree}
                          </span>
                          {room.open_ticket_count > 0 && (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                              {m.rooms.tickets(room.open_ticket_count)}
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
                              {m.rooms.out(formatDate(room.active_reservation.check_out))} ·{" "}
                              {room.active_reservation.rate_plan}
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="mt-3 border-t border-stone-100 pt-2.5">
                        <label className="sr-only" htmlFor={`hk-${room.id}`}>
                          {m.rooms.hkLabel(room.number)}
                        </label>
                        <select
                          id={`hk-${room.id}`}
                          aria-label={m.rooms.hkLabel(room.number)}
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
                          {(["clean", "dirty", "inspecting", "out_of_order"] as const).map((hs) => (
                            <option key={hs} value={hs}>
                              {m.hk[hs]}
                            </option>
                          ))}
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
            <h2 className="text-lg font-semibold text-stone-900">{m.rooms.ticketsTitle}</h2>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                { value: "", label: m.rooms.all },
                { value: "housekeeping", label: m.departments.housekeeping },
                { value: "maintenance", label: m.departments.maintenance },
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
              {m.rooms.showCompleted}
            </label>
          </div>
        </div>

        {visibleTickets.length === 0 ? (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            {m.rooms.noTickets}
          </p>
        ) : (
          <ul className="mt-4 divide-y divide-stone-100">
            {visibleTickets.map((ticket) => {
              const prioClass = PRIORITY_BADGE[ticket.priority];
              return (
                <li
                  key={ticket.id}
                  className="flex flex-wrap items-center justify-between gap-4 py-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-md bg-stone-900 px-2 py-0.5 text-xs font-semibold text-white">
                        {m.common.room} {ticket.room_number}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                        {ticket.department === "housekeeping" ? (
                          <Sparkles className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Wrench className="h-3 w-3" aria-hidden="true" />
                        )}
                        {m.departments[ticket.department]}
                      </span>
                      <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${prioClass}`}>
                        {m.rooms.priority(m.ticketPriority[ticket.priority])}
                      </span>
                      <span className="text-xs font-medium text-stone-500">
                        {m.ticketStatus[ticket.status]}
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
                        {m.rooms.takeOver}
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
                        {m.rooms.complete}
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
