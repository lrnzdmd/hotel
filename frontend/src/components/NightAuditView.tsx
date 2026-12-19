import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Lock, MoonStar, Undo2, Wallet } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  ApiError,
  closeBusinessDay,
  formatEuro,
  getNightAudit,
  type NightAuditCloseResponse,
  type ReservationResponse,
} from "@/lib/api/client";
import { formatDate, formatDateTime, useI18n } from "@/i18n";

interface NightAuditViewProps {
  propertyId: string;
  onOpenReservation?: (reservationId: string) => void;
}

function localIsoDate(d = new Date()): string {
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${month}-${day}`;
}

const formatDay = formatDate;

function formatTime(iso: string): string {
  return Number.isNaN(new Date(iso).getTime()) ? iso : formatDateTime(iso);
}

interface GuestListProps {
  title: string;
  empty: string;
  guests: ReservationResponse[];
  detail: (r: ReservationResponse) => string;
  tone: "amber" | "red" | "stone";
  onOpenReservation?: (reservationId: string) => void;
}

function GuestList({ title, empty, guests, detail, tone, onOpenReservation }: GuestListProps) {
  const border =
    tone === "red" && guests.length > 0
      ? "border-red-200"
      : tone === "amber" && guests.length > 0
        ? "border-amber-200"
        : "border-stone-200";
  return (
    <div className={`rounded-2xl border ${border} bg-white p-5 shadow-sm`}>
      <h3 className="text-sm font-semibold text-stone-900">
        {title} <span className="text-stone-400">({guests.length})</span>
      </h3>
      {guests.length === 0 ? (
        <p className="mt-2 text-xs text-stone-500">{empty}</p>
      ) : (
        <ul className="mt-3 divide-y divide-stone-100">
          {guests.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              {onOpenReservation ? (
                <button
                  type="button"
                  onClick={() => onOpenReservation(r.id)}
                  className="text-left font-medium text-stone-900 underline-offset-2 hover:underline"
                >
                  {r.guest_name}
                </button>
              ) : (
                <span className="font-medium text-stone-900">{r.guest_name}</span>
              )}
              <span className="text-right text-xs text-stone-600">{detail(r)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function NightAuditView({ propertyId, onOpenReservation }: NightAuditViewProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const today = localIsoDate();
  const [businessDate, setBusinessDate] = useState(today);
  const [markNoShows, setMarkNoShows] = useState(true);
  const [notes, setNotes] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [closeError, setCloseError] = useState<string | null>(null);
  const [closeResult, setCloseResult] = useState<NightAuditCloseResponse | null>(null);

  const auditQuery = useQuery({
    queryKey: ["pms", "night-audit", propertyId, businessDate],
    queryFn: () => getNightAudit(propertyId, businessDate),
  });
  const audit = auditQuery.data;

  const closeMutation = useMutation({
    mutationFn: () =>
      closeBusinessDay(propertyId, {
        business_date: businessDate,
        mark_no_shows: markNoShows,
        notes: notes.trim() || null,
      }),
    onSuccess: (result) => {
      setCloseError(null);
      setConfirming(false);
      setCloseResult(result);
      queryClient.setQueryData(["pms", "night-audit", propertyId, businessDate], result.audit);
      void queryClient.invalidateQueries({ queryKey: ["pms"] });
    },
    onError: (err) => {
      setConfirming(false);
      setCloseError(err instanceof ApiError ? err.detail : m.nightAudit.closeFailed);
    },
  });

  function changeDate(value: string) {
    setBusinessDate(value);
    setConfirming(false);
    setCloseError(null);
    setCloseResult(null);
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-200 bg-white px-6 py-4 shadow-sm">
        <div className="flex items-center gap-2.5">
          <MoonStar className="h-5 w-5 text-stone-700" aria-hidden="true" />
          <div>
            <h2 className="text-lg font-semibold text-stone-900">{m.nightAudit.title}</h2>
            <p className="text-xs text-stone-500">{m.nightAudit.subtitle}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {audit &&
            (audit.is_closed ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-900">
                <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                {m.nightAudit.closed}
                {audit.closed_by_name ? m.nightAudit.closedBy(audit.closed_by_name) : ""}
                {audit.closed_at ? ` · ${formatTime(audit.closed_at)}` : ""}
              </span>
            ) : (
              <span className="rounded-full bg-sky-100 px-3 py-1 text-xs font-semibold text-sky-900">
                {m.nightAudit.open}
              </span>
            ))}
          <label className="inline-flex items-center gap-2 text-xs font-medium text-stone-700">
            {m.nightAudit.day}
            <input
              type="date"
              aria-label={m.nightAudit.dayLabel}
              value={businessDate}
              max={today}
              onChange={(e) => e.target.value && changeDate(e.target.value)}
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs text-stone-900"
            />
          </label>
        </div>
      </div>

      {auditQuery.isPending && <p className="text-sm text-stone-600">{m.nightAudit.loading}</p>}

      {closeResult && (
        <div
          role="status"
          className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div>
            {m.nightAudit.closedDone(formatDay(closeResult.audit.business_date))}
            {closeResult.marked_no_show.length > 0 &&
              m.nightAudit.noShowsMarked(
                closeResult.marked_no_show.map((r) => r.guest_name).join(", "),
              )}
          </div>
        </div>
      )}

      {audit && (
        <>
          {audit.warnings.length > 0 && (
            <ul className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
              {audit.warnings.map((w) => (
                <li key={w} className="flex items-start gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  {w}
                </li>
              ))}
            </ul>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.nightAudit.roomsSold}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {audit.occupied_rooms}/{audit.total_rooms}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">
                {m.nightAudit.occupancyLine(audit.occupancy_pct, audit.in_house_count)}
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.nightAudit.arrivals}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {audit.arrivals_checked_in}/{audit.arrivals_expected}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">{m.nightAudit.arrivedOfExpected}</p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.nightAudit.departures}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {audit.departures_checked_out}/{audit.departures_expected}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">{m.nightAudit.departedOfExpected}</p>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
              <p className="text-xs font-medium text-emerald-900">{m.nightAudit.payments}</p>
              <p className="mt-1 text-2xl font-semibold text-emerald-950">
                {formatEuro(audit.total_payments)}
              </p>
              <p className="mt-1 text-[11px] text-emerald-800">
                {m.nightAudit.chargesLine(
                  formatEuro(audit.total_charges),
                  formatEuro(audit.total_adjustments),
                )}
              </p>
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <GuestList
              title={m.nightAudit.pendingArrivals}
              empty={m.nightAudit.pendingArrivalsEmpty}
              guests={audit.pending_arrivals}
              detail={(r) =>
                m.nightAudit.arrivalDetail(r.room_number ?? "-", formatDay(r.check_in))
              }
              tone="amber"
              onOpenReservation={onOpenReservation}
            />
            <GuestList
              title={m.nightAudit.overstays}
              empty={m.nightAudit.overstaysEmpty}
              guests={audit.pending_departures}
              detail={(r) =>
                m.nightAudit.departureDetail(r.room_number ?? "-", formatDay(r.check_out))
              }
              tone="red"
              onOpenReservation={onOpenReservation}
            />
            <GuestList
              title={m.nightAudit.unpaid}
              empty={m.nightAudit.unpaidEmpty}
              guests={audit.unpaid_departures}
              detail={(r) => m.nightAudit.toPay(formatEuro(r.balance_due))}
              tone="red"
              onOpenReservation={onOpenReservation}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
              <div className="flex items-center gap-2">
                <Wallet className="h-5 w-5 text-stone-700" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-stone-900">{m.nightAudit.cashTitle}</h3>
              </div>
              {audit.payments_by_method.length === 0 ? (
                <p className="mt-3 text-xs text-stone-500">{m.nightAudit.noPayments}</p>
              ) : (
                <table className="mt-3 w-full text-left text-sm">
                  <tbody className="divide-y divide-stone-100">
                    {audit.payments_by_method.map((p) => (
                      <tr key={p.key}>
                        <td className="py-2 text-stone-800">
                          {(m.paymentMethods as Record<string, string>)[p.key] ?? p.label}{" "}
                          <span className="text-xs text-stone-400">
                            {m.revenue.movements(p.transaction_count)}
                          </span>
                        </td>
                        <td className="py-2 text-right font-semibold tabular-nums text-stone-900">
                          {formatEuro(p.total_amount)}
                        </td>
                      </tr>
                    ))}
                    <tr>
                      <td className="pt-2 font-semibold text-stone-900">{m.nightAudit.total}</td>
                      <td className="pt-2 text-right font-semibold tabular-nums text-emerald-800">
                        {formatEuro(audit.total_payments)}
                      </td>
                    </tr>
                  </tbody>
                </table>
              )}
            </div>
            <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
              <h3 className="text-sm font-semibold text-stone-900">{m.nightAudit.chargesTitle}</h3>
              {audit.charges_by_category.length === 0 ? (
                <p className="mt-3 text-xs text-stone-500">{m.nightAudit.noCharges}</p>
              ) : (
                <table className="mt-3 w-full text-left text-sm">
                  <tbody className="divide-y divide-stone-100">
                    {audit.charges_by_category.map((c) => (
                      <tr key={c.key}>
                        <td className="py-2 text-stone-800">
                          {(m.charges as Record<string, string>)[c.key] ?? c.label}
                        </td>
                        <td className="py-2 text-right font-semibold tabular-nums text-stone-900">
                          {formatEuro(c.total_amount)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2">
              <Undo2 className="h-5 w-5 text-stone-700" aria-hidden="true" />
              <h3 className="text-sm font-semibold text-stone-900">
                {m.nightAudit.adjustmentsTitle(audit.adjustments.length)}
              </h3>
            </div>
            {audit.adjustments.length === 0 ? (
              <p className="mt-3 text-xs text-stone-500">{m.nightAudit.noAdjustments}</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-[11px] uppercase tracking-wider text-stone-500">
                    <tr>
                      <th className="py-1.5 font-semibold">{m.nightAudit.colTime}</th>
                      <th className="py-1.5 font-semibold">{m.nightAudit.colGuest}</th>
                      <th className="py-1.5 font-semibold">{m.nightAudit.colWhat}</th>
                      <th className="py-1.5 font-semibold">{m.nightAudit.colReason}</th>
                      <th className="py-1.5 font-semibold">{m.nightAudit.colBy}</th>
                      <th className="py-1.5 text-right font-semibold">{m.nightAudit.colAmount}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {audit.adjustments.map((a) => (
                      <tr key={a.id}>
                        <td className="py-2 font-mono text-[11px] text-stone-500">
                          {formatTime(a.posted_at)}
                        </td>
                        <td className="py-2 text-stone-900">
                          {a.guest_name}
                          {a.room_number ? ` · ${a.room_number}` : ""}
                        </td>
                        <td className="py-2 text-stone-800">{a.description}</td>
                        <td className="py-2 text-stone-600">{a.reason ?? "-"}</td>
                        <td className="py-2 text-stone-600">{a.posted_by_name ?? "-"}</td>
                        <td className="py-2 text-right font-semibold tabular-nums text-amber-800">
                          {formatEuro(a.amount)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {audit.is_closed ? (
            audit.close_notes && (
              <p className="rounded-xl border border-stone-200 bg-stone-50 px-4 py-3 text-sm text-stone-700">
                {m.nightAudit.closeNotes(audit.close_notes)}
              </p>
            )
          ) : (
            <div className="space-y-4 rounded-2xl border-2 border-slate-900 bg-white p-5 shadow-sm">
              <h3 className="text-base font-semibold text-stone-900">
                {m.nightAudit.closeTitle(formatDay(audit.business_date))}
              </h3>
              {audit.pending_arrivals.length > 0 && (
                <label className="flex items-start gap-2.5 text-sm text-stone-800">
                  <input
                    type="checkbox"
                    checked={markNoShows}
                    onChange={(e) => setMarkNoShows(e.target.checked)}
                    className="mt-0.5 h-4 w-4"
                  />
                  <span>
                    {m.nightAudit.markNoShows}{" "}
                    {audit.pending_arrivals.map((r) => r.guest_name).join(", ")}
                  </span>
                </label>
              )}
              <div>
                <label
                  htmlFor="night-audit-notes"
                  className="block text-xs font-medium text-stone-700"
                >
                  {m.nightAudit.notes}
                </label>
                <textarea
                  id="night-audit-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  rows={2}
                  maxLength={2000}
                  placeholder={m.nightAudit.notesPlaceholder}
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              {closeError && (
                <p role="alert" className="text-sm text-red-700">
                  {closeError}
                </p>
              )}
              {confirming ? (
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm font-medium text-stone-900">
                    {m.nightAudit.confirmQuestion}
                  </span>
                  <Button
                    size="lg"
                    onClick={() => closeMutation.mutate()}
                    disabled={closeMutation.isPending}
                  >
                    {m.nightAudit.confirmYes}
                  </Button>
                  <Button size="lg" variant="outline" onClick={() => setConfirming(false)}>
                    {m.common.cancel}
                  </Button>
                </div>
              ) : (
                <Button size="lg" onClick={() => setConfirming(true)}>
                  <Lock className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {m.nightAudit.close}
                </Button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
