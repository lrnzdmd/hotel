import { useQuery } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";

import { NewReservationModal, ReservationFolioModal } from "@/components/ReservationFolioModal";
import { Button } from "@/components/ui/button";
import {
  formatEuro,
  getOccupancyCalendar,
  type HousekeepingStatus,
  type ReservationResponse,
  type ReservationSource,
  type ReservationStatus,
  type RoomCategory,
} from "@/lib/api/client";
import { formatDate, intlLocale, useI18n } from "@/i18n";

const PILL_STYLES: Record<ReservationStatus, string> = {
  confirmed: "bg-sky-100 text-sky-950 border-sky-300 hover:bg-sky-200",
  checked_in: "bg-emerald-100 text-emerald-950 border-emerald-300 hover:bg-emerald-200",
  checked_out: "bg-stone-200 text-stone-800 border-stone-300 hover:bg-stone-300",
  cancelled: "bg-red-50 text-red-700 border-red-200",
  no_show: "bg-amber-100 text-amber-900 border-amber-300",
};

const SOURCE_SHORT: Record<ReservationSource, string> = {
  direct: "DIR",
  ota: "OTA",
  to: "TO",
  corporate: "CORP",
  mice: "MICE",
};

const HK_DOT: Record<HousekeepingStatus, string> = {
  clean: "bg-emerald-500",
  inspecting: "bg-sky-500",
  dirty: "bg-red-500",
  out_of_order: "bg-stone-500",
};

const ROOM_CATEGORIES: RoomCategory[] = ["standard", "superior", "deluxe", "suite"];

type HousekeepingFilter = "all" | "ready" | "dirty" | "ooo";

function addDaysIso(baseIso: string, days: number): string {
  const dt = new Date(`${baseIso}T00:00:00Z`);
  dt.setUTCDate(dt.getUTCDate() + days);
  return dt.toISOString().slice(0, 10);
}

function isWeekendIso(iso: string): boolean {
  const day = new Date(`${iso}T00:00:00Z`).getUTCDay();
  return day === 0 || day === 6;
}

function formatDayShort(iso: string): string {
  const dt = new Date(`${iso}T00:00:00Z`);
  return dt.toLocaleDateString(intlLocale(), {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
    timeZone: "UTC",
  });
}

interface OccupancyCalendarViewProps {
  propertyId: string;
}

