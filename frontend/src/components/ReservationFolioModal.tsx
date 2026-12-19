import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Banknote,
  BedDouble,
  CheckCircle2,
  CreditCard,
  LogIn,
  LogOut,
  IdCard,
  Percent,
  PlusCircle,
  Receipt,
  Undo2,
  Save,
  X,
  XCircle,
} from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState } from "react";

import { GuestRegistrationPanel } from "@/components/GuestRegistrationPanel";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  type CardBrand,
  type ChargeCategory,
  checkInReservation,
  checkOutReservation,
  createReservation,
  type FolioEntryType,
  type FolioTransactionResponse,
  formatEuro,
  getReservationFolio,
  type HousekeepingStatus,
  listAvailableRooms,
  listGuests,
  listPmsRooms,
  type PaymentMethod,
  postFolioAdjustment,
  postFolioTransaction,
  suggestCityTax,
  type ReservationSource,
  type ReservationStatus,
  type RoomResponse,
  updateReservation,
} from "@/lib/api/client";
import { currentMessages, formatDate, formatDateTime, useI18n } from "@/i18n";

export type WorkspaceTabMode = "folio" | "stay" | "guests";
type BillingWindowFilter = "all" | "window1" | "window2" | "payments";

const STATUS_BADGE: Record<ReservationStatus, string> = {
  confirmed: "bg-sky-100 text-sky-900",
  checked_in: "bg-emerald-100 text-emerald-900",
  checked_out: "bg-stone-200 text-stone-800",
  cancelled: "bg-red-100 text-red-800",
  no_show: "bg-amber-100 text-amber-900",
};

const HK_BADGE: Record<HousekeepingStatus, string> = {
  clean: "bg-emerald-50 text-emerald-800 border-emerald-200",
  inspecting: "bg-sky-50 text-sky-800 border-sky-200",
  dirty: "bg-red-50 text-red-800 border-red-200",
  out_of_order: "bg-stone-200 text-stone-700 border-stone-300",
};

function getBillingWindow(tx: FolioTransactionResponse): "window1" | "window2" | "payments" {
  if (tx.entry_type === "payment" || tx.entry_type === "refund") return "payments";
  if (tx.charge_category === "room" || tx.charge_category === "city_tax") return "window1";
  return "window2";
}

function localIsoDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function formatDateTimeShort(iso: string): string {
  return Number.isNaN(new Date(iso).getTime()) ? iso.slice(0, 10) : formatDateTime(iso);
}

interface ReservationFolioModalProps {
  propertyId: string;
  reservationId: string;
  initialTab?: WorkspaceTabMode;
  initialEntryType?: FolioEntryType;
  onClose: () => void;
}

