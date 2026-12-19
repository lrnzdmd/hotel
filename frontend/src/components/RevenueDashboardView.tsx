import { useQuery } from "@tanstack/react-query";
import { Banknote, CreditCard, TrendingUp, Wallet } from "lucide-react";
import { useState } from "react";

import { formatDate, useI18n } from "@/i18n";
import {
  type CardBrand,
  formatEuro,
  getRevenueSummary,
  type PaymentMethod,
} from "@/lib/api/client";

interface RevenueDashboardViewProps {
  propertyId: string;
}

export function RevenueDashboardView({ propertyId }: RevenueDashboardViewProps) {
  const { m: t } = useI18n();
  const [days, setDays] = useState<number>(30);

  const revenueQuery = useQuery({
    queryKey: ["pms", "revenue", propertyId, days],
    queryFn: () => getRevenueSummary(propertyId, days),
  });

  const rev = revenueQuery.data;

  const maxMethodAmount = Math.max(
    1,
    ...(rev?.payments_by_method.map((m) => Number(m.total_amount)) ?? [1]),
  );
  const maxBrandAmount = Math.max(
    1,
    ...(rev?.card_brand_breakdown.map((b) => Number(b.total_amount)) ?? [1]),
  );

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-200 bg-white px-6 py-4 shadow-sm">
        <div className="flex items-center gap-2.5">
          <TrendingUp className="h-5 w-5 text-stone-700" aria-hidden="true" />
          <div>
            <h2 className="text-lg font-semibold text-stone-900">{t.revenue.title}</h2>
            {rev && (
              <p className="text-xs text-stone-500">
                {t.revenue.periodRange(
                  formatDate(rev.start_date),
                  formatDate(rev.end_date),
                  rev.occupied_room_nights,
                  rev.available_room_nights,
                )}
              </p>
            )}
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-xs font-medium text-stone-700">
          {t.revenue.period}
          <select
            aria-label={t.revenue.periodLabel}
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs text-stone-900"
          >
            <option value={1}>{t.revenue.today}</option>
            {[7, 30, 90].map((d) => (
              <option key={d} value={d}>
                {t.insights.lastDays(d)}
              </option>
            ))}
          </select>
        </label>
      </div>

      {revenueQuery.isPending && <p className="text-sm text-stone-600">{t.revenue.loading}</p>}

      {rev && (
        <>
          {/* Revenue & Hospitality KPIs */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{t.revenue.roomRevenue}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {formatEuro(rev.total_room_revenue)}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">
                {t.revenue.extrasLine(
                  formatEuro(rev.total_extras_revenue),
                  formatEuro(rev.total_city_tax),
                )}
              </p>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
              <p className="text-xs font-medium text-emerald-900">{t.revenue.collected}</p>
              <p className="mt-1 text-2xl font-semibold text-emerald-950">
                {formatEuro(rev.total_collected)}
              </p>
              <p className="mt-1 text-[11px] text-emerald-800">
                {t.revenue.openBalance(formatEuro(rev.open_balance))}
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{t.revenue.adr}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">{formatEuro(rev.adr)}</p>
              <p className="mt-1 text-[11px] text-stone-500">
                {t.revenue.occupancy(rev.occupancy_pct)}
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{t.revenue.revpar}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">{formatEuro(rev.revpar)}</p>
              <p className="mt-1 text-[11px] text-stone-500">{t.revenue.revparHint}</p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Cash vs Card vs Transfer vs Voucher */}
            <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2">
                <Wallet className="h-5 w-5 text-stone-700" aria-hidden="true" />
                <h3 className="text-base font-semibold text-stone-900">{t.revenue.byMethod}</h3>
              </div>
              <div className="mt-4 space-y-4">
                {rev.payments_by_method.map((item) => {
                  const amountNum = Number(item.total_amount);
                  const pct = Math.round((amountNum / maxMethodAmount) * 100);
                  return (
                    <div key={item.method} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800">
                          {t.paymentMethods[item.method]}{" "}
                          <span className="text-stone-400">
                            {t.revenue.movements(item.transaction_count)}
                          </span>
                        </span>
                        <span className="font-semibold text-stone-900">
                          {formatEuro(item.total_amount)}
                        </span>
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                        <div
                          className={
                            item.method === "cash"
                              ? "h-full rounded-full bg-emerald-600"
                              : item.method === "card"
                                ? "h-full rounded-full bg-stone-900"
                                : "h-full rounded-full bg-sky-600"
                          }
                          style={{ width: `${amountNum > 0 ? Math.max(6, pct) : 0}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* POS Card Brands (Visa / Mastercard / Amex / PagoBANCOMAT) */}
            <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2">
                <CreditCard className="h-5 w-5 text-stone-700" aria-hidden="true" />
                <h3 className="text-base font-semibold text-stone-900">{t.revenue.byBrand}</h3>
              </div>
              <div className="mt-4 space-y-4">
                {rev.card_brand_breakdown.map((brand) => {
                  const amountNum = Number(brand.total_amount);
                  const pct = Math.round((amountNum / maxBrandAmount) * 100);
                  return (
                    <div key={brand.brand} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800">
                          {t.cardBrands[brand.brand]}{" "}
                          <span className="text-stone-400">
                            {t.revenue.operations(brand.transaction_count)}
                          </span>
                        </span>
                        <span className="font-semibold text-stone-900">
                          {formatEuro(brand.total_amount)}
                        </span>
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                        <div
                          className="h-full rounded-full bg-indigo-600"
                          style={{ width: `${amountNum > 0 ? Math.max(6, pct) : 0}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Channel Mix */}
          <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
            <h3 className="text-base font-semibold text-stone-900">{t.revenue.byChannel}</h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-stone-200 text-stone-500">
                    <th className="py-2 pr-4 font-medium">{t.revenue.colChannel}</th>
                    <th className="py-2 pr-4 text-right font-medium">{t.revenue.colBookings}</th>
                    <th className="py-2 pr-4 text-right font-medium">{t.revenue.colRoomNights}</th>
                    <th className="py-2 pr-4 text-right font-medium">{t.revenue.colAdr}</th>
                    <th className="py-2 text-right font-medium">{t.revenue.colRoomRevenue}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {rev.revenue_by_source.map((ch) => (
                    <tr key={ch.source}>
                      <td className="py-2.5 pr-4 font-semibold text-stone-900">
                        {t.sources[ch.source]}
                      </td>
                      <td className="py-2.5 pr-4 text-right text-stone-700">
                        {ch.reservation_count}
                      </td>
                      <td className="py-2.5 pr-4 text-right text-stone-700">{ch.room_nights}</td>
                      <td className="py-2.5 pr-4 text-right text-stone-700">
                        {formatEuro(ch.adr)}
                      </td>
                      <td className="py-2.5 text-right font-semibold text-stone-900">
                        {formatEuro(ch.room_revenue)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Recent Payments */}
          <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2">
              <Banknote className="h-5 w-5 text-emerald-700" aria-hidden="true" />
              <h3 className="text-base font-semibold text-stone-900">{t.revenue.recentPayments}</h3>
            </div>
            {rev.recent_payments.length === 0 ? (
              <p className="mt-3 text-sm text-stone-600">{t.revenue.noPayments}</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-stone-200 text-stone-500">
                      <th className="py-2 pr-4 font-medium">{t.revenue.colGuest}</th>
                      <th className="py-2 pr-4 font-medium">{t.revenue.colRoom}</th>
                      <th className="py-2 pr-4 font-medium">{t.revenue.colMethod}</th>
                      <th className="py-2 pr-4 font-medium">{t.revenue.colDescription}</th>
                      <th className="py-2 text-right font-medium">{t.revenue.colAmount}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {rev.recent_payments.map((pay) => (
                      <tr key={pay.id}>
                        <td className="py-2.5 pr-4 font-medium text-stone-900">{pay.guest_name}</td>
                        <td className="py-2.5 pr-4 text-stone-700">{pay.room_number ?? "—"}</td>
                        <td className="py-2.5 pr-4">
                          <span className="rounded-full bg-stone-100 px-2 py-0.5 font-medium text-stone-800">
                            {pay.payment_method
                              ? (t.paymentMethods[pay.payment_method as PaymentMethod] ??
                                pay.payment_method)
                              : "—"}
                            {pay.card_brand
                              ? ` (${t.cardBrands[pay.card_brand as CardBrand] ?? pay.card_brand})`
                              : ""}
                          </span>
                        </td>
                        <td className="py-2.5 pr-4 text-stone-600">{pay.description}</td>
                        <td className="py-2.5 text-right font-semibold text-emerald-700">
                          {formatEuro(pay.amount)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
