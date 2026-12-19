import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronDown,
  LogIn,
  LogOut,
  Plus,
  Receipt,
  Search,
  Sparkles,
  Users,
} from "lucide-react";
import { useMemo, useState } from "react";

import {
  NewReservationModal,
  ReservationFolioModal,
  type WorkspaceTabMode,
} from "@/components/ReservationFolioModal";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  checkInReservation,
  checkOutReservation,
  type FolioEntryType,
  formatEuro,
  getFrontDeskToday,
  type HousekeepingStatus,
  listPmsRooms,
  type ReservationResponse,
  type ReservationSource,
  type ReservationStatus,
  type RoomResponse,
} from "@/lib/api/client";
import { formatDate, useI18n } from "@/i18n";

type FrontDeskListTab = "arrivals" | "in_house" | "departures";

const STATUS_BADGE: Record<ReservationStatus, string> = {
  confirmed: "bg-sky-50 text-sky-800 border-sky-200",
  checked_in: "bg-emerald-50 text-emerald-800 border-emerald-200",
  checked_out: "bg-stone-100 text-stone-700 border-stone-200",
  cancelled: "bg-red-50 text-red-700 border-red-200",
  no_show: "bg-amber-100 text-amber-900 border-amber-200",
};

const HK_META: Record<HousekeepingStatus, { dotClass: string; textClass: string }> = {
  clean: { dotClass: "bg-emerald-500", textClass: "text-emerald-700" },
  inspecting: { dotClass: "bg-sky-500", textClass: "text-sky-700" },
  dirty: { dotClass: "bg-red-500", textClass: "text-red-700" },
  out_of_order: { dotClass: "bg-stone-500", textClass: "text-stone-600" },
};

interface SelectedWorkspaceState {
  reservationId: string;
  initialTab: WorkspaceTabMode;
  initialEntryType: FolioEntryType;
}

interface FrontDeskViewProps {
  propertyId: string;
}