export function OccupancyCalendarView({ propertyId }: OccupancyCalendarViewProps) {
  const { m } = useI18n();
  const todayIso = new Date().toISOString().slice(0, 10);
  const [startDate, setStartDate] = useState<string>(todayIso);
  const [rangeDays, setRangeDays] = useState<7 | 14 | 21>(14);
  const [categoryFilter, setCategoryFilter] = useState<RoomCategory | "all">("all");
  const [hkFilter, setHkFilter] = useState<HousekeepingFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedReservationId, setSelectedReservationId] = useState<string | null>(null);
  const [newBookingDefaults, setNewBookingDefaults] = useState<{
    roomNumber?: string;
    checkIn?: string;
  } | null>(null);

  const calQuery = useQuery({
    queryKey: ["pms", "calendar", propertyId, startDate, rangeDays],
    queryFn: () => getOccupancyCalendar(propertyId, { start_date: startDate, days: rangeDays }),
  });

  const cal = calQuery.data;

  const filteredRooms = useMemo(() => {
    if (!cal) return [];
    const q = searchQuery.trim().toLowerCase();
    return cal.rooms.filter((room) => {
      if (categoryFilter !== "all" && room.category !== categoryFilter) return false;
      if (
        hkFilter === "ready" &&
        room.housekeeping_status !== "clean" &&
        room.housekeeping_status !== "inspecting"
      ) {
        return false;
      }
      if (hkFilter === "dirty" && room.housekeeping_status !== "dirty") return false;
      if (hkFilter === "ooo" && room.housekeeping_status !== "out_of_order") return false;

      if (!q) return true;
      if (room.number.toLowerCase().includes(q)) return true;
      return cal.reservations.some(
        (r) => r.room_id === room.id && r.guest_name.toLowerCase().includes(q),
      );
    });
  }, [cal, categoryFilter, hkFilter, searchQuery]);

  function findReservationForCell(roomId: string, dayIso: string): ReservationResponse | null {
    if (!cal) return null;
    return (
      cal.reservations.find(
        (r) => r.room_id === roomId && r.check_in <= dayIso && dayIso < r.check_out,
      ) ?? null
    );
  }

  return (
    <section className="space-y-4">
      <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <CalendarDays className="h-5 w-5 text-slate-700" aria-hidden="true" />
            <div>
              <h2 className="text-lg font-semibold text-stone-900">
                {m.calendar.title(rangeDays)}
              </h2>
              <p className="text-xs text-stone-500">{m.calendar.intro}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-stone-200 bg-stone-50 p-0.5">
              {([7, 14, 21] as const).map((daysOpt) => (
                <button
                  key={daysOpt}
                  type="button"
                  onClick={() => setRangeDays(daysOpt)}
                  className={
                    rangeDays === daysOpt
                      ? "rounded-md bg-slate-900 px-2.5 py-1 text-xs font-semibold text-white"
                      : "rounded-md px-2.5 py-1 text-xs font-medium text-stone-600 hover:text-stone-900"
                  }
                >
                  {m.calendar.days(daysOpt)}
                </button>
              ))}
            </div>

            <Button
              variant="outline"
              size="sm"
              aria-label={m.calendar.prevWeek}
              onClick={() => setStartDate((d) => addDaysIso(d, -7))}
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              {m.calendar.days(7)}
            </Button>
            <Button variant="outline" size="sm" onClick={() => setStartDate(todayIso)}>
              {m.calendar.today}
            </Button>
            <Button
              variant="outline"
              size="sm"
              aria-label={m.calendar.nextWeek}
              onClick={() => setStartDate((d) => addDaysIso(d, 7))}
            >
              {m.calendar.days(7)}
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </Button>
            <Button size="sm" onClick={() => setNewBookingDefaults({ checkIn: startDate })}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              {m.calendar.newBooking}
            </Button>
          </div>
        </div>

        {/* OPERA Room Diary Filters & Legend */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-stone-50/70 px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-stone-400"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label={m.calendar.filterLabel}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={m.calendar.filterPlaceholder}
                className="w-48 rounded-lg border border-stone-300 bg-white py-1.5 pl-8 pr-2.5 text-xs text-stone-900 placeholder:text-stone-400 focus:border-slate-900 focus:outline-none"
              />
            </div>

            <select
              aria-label={m.calendar.categoryLabel}
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value as RoomCategory | "all")}
              className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-800"
            >
              <option value="all">{m.calendar.allCategories}</option>
              {ROOM_CATEGORIES.map((k) => (
                <option key={k} value={k}>
                  {m.roomCategories[k]}
                </option>
              ))}
            </select>

            <select
              aria-label={m.calendar.hkLabel}
              value={hkFilter}
              onChange={(e) => setHkFilter(e.target.value as HousekeepingFilter)}
              className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-800"
            >
              <option value="all">{m.calendar.hkAll}</option>
              <option value="ready">{m.calendar.hkReady}</option>
              <option value="dirty">{m.calendar.hkDirty}</option>
              <option value="ooo">{m.calendar.hkOoo}</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs text-stone-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-3 w-3 rounded border border-emerald-300 bg-emerald-100" />
              {m.calendar.legendInHouse}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-3 w-3 rounded border border-sky-300 bg-sky-100" />
              {m.calendar.legendConfirmed}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-3 w-3 rounded border border-stone-300 bg-stone-200" />
              {m.calendar.legendDeparted}
            </span>
          </div>
        </div>

        {calQuery.isPending && <p className="mt-4 text-sm text-stone-600">{m.calendar.loading}</p>}

        {cal && (
          <div className="mt-4 overflow-x-auto rounded-xl border border-stone-200">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-stone-200 bg-stone-50">
                  <th className="sticky left-0 z-10 min-w-[168px] border-r border-stone-200 bg-stone-50 px-3 py-2.5 font-semibold text-stone-800">
                    {m.calendar.colRoom}
                  </th>
                  {cal.daily_occupancy.map((day) => {
                    const isToday = day.stay_date === todayIso;
                    const weekend = isWeekendIso(day.stay_date);
                    const highOcc = day.occupancy_pct >= 85;
                    return (
                      <th
                        key={day.stay_date}
                        className={
                          isToday
                            ? "min-w-[88px] border-r border-stone-200 bg-amber-50 px-2 py-2 text-center"
                            : weekend
                              ? "min-w-[88px] border-r border-stone-200 bg-stone-100/80 px-2 py-2 text-center"
                              : "min-w-[88px] border-r border-stone-200 px-2 py-2 text-center"
                        }
                      >
                        <p className="font-semibold text-stone-900">
                          {formatDayShort(day.stay_date)}
                        </p>
                        <p
                          className={
                            highOcc
                              ? "mt-0.5 inline-block rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-rose-800"
                              : "mt-0.5 text-[10px] tabular-nums text-stone-500"
                          }
                        >
                          {day.occupied_rooms}/{day.total_rooms} ({day.occupancy_pct}%)
                        </p>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {filteredRooms.length === 0 ? (
                  <tr>
                    <td
                      colSpan={cal.daily_occupancy.length + 1}
                      className="px-4 py-6 text-center text-sm text-stone-500"
                    >
                      {m.calendar.empty}
                    </td>
                  </tr>
                ) : (
                  filteredRooms.map((room) => {
                    const hkDot = HK_DOT[room.housekeeping_status];
                    const daysList = cal.daily_occupancy;
                    const cells: ReactNode[] = [];

                    let i = 0;
                    while (i < daysList.length) {
                      const day = daysList[i];
                      if (!day) break;
                      const res = findReservationForCell(room.id, day.stay_date);
                      if (!res) {
                        const weekend = isWeekendIso(day.stay_date);
                        cells.push(
                          <td
                            key={day.stay_date}
                            className={`border-r border-stone-100 p-1 text-center ${
                              weekend ? "bg-stone-50/70" : ""
                            }`}
                          >
                            {room.housekeeping_status === "out_of_order" ? (
                              <span className="block rounded bg-red-50 py-1 text-[10px] font-medium text-red-700">
                                {m.calendar.ooo}
                              </span>
                            ) : (
                              <button
                                type="button"
                                aria-label={m.calendar.book(room.number, formatDate(day.stay_date))}
                                onClick={() =>
                                  setNewBookingDefaults({
                                    roomNumber: room.number,
                                    checkIn: day.stay_date,
                                  })
                                }
                                className="h-8 w-full rounded border border-transparent text-[10px] text-stone-300 hover:border-stone-300 hover:bg-stone-100 hover:text-stone-700"
                              >
                                +
                              </button>
                            )}
                          </td>,
                        );
                        i += 1;
                        continue;
                      }

                      // Merge contiguous visible nights of the same stay into a single Room Diary bar.
                      let span = 1;
                      while (i + span < daysList.length) {
                        const nextDay = daysList[i + span];
                        if (
                          !nextDay ||
                          findReservationForCell(room.id, nextDay.stay_date)?.id !== res.id
                        ) {
                          break;
                        }
                        span += 1;
                      }

                      const lastVisibleDayObj = daysList[i + span - 1];
                      const lastVisibleDay = lastVisibleDayObj
                        ? lastVisibleDayObj.stay_date
                        : day.stay_date;
                      const startsBefore = res.check_in < day.stay_date;
                      const endsAfter = res.check_out > addDaysIso(lastVisibleDay, 1);

                      cells.push(
                        <td
                          key={day.stay_date}
                          colSpan={span}
                          className="border-r border-stone-100 p-1"
                        >
                          <button
                            type="button"
                            onClick={() => setSelectedReservationId(res.id)}
                            title={m.calendar.barTitle(
                              res.guest_name,
                              formatDate(res.check_in),
                              formatDate(res.check_out),
                              formatEuro(res.nightly_rate),
                              formatEuro(res.balance_due),
                            )}
                            className={`flex h-8 w-full items-center justify-between gap-1.5 overflow-hidden rounded border px-2 text-left text-[11px] font-medium transition-colors ${PILL_STYLES[res.status]}`}
                          >
                            <span className="truncate">
                              {startsBefore ? "◀ " : ""}
                              {res.guest_name} · €{res.nightly_rate}
                              {endsAfter ? " ▶" : ""}
                            </span>
                            <span className="shrink-0 rounded bg-white/70 px-1 py-0.5 text-[9px] font-semibold tracking-wide text-stone-700">
                              {SOURCE_SHORT[res.source]}
                            </span>
                          </button>
                        </td>,
                      );
                      i += span;
                    }

                    return (
                      <tr key={room.id}>
                        <td className="sticky left-0 z-10 border-r border-stone-200 bg-white px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-xs font-bold text-stone-900">
                              {room.number}
                            </span>
                            <span className="inline-flex items-center gap-1 text-[10px] font-medium text-stone-600">
                              <span
                                className={`h-2 w-2 rounded-full ${hkDot}`}
                                aria-hidden="true"
                              />
                              {m.hkShort[room.housekeeping_status]}
                            </span>
                          </div>
                          <p className="text-[10px] text-stone-500">
                            {m.roomCategories[room.category]} ·{" "}
                            {m.calendar.perNight(formatEuro(room.base_rate))}
                          </p>
                        </td>
                        {cells}
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selectedReservationId && (
        <ReservationFolioModal
          propertyId={propertyId}
          reservationId={selectedReservationId}
          onClose={() => setSelectedReservationId(null)}
        />
      )}

      {newBookingDefaults && cal && (
        <NewReservationModal
          propertyId={propertyId}
          rooms={cal.rooms}
          defaultRoomNumber={newBookingDefaults.roomNumber}
          defaultCheckIn={newBookingDefaults.checkIn}
          onClose={() => setNewBookingDefaults(null)}
        />
      )}
    </section>
  );
}