export function ReservationFolioModal({
  propertyId,
  reservationId,
  initialTab = "folio",
  initialEntryType = "payment",
  onClose,
}: ReservationFolioModalProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const [workspaceTab, setWorkspaceTab] = useState<WorkspaceTabMode>(initialTab);
  const guestsQuery = useQuery({
    queryKey: ["guests", propertyId, reservationId],
    queryFn: () => listGuests(propertyId, reservationId),
  });
  const [windowFilter, setWindowFilter] = useState<BillingWindowFilter>("all");
  const [entryType, setEntryType] = useState<FolioEntryType>(initialEntryType);
  const [chargeCategory, setChargeCategory] = useState<ChargeCategory>("minibar");
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("card");
  const [cardBrand, setCardBrand] = useState<CardBrand>("visa");
  const [description, setDescription] = useState(
    initialEntryType === "charge"
      ? currentMessages().folio.chargeDescriptions.minibar
      : currentMessages().folio.paymentDescription,
  );
  const [amount, setAmount] = useState("");
  // Description / amount still as the form filled them (not typed by the operator).
  const [descriptionAuto, setDescriptionAuto] = useState(true);
  const [amountAuto, setAmountAuto] = useState(true);
  const [assignRoom, setAssignRoom] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [adjustMode, setAdjustMode] = useState<"storno" | "sconto" | null>(null);
  const [adjustTarget, setAdjustTarget] = useState<FolioTransactionResponse | null>(null);
  const [adjAmount, setAdjAmount] = useState("");
  const [adjReason, setAdjReason] = useState("");
  const [adjCategory, setAdjCategory] = useState<ChargeCategory>("room");
  const [staySaveOk, setStaySaveOk] = useState(false);

  // Stay modification form state
  const [editEmail, setEditEmail] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editAdults, setEditAdults] = useState(2);
  const [editChildren, setEditChildren] = useState(0);
  const [editRoomNumber, setEditRoomNumber] = useState("");
  const [editNightlyRate, setEditNightlyRate] = useState("");
  const [editNotes, setEditNotes] = useState("");

  const folioQuery = useQuery({
    queryKey: ["pms", "folio", propertyId, reservationId],
    queryFn: () => getReservationFolio(propertyId, reservationId),
  });

  const roomsQuery = useQuery({
    queryKey: ["pms", "rooms", propertyId],
    queryFn: () => listPmsRooms(propertyId),
  });

  const folio = folioQuery.data;
  const res = folio?.reservation;

  const wantsCityTax = entryType === "charge" && chargeCategory === "city_tax";
  const cityTaxQuery = useQuery({
    queryKey: ["pms", "city-tax", propertyId, reservationId],
    queryFn: () => suggestCityTax(propertyId, reservationId),
    enabled: wantsCityTax,
  });
  const cityTax = wantsCityTax ? cityTaxQuery.data : undefined;
  useEffect(() => {
    if (!cityTax) return;
    if (descriptionAuto) {
      setDescription(
        currentMessages().folio.cityTaxDescription(
          cityTax.taxable_guests,
          cityTax.taxable_nights,
          formatEuro(cityTax.rate),
        ),
      );
    }
    if (amountAuto) setAmount(Number(cityTax.amount) > 0 ? String(cityTax.amount) : "");
  }, [cityTax, descriptionAuto, amountAuto]);

  function changeChargeCategory(next: ChargeCategory) {
    setChargeCategory(next);
    if (descriptionAuto || description.trim() === "") {
      setDescription(m.folio.chargeDescriptions[next]);
      setDescriptionAuto(true);
    }
    if (amountAuto) setAmount("");
  }

  useEffect(() => {
    if (!res) return;
    setEditEmail(res.guest_email ?? "");
    setEditPhone(res.guest_phone ?? "");
    setEditAdults(res.adults);
    setEditChildren(res.children);
    setEditRoomNumber(res.room_number ?? "");
    setEditNightlyRate(String(res.nightly_rate));
    setEditNotes(res.notes ?? "");
  }, [res]);

  // Rooms the guest can move to: free for the (remaining) stay. An in-house guest moves now,
  // so only clean rooms nobody is staying in; a future booking only needs the dates free.
  const today = localIsoDate(new Date());
  const inHouse = res?.status === "checked_in";
  const availFrom = res ? (inHouse && res.check_in < today ? today : res.check_in) : "";
  const canMove =
    !!res && (res.status === "confirmed" || inHouse) && availFrom < (res?.check_out ?? "");
  const availableQuery = useQuery({
    queryKey: ["pms", "rooms", propertyId, "available", reservationId, availFrom, res?.check_out],
    queryFn: () =>
      listAvailableRooms(propertyId, {
        checkIn: availFrom,
        checkOut: res?.check_out ?? "",
        excludeReservationId: reservationId,
        onlyClean: inHouse,
      }),
    enabled: canMove,
  });
  const roomChoices = useMemo(() => {
    const free = availableQuery.data ?? [];
    const current = (roomsQuery.data ?? []).find((r) => r.number === res?.room_number);
    const list = current && !free.some((r) => r.id === current.id) ? [current, ...free] : free;
    return [...list].sort((a, b) => a.number.localeCompare(b.number, "it", { numeric: true }));
  }, [availableQuery.data, roomsQuery.data, res?.room_number]);
  const checkInChoices = useMemo(() => {
    const free = new Set((availableQuery.data ?? []).map((r) => r.id));
    return (roomsQuery.data ?? []).filter(
      (r) => free.has(r.id) && !r.is_occupied && r.housekeeping_status === "clean",
    );
  }, [availableQuery.data, roomsQuery.data]);

  const activeRoom = useMemo(() => {
    if (!res?.room_number) return null;
    return (roomsQuery.data ?? []).find((r) => r.number === res.room_number) ?? null;
  }, [roomsQuery.data, res?.room_number]);

  const windowStats = useMemo(() => {
    const entries = folio?.entries ?? [];
    let window1 = 0;
    let window2 = 0;
    let payments = 0;
    for (const tx of entries) {
      const raw = Number(tx.amount) || 0;
      // Storni (adjustment) reduce charges; storni of payments (refund) reduce what was paid.
      const val = tx.entry_type === "adjustment" || tx.entry_type === "refund" ? -raw : raw;
      const win = getBillingWindow(tx);
      if (win === "window1") window1 += val;
      else if (win === "window2") window2 += val;
      else payments += val;
    }
    return { window1, window2, payments };
  }, [folio?.entries]);

  const filteredEntries = useMemo(() => {
    const entries = folio?.entries ?? [];
    if (windowFilter === "all") return entries;
    return entries.filter((tx) => getBillingWindow(tx) === windowFilter);
  }, [folio?.entries, windowFilter]);

  function invalidateAllPms() {
    void queryClient.invalidateQueries({ queryKey: ["pms", "folio", propertyId, reservationId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "front-desk", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "calendar", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "revenue", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "tickets", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "city-tax", propertyId] });
  }

  const adjustMutation = useMutation({
    mutationFn: () =>
      postFolioAdjustment(propertyId, reservationId, {
        reason: adjReason.trim(),
        reverses_transaction_id: adjustTarget?.id ?? null,
        amount: adjAmount.trim() ? adjAmount.replace(",", ".") : null,
        charge_category: adjustMode === "sconto" ? adjCategory : null,
      }),
    onSuccess: () => {
      setActionError(null);
      closeAdjust();
      invalidateAllPms();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 403) {
        setActionError(m.folio.discountForbidden);
      } else {
        setActionError(err instanceof ApiError ? err.detail : m.folio.adjustError);
      }
    },
  });

  function openStorno(tx: FolioTransactionResponse) {
    const remaining = Number(tx.amount) - Number(tx.reversed_amount ?? 0);
    setAdjustMode("storno");
    setAdjustTarget(tx);
    setAdjAmount(remaining.toFixed(2));
    setAdjReason("");
  }

  function openSconto() {
    setAdjustMode("sconto");
    setAdjustTarget(null);
    setAdjAmount("");
    setAdjReason("");
  }

  function closeAdjust() {
    setAdjustMode(null);
    setAdjustTarget(null);
    setAdjAmount("");
    setAdjReason("");
  }

  function handleAdjustSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (adjReason.trim().length < 3) {
      setActionError(m.folio.reasonRequired);
      return;
    }
    adjustMutation.mutate();
  }

  const postTxMutation = useMutation({
    mutationFn: () =>
      postFolioTransaction(propertyId, reservationId, {
        entry_type: entryType,
        amount: amount.replace(",", "."),
        description: description.trim(),
        charge_category: entryType === "charge" ? chargeCategory : null,
        payment_method: entryType === "payment" ? paymentMethod : null,
        card_brand: entryType === "payment" && paymentMethod === "card" ? cardBrand : null,
      }),
    onSuccess: () => {
      setActionError(null);
      setAmount("");
      setAmountAuto(true);
      invalidateAllPms();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.folio.postError);
    },
  });

  const checkInMutation = useMutation({
    mutationFn: () => checkInReservation(propertyId, reservationId, assignRoom || undefined),
    onSuccess: () => {
      setActionError(null);
      invalidateAllPms();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.folio.checkInError);
    },
  });

  const checkOutMutation = useMutation({
    mutationFn: () => checkOutReservation(propertyId, reservationId),
    onSuccess: () => {
      setActionError(null);
      invalidateAllPms();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.folio.checkOutError);
    },
  });

  const cancelMutation = useMutation({
    mutationFn: () => updateReservation(propertyId, reservationId, { status: "cancelled" }),
    onSuccess: () => {
      setActionError(null);
      invalidateAllPms();
      onClose();
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : m.folio.cancelError);
    },
  });

  const updateStayMutation = useMutation({
    mutationFn: () =>
      updateReservation(propertyId, reservationId, {
        guest_email: editEmail.trim() || null,
        guest_phone: editPhone.trim() || null,
        adults: editAdults,
        children: editChildren,
        room_number: editRoomNumber || null,
        nightly_rate: editNightlyRate.replace(",", ".") || null,
        notes: editNotes.trim() || null,
      }),
    onSuccess: () => {
      setActionError(null);
      setStaySaveOk(true);
      invalidateAllPms();
    },
    onError: (err) => {
      setStaySaveOk(false);
      setActionError(err instanceof ApiError ? err.detail : m.folio.updateError);
    },
  });

  function handlePostSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!amount.trim()) return;
    postTxMutation.mutate();
  }

  function handleStaySubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setStaySaveOk(false);
    updateStayMutation.mutate();
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={m.folio.dialogLabel}
      className="fixed inset-0 z-50 flex justify-end bg-stone-950/45 backdrop-blur-[1px]"
    >
      {/* OPERA Cloud Slide-Over Reservation Workspace */}
      <div className="flex h-full w-full max-w-3xl flex-col border-l border-stone-200 bg-white shadow-2xl">
        {/* Sticky Guest Business Card Header */}
        <div className="shrink-0 border-b border-stone-200 bg-slate-900 px-6 py-4 text-white">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Receipt className="h-4 w-4 text-amber-400" aria-hidden="true" />
                <h2 className="truncate text-lg font-semibold text-white">
                  {res ? res.guest_name : m.folio.loading}
                </h2>
                {res && (
                  <>
                    <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs text-amber-300">
                      #{res.id.slice(0, 8).toUpperCase()}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${STATUS_BADGE[res.status]}`}
                    >
                      {m.resStatus[res.status]}
                    </span>
                  </>
                )}
              </div>

              {res && (
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-300">
                  <span className="inline-flex items-center gap-1 font-medium text-white">
                    <BedDouble className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                    {m.folio.roomOrUnassigned(res.room_number)}
                  </span>
                  {activeRoom && (
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${HK_BADGE[activeRoom.housekeeping_status]}`}
                    >
                      {m.hk[activeRoom.housekeeping_status]}
                    </span>
                  )}
                  <span>·</span>
                  <span className="tabular-nums">
                    {formatDate(res.check_in)} → {formatDate(res.check_out)} (
                    {m.common.nights(res.nights)})
                  </span>
                  <span>·</span>
                  <span>
                    {res.rate_plan} · {formatEuro(res.nightly_rate)}/n
                  </span>
                </div>
              )}
            </div>

            <Button
              variant="ghost"
              size="sm"
              onClick={onClose}
              aria-label={m.folio.close}
              className="text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>

          {res && (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-700/80 bg-slate-800/70 px-4 py-3">
              <div className="grid grid-cols-3 gap-5 text-xs">
                <div>
                  <span className="text-slate-400">{m.folio.totalCharges}</span>
                  <p className="text-base font-bold tabular-nums text-white">
                    {formatEuro(res.total_charges)}
                  </p>
                </div>
                <div>
                  <span className="text-slate-400">{m.folio.paid}</span>
                  <p className="text-base font-bold tabular-nums text-emerald-400">
                    {formatEuro(res.total_paid)}
                  </p>
                </div>
                <div>
                  <span className="text-slate-400">{m.folio.balance}</span>
                  <p
                    className={
                      Number(res.balance_due) > 0
                        ? "text-base font-bold tabular-nums text-amber-300"
                        : "text-base font-bold tabular-nums text-emerald-400"
                    }
                  >
                    {formatEuro(res.balance_due)}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {(res.status === "confirmed" || res.status === "checked_in") &&
                  guestsQuery.isSuccess &&
                  guestsQuery.data.length === 0 && (
                    <button
                      type="button"
                      onClick={() => setWorkspaceTab("guests")}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-400/60 bg-amber-400/10 px-2.5 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-400/20"
                    >
                      <IdCard className="h-4 w-4" aria-hidden="true" />
                      {m.folio.guestCardMissing}
                    </button>
                  )}
                {res.status === "confirmed" && (
                  <>
                    {!res.room_number && (
                      <select
                        aria-label={m.folio.assignRoom}
                        value={assignRoom}
                        onChange={(e) => setAssignRoom(e.target.value)}
                        className="rounded-lg border border-slate-600 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
                      >
                        <option value="">{m.folio.chooseRoom}</option>
                        {checkInChoices.map((r) => (
                          <option key={r.id} value={r.number}>
                            {r.number} ({m.roomCategories[r.category]})
                          </option>
                        ))}
                      </select>
                    )}
                    <Button
                      size="sm"
                      disabled={checkInMutation.isPending}
                      onClick={() => checkInMutation.mutate()}
                      className="bg-emerald-600 text-white hover:bg-emerald-500"
                    >
                      <LogIn className="h-4 w-4" aria-hidden="true" />
                      Check-in
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={cancelMutation.isPending}
                      onClick={() => cancelMutation.mutate()}
                      className="border-slate-600 bg-slate-800 text-slate-200 hover:bg-slate-700"
                    >
                      <XCircle className="h-4 w-4" aria-hidden="true" />
                      {m.folio.cancelBooking}
                    </Button>
                  </>
                )}

                {res.status === "checked_in" && (
                  <Button
                    size="sm"
                    disabled={checkOutMutation.isPending}
                    onClick={() => checkOutMutation.mutate()}
                    className="bg-amber-500 text-slate-950 hover:bg-amber-400"
                  >
                    <LogOut className="h-4 w-4" aria-hidden="true" />
                    Check-out
                  </Button>
                )}
              </div>
            </div>
          )}

          {/* Contextual Workspace Tabs */}
          <div className="mt-3 flex gap-1.5 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setWorkspaceTab("folio");
              }}
              className={
                workspaceTab === "folio"
                  ? "rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-slate-900"
                  : "rounded-lg px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
              }
            >
              {m.folio.tabFolio}
            </button>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setStaySaveOk(false);
                setWorkspaceTab("stay");
              }}
              className={
                workspaceTab === "stay"
                  ? "rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-slate-900"
                  : "rounded-lg px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
              }
            >
              {m.folio.tabStay}
            </button>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setWorkspaceTab("guests");
              }}
              className={
                workspaceTab === "guests"
                  ? "rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-slate-900"
                  : "rounded-lg px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
              }
            >
              {m.folio.tabGuests}
            </button>
          </div>
        </div>

        {/* Scrollable Workspace Content */}
        <div className="flex-1 overflow-y-auto p-6">
          {folioQuery.isPending && <p className="text-sm text-stone-600">{m.folio.loadingFolio}</p>}

          {actionError && (
            <div
              role="alert"
              className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs text-red-800"
            >
              {actionError}
            </div>
          )}

          {res && folio && workspaceTab === "folio" && (
            <div className="space-y-6">
              {/* Post new charge or payment */}
              <form
                onSubmit={handlePostSubmit}
                className="space-y-3 rounded-xl border border-stone-200 bg-stone-50/70 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-stone-900">{m.folio.postTitle}</h3>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setEntryType("payment");
                        setDescription(m.folio.paymentDescription);
                        if (Number(res.balance_due) > 0) setAmount(String(res.balance_due));
                      }}
                      className={
                        entryType === "payment"
                          ? "inline-flex items-center gap-1 rounded-full bg-emerald-700 px-3 py-1 text-xs font-medium text-white"
                          : "inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs font-medium text-stone-700"
                      }
                    >
                      <Banknote className="h-3.5 w-3.5" aria-hidden="true" />
                      {m.folio.payment}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEntryType("charge");
                        setDescription(m.folio.chargeDescriptions[chargeCategory]);
                        setDescriptionAuto(true);
                      }}
                      className={
                        entryType === "charge"
                          ? "inline-flex items-center gap-1 rounded-full bg-slate-900 px-3 py-1 text-xs font-medium text-white"
                          : "inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs font-medium text-stone-700"
                      }
                    >
                      <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      {m.folio.charge}
                    </button>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-4">
                  {entryType === "payment" ? (
                    <>
                      <div>
                        <label className="block text-xs font-medium text-stone-700">
                          {m.folio.method}
                        </label>
                        <select
                          aria-label={m.folio.methodLabel}
                          value={paymentMethod}
                          onChange={(e) => setPaymentMethod(e.target.value as PaymentMethod)}
                          className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                        >
                          {Object.entries(m.paymentMethods).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                      </div>
                      {paymentMethod === "card" && (
                        <div>
                          <label className="block text-xs font-medium text-stone-700">
                            {m.folio.cardBrand}
                          </label>
                          <select
                            aria-label={m.folio.cardBrandLabel}
                            value={cardBrand}
                            onChange={(e) => setCardBrand(e.target.value as CardBrand)}
                            className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                          >
                            {Object.entries(m.cardBrands).map(([k, v]) => (
                              <option key={k} value={k}>
                                {v}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                    </>
                  ) : (
                    <div>
                      <label className="block text-xs font-medium text-stone-700">
                        {m.folio.category}
                      </label>
                      <select
                        aria-label={m.folio.categoryLabel}
                        value={chargeCategory}
                        onChange={(e) => changeChargeCategory(e.target.value as ChargeCategory)}
                        className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                      >
                        {Object.entries(m.charges).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  <div
                    className={
                      entryType === "payment" && paymentMethod === "card" ? "" : "sm:col-span-2"
                    }
                  >
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.description}
                    </label>
                    <input
                      type="text"
                      required
                      value={description}
                      onChange={(e) => {
                        setDescription(e.target.value);
                        setDescriptionAuto(false);
                      }}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                    />
                  </div>

                  {wantsCityTax && cityTax && (
                    <p
                      role="note"
                      className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900 sm:col-span-2"
                    >
                      {Number(cityTax.amount) > 0 ? (
                        <>
                          {m.folio.cityTaxSuggested} <strong>{formatEuro(cityTax.amount)}</strong> ·{" "}
                          {m.folio.cityTaxCalc(
                            cityTax.taxable_guests,
                            cityTax.taxable_nights,
                            formatEuro(cityTax.rate),
                          )}
                          {cityTax.city ? ` (${m.folio.cityOf(cityTax.city)})` : ""}
                          {Number(cityTax.already_charged) > 0
                            ? ` · ${m.folio.alreadyCharged(formatEuro(cityTax.already_charged))}`
                            : ""}
                        </>
                      ) : (
                        <>
                          {m.folio.cityTaxFull(formatEuro(cityTax.already_charged))}
                          {cityTax.city ? ` ${m.folio.cityOf(cityTax.city)}.` : ""}
                        </>
                      )}
                    </p>
                  )}

                  <div>
                    <div className="flex items-center justify-between gap-1">
                      <label className="block text-xs font-medium text-stone-700">
                        {m.folio.amount}
                      </label>
                      {entryType === "payment" && Number(res.balance_due) > 0 && (
                        <button
                          type="button"
                          onClick={() => {
                            setAmount(String(res.balance_due));
                            setDescription(m.folio.paymentDescription);
                          }}
                          className="text-[11px] font-semibold text-emerald-700 hover:underline"
                        >
                          {m.folio.payAll(formatEuro(res.balance_due))}
                        </button>
                      )}
                    </div>
                    <div className="mt-1 flex gap-1.5">
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        required
                        aria-label={m.folio.amountLabel}
                        placeholder={String(res.balance_due)}
                        value={amount}
                        onChange={(e) => {
                          setAmount(e.target.value);
                          setAmountAuto(false);
                        }}
                        className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                      />
                      <Button type="submit" size="sm" disabled={postTxMutation.isPending}>
                        {m.folio.post}
                      </Button>
                    </div>
                  </div>
                </div>
              </form>

              {/* OPERA Billing Windows Filter */}
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-stone-900">{m.folio.statement}</h3>
                    <button
                      type="button"
                      onClick={openSconto}
                      className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                    >
                      <Percent className="h-3 w-3" aria-hidden="true" />
                      {m.folio.discount}
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => setWindowFilter("all")}
                      className={
                        windowFilter === "all"
                          ? "rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white"
                          : "rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-50"
                      }
                    >
                      {m.folio.allEntries(folio.entries.length)}
                    </button>
                    <button
                      type="button"
                      onClick={() => setWindowFilter("window1")}
                      className={
                        windowFilter === "window1"
                          ? "rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white"
                          : "rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-50"
                      }
                    >
                      {m.folio.window1(formatEuro(windowStats.window1))}
                    </button>
                    <button
                      type="button"
                      onClick={() => setWindowFilter("window2")}
                      className={
                        windowFilter === "window2"
                          ? "rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white"
                          : "rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-50"
                      }
                    >
                      {m.folio.window2(formatEuro(windowStats.window2))}
                    </button>
                    <button
                      type="button"
                      onClick={() => setWindowFilter("payments")}
                      className={
                        windowFilter === "payments"
                          ? "rounded-lg bg-emerald-700 px-2.5 py-1 text-[11px] font-semibold text-white"
                          : "rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-50"
                      }
                    >
                      {m.folio.payments(formatEuro(windowStats.payments))}
                    </button>
                  </div>
                </div>

                {adjustMode && (
                  <form
                    onSubmit={handleAdjustSubmit}
                    aria-label={adjustMode === "storno" ? m.folio.stornoForm : m.folio.discountForm}
                    className="mt-2.5 space-y-3 rounded-xl border border-amber-300 bg-amber-50/70 p-4"
                  >
                    <h4 className="text-sm font-semibold text-amber-950">
                      {adjustMode === "storno" && adjustTarget
                        ? m.folio.stornoOf(adjustTarget.description)
                        : m.folio.discountForm}
                    </h4>
                    <p className="text-xs text-amber-900">
                      {adjustMode === "storno" ? m.folio.stornoHelp : m.folio.discountHelp}
                    </p>
                    <div className="grid gap-3 sm:grid-cols-3">
                      {adjustMode === "sconto" && (
                        <div>
                          <label
                            htmlFor="adj-category"
                            className="block text-xs font-medium text-stone-700"
                          >
                            {m.folio.item}
                          </label>
                          <select
                            id="adj-category"
                            value={adjCategory}
                            onChange={(e) => setAdjCategory(e.target.value as ChargeCategory)}
                            className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                          >
                            {Object.entries(m.charges).map(([k, v]) => (
                              <option key={k} value={k}>
                                {v}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                      <div>
                        <label
                          htmlFor="adj-amount"
                          className="block text-xs font-medium text-stone-700"
                        >
                          {m.folio.amount}
                        </label>
                        <input
                          id="adj-amount"
                          inputMode="decimal"
                          value={adjAmount}
                          onChange={(e) => setAdjAmount(e.target.value)}
                          required={adjustMode === "sconto"}
                          className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs tabular-nums"
                        />
                      </div>
                      <div className={adjustMode === "sconto" ? "" : "sm:col-span-2"}>
                        <label
                          htmlFor="adj-reason"
                          className="block text-xs font-medium text-stone-700"
                        >
                          {m.folio.reason}
                        </label>
                        <input
                          id="adj-reason"
                          value={adjReason}
                          onChange={(e) => setAdjReason(e.target.value)}
                          placeholder={
                            adjustMode === "storno"
                              ? m.folio.stornoPlaceholder
                              : m.folio.discountPlaceholder
                          }
                          required
                          minLength={3}
                          maxLength={300}
                          className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end gap-2">
                      <Button type="button" variant="outline" size="sm" onClick={closeAdjust}>
                        {m.common.cancel}
                      </Button>
                      <Button type="submit" size="sm" disabled={adjustMutation.isPending}>
                        {adjustMode === "storno" ? m.folio.confirmStorno : m.folio.applyDiscount}
                      </Button>
                    </div>
                  </form>
                )}

                <div className="mt-2.5 overflow-x-auto rounded-xl border border-stone-200">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-stone-50 text-[11px] uppercase tracking-wider text-stone-500">
                      <tr>
                        <th className="px-3 py-2 font-semibold">{m.folio.colDate}</th>
                        <th className="px-3 py-2 font-semibold">{m.folio.colWindow}</th>
                        <th className="px-3 py-2 font-semibold">{m.folio.colType}</th>
                        <th className="px-3 py-2 font-semibold">{m.folio.colDetail}</th>
                        <th className="px-3 py-2 text-right font-semibold">{m.folio.colAmount}</th>
                        <th className="px-3 py-2">
                          <span className="sr-only">{m.folio.colActions}</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      {filteredEntries.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-3 py-5 text-center text-stone-500">
                            {m.folio.noEntries}
                          </td>
                        </tr>
                      ) : (
                        filteredEntries.map((tx) => {
                          const win = getBillingWindow(tx);
                          const isStorno =
                            tx.entry_type === "adjustment" || tx.entry_type === "refund";
                          const remaining = Number(tx.amount) - Number(tx.reversed_amount ?? 0);
                          const fullyReversed = !isStorno && remaining <= 0;
                          return (
                            <tr key={tx.id}>
                              <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-stone-500">
                                {formatDateTimeShort(tx.posted_at)}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2.5">
                                <span
                                  className={
                                    win === "payments"
                                      ? "rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-700"
                                      : win === "window1"
                                        ? "rounded bg-sky-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-sky-700"
                                        : "rounded bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-800"
                                  }
                                >
                                  {win === "payments" ? "PAY" : win === "window1" ? "W1" : "W2"}
                                </span>
                              </td>
                              <td className="whitespace-nowrap px-3 py-2.5">
                                {isStorno ? (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-900">
                                    <Undo2 className="h-3 w-3" aria-hidden="true" />
                                    {tx.entry_type === "refund"
                                      ? m.folio.refundStorno
                                      : tx.reverses_id
                                        ? m.folio.storno
                                        : m.folio.discount}
                                  </span>
                                ) : tx.entry_type === "charge" ? (
                                  <span className="rounded-full bg-stone-100 px-2 py-0.5 font-medium text-stone-800">
                                    {tx.charge_category
                                      ? m.charges[tx.charge_category]
                                      : m.folio.chargeGeneric}
                                  </span>
                                ) : (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-800">
                                    <CreditCard className="h-3 w-3" aria-hidden="true" />
                                    {tx.payment_method
                                      ? m.paymentMethods[tx.payment_method]
                                      : m.folio.paymentGeneric}
                                    {tx.card_brand ? ` · ${m.cardBrands[tx.card_brand]}` : ""}
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-stone-800">
                                <span
                                  className={fullyReversed ? "text-stone-400 line-through" : ""}
                                >
                                  {tx.description}
                                </span>
                                {fullyReversed && (
                                  <span className="ml-1.5 rounded bg-stone-100 px-1.5 py-0.5 text-[10px] font-semibold text-stone-600">
                                    {m.folio.reversed}
                                  </span>
                                )}
                                {tx.reason && (
                                  <span className="mt-0.5 block text-[11px] text-stone-500">
                                    {m.folio.reasonLine(tx.reason)}
                                  </span>
                                )}
                              </td>
                              <td
                                className={
                                  tx.entry_type === "payment"
                                    ? "whitespace-nowrap px-3 py-2.5 text-right font-semibold tabular-nums text-emerald-700"
                                    : isStorno
                                      ? "whitespace-nowrap px-3 py-2.5 text-right font-semibold tabular-nums text-amber-800"
                                      : "whitespace-nowrap px-3 py-2.5 text-right font-semibold tabular-nums text-stone-900"
                                }
                              >
                                {tx.entry_type === "payment" || tx.entry_type === "adjustment"
                                  ? `- ${formatEuro(tx.amount)}`
                                  : tx.entry_type === "refund"
                                    ? `+ ${formatEuro(tx.amount)}`
                                    : formatEuro(tx.amount)}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2.5 text-right">
                                {!isStorno && remaining > 0 && (
                                  <button
                                    type="button"
                                    onClick={() => openStorno(tx)}
                                    aria-label={m.folio.stornoAria(tx.description)}
                                    className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-1 text-[11px] font-medium text-stone-700 hover:bg-amber-50 hover:text-amber-900"
                                  >
                                    <Undo2 className="h-3 w-3" aria-hidden="true" />
                                    {m.folio.stornoButton}
                                  </button>
                                )}
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {res && workspaceTab === "guests" && (
            <GuestRegistrationPanel propertyId={propertyId} reservation={res} />
          )}

          {res && workspaceTab === "stay" && (
            <form onSubmit={handleStaySubmit} className="space-y-4">
              <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-4">
                <h3 className="text-sm font-semibold text-stone-900">{m.folio.stayTitle}</h3>
                <p className="mt-0.5 text-xs text-stone-500">{m.folio.stayIntro}</p>

                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.guestEmail}
                    </label>
                    <input
                      type="email"
                      value={editEmail}
                      onChange={(e) => setEditEmail(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.guestPhone}
                    </label>
                    <input
                      type="text"
                      value={editPhone}
                      onChange={(e) => setEditPhone(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.assignedRoom}
                    </label>
                    <select
                      aria-label={m.folio.assignedRoomLabel}
                      value={editRoomNumber}
                      onChange={(e) => setEditRoomNumber(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    >
                      <option value="">{m.folio.noRoom}</option>
                      {roomChoices.map((r) => (
                        <option key={r.id} value={r.number}>
                          {r.number} · {m.roomCategories[r.category]} ({m.hk[r.housekeeping_status]}
                          ){r.number === res.room_number ? m.folio.current : ""}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.nightlyRate}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={editNightlyRate}
                      onChange={(e) => setEditNightlyRate(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs tabular-nums"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.adults}
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={10}
                      value={editAdults}
                      onChange={(e) => setEditAdults(Number(e.target.value))}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.children}
                    </label>
                    <input
                      type="number"
                      min={0}
                      max={10}
                      value={editChildren}
                      onChange={(e) => setEditChildren(Number(e.target.value))}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    />
                  </div>

                  <div className="sm:col-span-2">
                    <label className="block text-xs font-medium text-stone-700">
                      {m.folio.notes}
                    </label>
                    <textarea
                      rows={3}
                      value={editNotes}
                      onChange={(e) => setEditNotes(e.target.value)}
                      placeholder={m.folio.notesPlaceholder}
                      className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs"
                    />
                  </div>
                </div>
              </div>

              {staySaveOk && (
                <div
                  role="status"
                  className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-medium text-emerald-800"
                >
                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                  {m.folio.staySaved}
                </div>
              )}

              <div className="flex justify-end">
                <Button type="submit" disabled={updateStayMutation.isPending}>
                  <Save className="h-4 w-4" aria-hidden="true" />
                  {m.folio.saveStay}
                </Button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

interface NewReservationModalProps {
  propertyId: string;
  rooms: RoomResponse[];
  defaultRoomNumber?: string;
  defaultCheckIn?: string;
  onClose: () => void;
}

export function NewReservationModal({
  propertyId,
  rooms,
  defaultRoomNumber = "",
  defaultCheckIn,
  onClose,
}: NewReservationModalProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const todayIso = new Date().toISOString().slice(0, 10);
  const initialCi = defaultCheckIn ?? todayIso;
  const nextDay = new Date(new Date(initialCi).getTime() + 86_400_000).toISOString().slice(0, 10);

  const selectedRoomObj = rooms.find((r) => r.number === defaultRoomNumber);

  const [guestName, setGuestName] = useState("");
  const [guestEmail, setGuestEmail] = useState("");
  const [guestPhone, setGuestPhone] = useState("");
  const [adults, setAdults] = useState(2);
  const [roomNumber, setRoomNumber] = useState(defaultRoomNumber);
  const [checkIn, setCheckIn] = useState(initialCi);
  const [checkOut, setCheckOut] = useState(nextDay);
  const [source, setSource] = useState<ReservationSource>("direct");
  const [partnerName, setPartnerName] = useState("");
  const [ratePlan, setRatePlan] = useState("BB_FLEX");
  const [nightlyRate, setNightlyRate] = useState(
    selectedRoomObj ? String(selectedRoomObj.base_rate) : "185.00",
  );
  const [notes, setNotes] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const createMutation = useMutation({
    mutationFn: () =>
      createReservation(propertyId, {
        guest_name: guestName.trim(),
        guest_email: guestEmail.trim() || null,
        guest_phone: guestPhone.trim() || null,
        adults,
        children: 0,
        room_number: roomNumber || null,
        check_in: checkIn,
        check_out: checkOut,
        source,
        partner_name: partnerName.trim() || null,
        rate_plan: ratePlan.trim() || "BAR",
        nightly_rate: nightlyRate || null,
        notes: notes.trim() || null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pms", "front-desk", propertyId] });
      void queryClient.invalidateQueries({ queryKey: ["pms", "calendar", propertyId] });
      void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
      void queryClient.invalidateQueries({ queryKey: ["pms", "revenue", propertyId] });
      onClose();
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : m.newBooking.createError);
    },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErrorMsg(null);
    createMutation.mutate();
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={m.newBooking.title}
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/50 p-4"
    >
      <div className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-stone-200 bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-stone-200 bg-slate-900 px-6 py-4 text-white">
          <h2 className="text-base font-semibold">{m.newBooking.title}</h2>
          <Button
            variant="ghost"
            size="sm"
            onClick={onClose}
            aria-label={m.common.close}
            className="text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>

        <form onSubmit={handleSubmit} className="grid gap-4 p-6 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.guestName}
            </label>
            <input
              type="text"
              required
              aria-label={m.newBooking.guestNameLabel}
              value={guestName}
              onChange={(e) => setGuestName(e.target.value)}
              placeholder={m.newBooking.guestNamePlaceholder}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">{m.newBooking.email}</label>
            <input
              type="email"
              value={guestEmail}
              onChange={(e) => setGuestEmail(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">{m.newBooking.phone}</label>
            <input
              type="text"
              value={guestPhone}
              onChange={(e) => setGuestPhone(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.checkIn}
            </label>
            <input
              type="date"
              required
              value={checkIn}
              onChange={(e) => setCheckIn(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.checkOut}
            </label>
            <input
              type="date"
              required
              value={checkOut}
              onChange={(e) => setCheckOut(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">{m.newBooking.room}</label>
            <select
              aria-label={m.newBooking.roomLabel}
              value={roomNumber}
              onChange={(e) => {
                const num = e.target.value;
                setRoomNumber(num);
                const r = rooms.find((item) => item.number === num);
                if (r) setNightlyRate(String(r.base_rate));
              }}
              className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">{m.newBooking.assignAtCheckIn}</option>
              {rooms
                .filter((r) => r.housekeeping_status !== "out_of_order")
                .map((r) => (
                  <option key={r.id} value={r.number}>
                    {m.newBooking.roomOption(
                      r.number,
                      m.roomCategories[r.category],
                      formatEuro(r.base_rate),
                    )}
                  </option>
                ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.nightlyRate}
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              required
              value={nightlyRate}
              onChange={(e) => setNightlyRate(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.channel}
            </label>
            <select
              value={source}
              onChange={(e) => setSource(e.target.value as ReservationSource)}
              className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm"
            >
              <option value="direct">{m.sources.direct}</option>
              <option value="ota">{m.newBooking.sourceOta}</option>
              <option value="to">{m.sources.to}</option>
              <option value="corporate">{m.sources.corporate}</option>
              <option value="mice">{m.newBooking.sourceMice}</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.adults}
            </label>
            <input
              type="number"
              min={1}
              max={10}
              value={adults}
              onChange={(e) => setAdults(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.partner}
            </label>
            <input
              type="text"
              value={partnerName}
              onChange={(e) => setPartnerName(e.target.value)}
              placeholder={m.newBooking.partnerPlaceholder}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700">
              {m.newBooking.ratePlan}
            </label>
            <input
              type="text"
              value={ratePlan}
              onChange={(e) => setRatePlan(e.target.value)}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-stone-700">{m.newBooking.notes}</label>
            <input
              type="text"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder={m.newBooking.notesPlaceholder}
              className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
            />
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 sm:col-span-2"
            >
              {errorMsg}
            </div>
          )}

          <div className="flex justify-end gap-2 sm:col-span-2">
            <Button variant="outline" type="button" onClick={onClose}>
              {m.common.cancel}
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              {m.newBooking.create}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