export function FrontDeskView({ propertyId }: FrontDeskViewProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const [listTab, setListTab] = useState<FrontDeskListTab>("arrivals");
  const [searchQuery, setSearchQuery] = useState("");
  const [channelFilter, setChannelFilter] = useState<ReservationSource | "all">("all");
  const [onlyOpenBalance, setOnlyOpenBalance] = useState(false);
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<SelectedWorkspaceState | null>(null);
  const [showNewBooking, setShowNewBooking] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const todayQuery = useQuery({
    queryKey: ["pms", "front-desk", propertyId],
    queryFn: () => getFrontDeskToday(propertyId),
  });

  const roomsQuery = useQuery({
    queryKey: ["pms", "rooms", propertyId],
    queryFn: () => listPmsRooms(propertyId),
  });

  const roomByNumber = useMemo(() => {
    const map = new Map<string, RoomResponse>();
    for (const r of roomsQuery.data ?? []) {
      map.set(r.number, r);
    }
    return map;
  }, [roomsQuery.data]);

  const dirtyRoomCount = useMemo(
    () => (roomsQuery.data ?? []).filter((r) => r.housekeeping_status === "dirty").length,
    [roomsQuery.data],
  );

  function invalidatePms() {
    void queryClient.invalidateQueries({ queryKey: ["pms", "front-desk", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "calendar", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "revenue", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "tickets", propertyId] });
  }

  const quickCheckIn = useMutation({
    mutationFn: (reservationId: string) => checkInReservation(propertyId, reservationId),
    onSuccess: () => {
      setActionError(null);
      invalidatePms();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.frontDesk.checkInFailed);
    },
  });

  const quickCheckOut = useMutation({
    mutationFn: (reservationId: string) => checkOutReservation(propertyId, reservationId),
    onSuccess: () => {
      setActionError(null);
      invalidatePms();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.frontDesk.checkOutFailed);
    },
  });

  const data = todayQuery.data;
  const rawRows: ReservationResponse[] = useMemo(() => {
    if (!data) return [];
    if (listTab === "arrivals") return data.arrivals;
    if (listTab === "in_house") return data.in_house;
    return data.departures;
  }, [data, listTab]);

  const rows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return rawRows.filter((res) => {
      if (channelFilter !== "all" && res.source !== channelFilter) return false;
      if (onlyOpenBalance && Number(res.balance_due) <= 0) return false;
      if (!q) return true;
      const haystack = [
        res.guest_name,
        res.room_number ?? "",
        res.id.slice(0, 8),
        res.partner_name ?? "",
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [rawRows, searchQuery, channelFilter, onlyOpenBalance]);

  function openReservationWorkspace(
    reservationId: string,
    initialTab: WorkspaceTabMode = "folio",
    initialEntryType: FolioEntryType = "payment",
  ) {
    setOpenMenuId(null);
    setWorkspace({ reservationId, initialTab, initialEntryType });
  }

  return (
    <section className="space-y-4">
      {/* Interactive OPERA KPI Tile Strip */}
      {data && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-7">
          <button
            type="button"
            aria-pressed={listTab === "arrivals"}
            onClick={() => setListTab("arrivals")}
            className={`rounded-xl border p-3.5 text-left shadow-sm transition-all ${
              listTab === "arrivals"
                ? "border-sky-500 bg-sky-50 ring-2 ring-sky-500/20"
                : "border-sky-200 bg-white hover:bg-sky-50/40"
            }`}
          >
            <p className="text-[11px] font-semibold uppercase tracking-wide text-sky-900">
              {m.frontDesk.arrivalsToday}
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-sky-950">
              {data.arrivals.length}
            </p>
          </button>

          <button
            type="button"
            aria-pressed={listTab === "in_house"}
            onClick={() => setListTab("in_house")}
            className={`rounded-xl border p-3.5 text-left shadow-sm transition-all ${
              listTab === "in_house"
                ? "border-emerald-500 bg-emerald-50 ring-2 ring-emerald-500/20"
                : "border-emerald-200 bg-white hover:bg-emerald-50/40"
            }`}
          >
            <p className="text-[11px] font-semibold uppercase tracking-wide text-emerald-900">
              {m.frontDesk.inHouse}
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-emerald-950">
              {data.in_house.length}
            </p>
          </button>

          <button
            type="button"
            aria-pressed={listTab === "departures"}
            onClick={() => setListTab("departures")}
            className={`rounded-xl border p-3.5 text-left shadow-sm transition-all ${
              listTab === "departures"
                ? "border-amber-500 bg-amber-50 ring-2 ring-amber-500/20"
                : "border-amber-200 bg-white hover:bg-amber-50/40"
            }`}
          >
            <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-900">
              {m.frontDesk.departuresToday}
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-amber-950">
              {data.departures.length}
            </p>
          </button>

          <div className="rounded-xl border border-stone-200 bg-white p-3.5 shadow-sm">
            <p className="text-[11px] font-medium uppercase tracking-wide text-stone-500">
              {m.frontDesk.occupancy}
            </p>
            <p className="mt-1 text-xl font-bold tabular-nums text-stone-900">
              {data.occupancy_pct}%
            </p>
            <p className="text-[11px] tabular-nums text-stone-500">
              {m.frontDesk.roomsOf(data.occupied_rooms, data.total_rooms)}
            </p>
          </div>

          <div className="rounded-xl border border-stone-200 bg-white p-3.5 shadow-sm">
            <p className="text-[11px] font-medium uppercase tracking-wide text-stone-500">
              {m.frontDesk.housekeeping}
            </p>
            <p className="mt-1 text-xl font-bold tabular-nums text-emerald-700">
              {data.available_clean_rooms}{" "}
              <span className="text-xs font-medium text-stone-500">{m.frontDesk.clean}</span>
            </p>
            <p className="text-[11px] tabular-nums text-red-700">
              {m.frontDesk.toClean(dirtyRoomCount)}
            </p>
          </div>

          <div className="rounded-xl border border-stone-200 bg-white p-3.5 shadow-sm">
            <p className="text-[11px] font-medium uppercase tracking-wide text-stone-500">
              {m.frontDesk.adrToday}
            </p>
            <p className="mt-1 text-xl font-bold tabular-nums text-stone-900">
              {formatEuro(data.adr_today)}
            </p>
          </div>

          <div className="rounded-xl border border-stone-200 bg-white p-3.5 shadow-sm">
            <p className="text-[11px] font-medium uppercase tracking-wide text-stone-500">
              {m.frontDesk.revparToday}
            </p>
            <p className="mt-1 text-xl font-bold tabular-nums text-stone-900">
              {formatEuro(data.revpar_today)}
            </p>
          </div>
        </div>
      )}

      <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <Users className="h-5 w-5 text-slate-700" aria-hidden="true" />
            <div>
              <h2 className="text-lg font-semibold text-stone-900">{m.frontDesk.title}</h2>
              {data && (
                <p className="text-xs text-stone-500">
                  {m.frontDesk.businessDate}{" "}
                  <span className="font-mono font-medium">{formatDate(data.business_date)}</span> ·{" "}
                  {m.frontDesk.expectedRevenue}{" "}
                  <span className="font-semibold tabular-nums text-stone-800">
                    {formatEuro(data.expected_room_revenue_today)}
                  </span>
                </p>
              )}
            </div>
          </div>

          <Button onClick={() => setShowNewBooking(true)}>
            <Plus className="h-4 w-4" aria-hidden="true" />
            {m.frontDesk.newBooking}
          </Button>
        </div>

        {/* OPERA Filter & Search Toolbar */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-y border-stone-200 bg-stone-50/70 px-3 py-2.5 rounded-xl">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setListTab("arrivals")}
              className={
                listTab === "arrivals"
                  ? "rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white"
                  : "rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
              }
            >
              {m.frontDesk.tabArrivals(data?.arrivals.length ?? 0)}
            </button>
            <button
              type="button"
              onClick={() => setListTab("in_house")}
              className={
                listTab === "in_house"
                  ? "rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white"
                  : "rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
              }
            >
              {m.frontDesk.tabInHouse(data?.in_house.length ?? 0)}
            </button>
            <button
              type="button"
              onClick={() => setListTab("departures")}
              className={
                listTab === "departures"
                  ? "rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white"
                  : "rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
              }
            >
              {m.frontDesk.tabDepartures(data?.departures.length ?? 0)}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-stone-400"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label={m.frontDesk.filterLabel}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={m.frontDesk.filterPlaceholder}
                className="w-56 rounded-lg border border-stone-300 bg-white py-1.5 pl-8 pr-2.5 text-xs text-stone-900 placeholder:text-stone-400 focus:border-slate-900 focus:outline-none"
              />
            </div>

            <select
              aria-label={m.frontDesk.channelLabel}
              value={channelFilter}
              onChange={(e) => setChannelFilter(e.target.value as ReservationSource | "all")}
              className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-800"
            >
              <option value="all">{m.frontDesk.allChannels}</option>
              {(["direct", "ota", "corporate", "to", "mice"] as const).map((s) => (
                <option key={s} value={s}>
                  {m.sources[s]}
                </option>
              ))}
            </select>

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50">
              <input
                type="checkbox"
                checked={onlyOpenBalance}
                onChange={(e) => setOnlyOpenBalance(e.target.checked)}
                className="rounded border-stone-300"
              />
              {m.frontDesk.onlyOpenBalance}
            </label>
          </div>
        </div>

        {actionError && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800"
          >
            {actionError}
          </div>
        )}

        {todayQuery.isPending && (
          <p className="mt-4 text-sm text-stone-600">{m.frontDesk.loading}</p>
        )}

        {todayQuery.isSuccess && rows.length === 0 && (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            {m.frontDesk.empty}
          </p>
        )}

        {rows.length > 0 && (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-stone-200 bg-stone-50/70 text-[11px] uppercase tracking-wider text-stone-500">
                  <th className="px-2.5 py-2.5 font-semibold">{m.frontDesk.colRoom}</th>
                  <th className="px-2.5 py-2.5 font-semibold">{m.frontDesk.colGuest}</th>
                  <th className="px-2.5 py-2.5 font-semibold">{m.frontDesk.colStay}</th>
                  <th className="px-2.5 py-2.5 font-semibold">{m.frontDesk.colChannel}</th>
                  <th className="px-2.5 py-2.5 text-right font-semibold">{m.frontDesk.colRate}</th>
                  <th className="px-2.5 py-2.5 text-right font-semibold">
                    {m.frontDesk.colBalance}
                  </th>
                  <th className="px-2.5 py-2.5 text-right font-semibold">
                    {m.frontDesk.colActions}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {rows.map((res) => {
                  const stClass = STATUS_BADGE[res.status];
                  const roomObj = res.room_number ? roomByNumber.get(res.room_number) : undefined;
                  const hkMeta = roomObj ? HK_META[roomObj.housekeeping_status] : null;
                  const dirtyArrivalWarning =
                    res.status === "confirmed" && roomObj?.housekeeping_status === "dirty";
                  const balanceNum = Number(res.balance_due);
                  const menuOpen = openMenuId === res.id;

                  return (
                    <tr key={res.id} className="hover:bg-stone-50/90">
                      <td className="whitespace-nowrap px-2.5 py-3">
                        {res.room_number ? (
                          <div className="space-y-1">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-xs font-semibold text-white">
                                {res.room_number}
                              </span>
                              {hkMeta && (
                                <span
                                  className={`inline-flex items-center gap-1 text-[11px] font-medium ${hkMeta.textClass}`}
                                >
                                  <span
                                    className={`h-2 w-2 rounded-full ${hkMeta.dotClass}`}
                                    aria-hidden="true"
                                  />
                                  {roomObj && m.hk[roomObj.housekeeping_status]}
                                </span>
                              )}
                            </div>
                            {dirtyArrivalWarning && (
                              <span className="inline-flex items-center gap-1 rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                {m.frontDesk.dirtyRoom}
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="rounded bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                            {m.frontDesk.toAssign}
                          </span>
                        )}
                      </td>

                      <td className="px-2.5 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openReservationWorkspace(res.id)}
                            className="text-left text-sm font-semibold text-stone-900 hover:text-sky-700 hover:underline"
                          >
                            {res.guest_name}
                          </button>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${stClass}`}
                          >
                            {m.resStatus[res.status]}
                          </span>
                        </div>
                        <p className="mt-0.5 text-[11px] text-stone-500">
                          <span className="font-mono text-stone-600">
                            #{res.id.slice(0, 8).toUpperCase()}
                          </span>{" "}
                          · {m.frontDesk.pax(res.adults, res.children)}
                          {res.notes ? ` · ${res.notes}` : ""}
                        </p>
                      </td>

                      <td className="whitespace-nowrap px-2.5 py-3 tabular-nums text-stone-700">
                        <p className="font-medium">
                          {formatDate(res.check_in)} → {formatDate(res.check_out)}
                        </p>
                        <p className="text-[11px] text-stone-500">{m.common.nights(res.nights)}</p>
                      </td>

                      <td className="px-2.5 py-3 text-stone-700">
                        <p className="font-medium">
                          {m.sources[res.source]}
                          {res.partner_name ? ` · ${res.partner_name}` : ""}
                        </p>
                        <p className="text-[11px] text-stone-500">{res.rate_plan}</p>
                      </td>

                      <td className="whitespace-nowrap px-2.5 py-3 text-right font-medium tabular-nums text-stone-900">
                        {formatEuro(res.nightly_rate)}
                      </td>

                      <td className="whitespace-nowrap px-2.5 py-3 text-right tabular-nums">
                        {balanceNum > 0 ? (
                          <span className="font-semibold text-amber-800">
                            {formatEuro(res.balance_due)}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                            {formatEuro(res.balance_due)}
                          </span>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-2.5 py-3 text-right">
                        <div className="relative inline-flex items-center gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openReservationWorkspace(res.id)}
                          >
                            <Receipt className="h-3.5 w-3.5" aria-hidden="true" />
                            {m.frontDesk.folio}
                          </Button>

                          {res.status === "confirmed" && (
                            <Button
                              size="sm"
                              disabled={quickCheckIn.isPending}
                              onClick={() => quickCheckIn.mutate(res.id)}
                            >
                              <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                              Check-in
                            </Button>
                          )}

                          {res.status === "checked_in" && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={quickCheckOut.isPending}
                              onClick={() => quickCheckOut.mutate(res.id)}
                            >
                              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                              Check-out
                            </Button>
                          )}

                          <div className="relative">
                            <Button
                              variant="ghost"
                              size="sm"
                              aria-label={m.frontDesk.actionsFor(res.guest_name)}
                              aria-expanded={menuOpen}
                              onClick={() => setOpenMenuId(menuOpen ? null : res.id)}
                            >
                              {m.frontDesk.actions}
                              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                            </Button>
                            {menuOpen && (
                              <div
                                role="menu"
                                className="absolute right-0 top-full z-20 mt-1 w-48 rounded-xl border border-stone-200 bg-white p-1 text-left shadow-lg"
                              >
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() =>
                                    openReservationWorkspace(res.id, "folio", "payment")
                                  }
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-stone-800 hover:bg-stone-100"
                                >
                                  <Receipt
                                    className="h-3.5 w-3.5 text-stone-500"
                                    aria-hidden="true"
                                  />
                                  {m.frontDesk.openFolio}
                                </button>
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() =>
                                    openReservationWorkspace(res.id, "folio", "payment")
                                  }
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-50"
                                >
                                  {m.frontDesk.recordPayment}
                                </button>
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() =>
                                    openReservationWorkspace(res.id, "folio", "charge")
                                  }
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-stone-800 hover:bg-stone-100"
                                >
                                  {m.frontDesk.postExtra}
                                </button>
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() =>
                                    openReservationWorkspace(res.id, "stay", "payment")
                                  }
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-stone-800 hover:bg-stone-100"
                                >
                                  <Sparkles
                                    className="h-3.5 w-3.5 text-stone-500"
                                    aria-hidden="true"
                                  />
                                  {m.frontDesk.editRoom}
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {workspace && (
        <ReservationFolioModal
          propertyId={propertyId}
          reservationId={workspace.reservationId}
          initialTab={workspace.initialTab}
          initialEntryType={workspace.initialEntryType}
          onClose={() => setWorkspace(null)}
        />
      )}

      {showNewBooking && (
        <NewReservationModal
          propertyId={propertyId}
          rooms={roomsQuery.data ?? []}
          onClose={() => setShowNewBooking(false)}
        />
      )}
    </section>
  );
}
