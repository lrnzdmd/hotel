import { useQuery } from "@tanstack/react-query";
import { Banknote, CreditCard, TrendingUp, Wallet } from "lucide-react";
import { useState } from "react";

import { formatEuro, getRevenueSummary } from "@/lib/api/client";

interface RevenueDashboardViewProps {
  propertyId: string;
}

export function RevenueDashboardView({ propertyId }: RevenueDashboardViewProps) {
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
            <h2 className="text-lg font-semibold text-stone-900">
              Introiti, Incassi & Chiusura POS
            </h2>
            {rev && (
              <p className="text-xs text-stone-500">
                Periodo: {rev.start_date} → {rev.end_date} ({rev.occupied_room_nights} room-nights
                vendute / {rev.available_room_nights})
              </p>
            )}
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-xs font-medium text-stone-700">
          Periodo:
          <select
            aria-label="Periodo introiti"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs text-stone-900"
          >
            <option value={1}>Oggi</option>
            <option value={7}>Ultimi 7 giorni</option>
            <option value={30}>Ultimi 30 giorni</option>
            <option value={90}>Ultimi 90 giorni</option>
          </select>
        </label>
      </div>

      {revenueQuery.isPending && (
        <p className="text-sm text-stone-600">Calcolo introiti e movimenti cassa/POS...</p>
      )}

      {rev && (
        <>
          {/* Revenue & Hospitality KPIs */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">Ricavi Camere</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {formatEuro(rev.total_room_revenue)}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">
                Extra & F&B: {formatEuro(rev.total_extras_revenue)} · Tassa sogg.:{" "}
                {formatEuro(rev.total_city_tax)}
              </p>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
              <p className="text-xs font-medium text-emerald-900">Totale Incassato</p>
              <p className="mt-1 text-2xl font-semibold text-emerald-950">
                {formatEuro(rev.total_collected)}
              </p>
              <p className="mt-1 text-[11px] text-emerald-800">
                Saldo ancora aperto: {formatEuro(rev.open_balance)}
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">ADR (Tariffa Media)</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">{formatEuro(rev.adr)}</p>
              <p className="mt-1 text-[11px] text-stone-500">Occupazione: {rev.occupancy_pct}%</p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">RevPAR</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {formatEuro(rev.revpar)}
              </p>
              <p className="mt-1 text-[11px] text-stone-500">Ricavo medio per camera disponibile</p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Cash vs Card vs Transfer vs Voucher */}
            <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2">
                <Wallet className="h-5 w-5 text-stone-700" aria-hidden="true" />
                <h3 className="text-base font-semibold text-stone-900">
                  Incassi per Metodo (Cash vs Carta vs Bonifico)
                </h3>
              </div>
              <div className="mt-4 space-y-4">
                {rev.payments_by_method.map((item) => {
                  const amountNum = Number(item.total_amount);
                  const pct = Math.round((amountNum / maxMethodAmount) * 100);
                  return (
                    <div key={item.method} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800">
                          {item.label}{" "}
                          <span className="text-stone-400">({item.transaction_count} mov.)</span>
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
                <h3 className="text-base font-semibold text-stone-900">
                  Dettaglio Circuiti Carta POS (Quadratura Night Audit)
                </h3>
              </div>
              <div className="mt-4 space-y-4">
                {rev.card_brand_breakdown.map((brand) => {
                  const amountNum = Number(brand.total_amount);
                  const pct = Math.round((amountNum / maxBrandAmount) * 100);
                  return (
                    <div key={brand.brand} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800">
                          {brand.label}{" "}
                          <span className="text-stone-400">({brand.transaction_count} op.)</span>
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
            <h3 className="text-base font-semibold text-stone-900">
              Produzione per Canale di Vendita
            </h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-stone-200 text-stone-500">
                    <th className="py-2 pr-4 font-medium">Canale</th>
                    <th className="py-2 pr-4 text-right font-medium">Prenotazioni</th>
                    <th className="py-2 pr-4 text-right font-medium">Room Nights</th>
                    <th className="py-2 pr-4 text-right font-medium">ADR Canale</th>
                    <th className="py-2 text-right font-medium">Ricavo Camere</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {rev.revenue_by_source.map((ch) => (
                    <tr key={ch.source}>
                      <td className="py-2.5 pr-4 font-semibold text-stone-900">{ch.label}</td>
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
              <h3 className="text-base font-semibold text-stone-900">Ultimi Incassi Registrati</h3>
            </div>
            {rev.recent_payments.length === 0 ? (
              <p className="mt-3 text-sm text-stone-600">Nessun incasso registrato nel periodo.</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-stone-200 text-stone-500">
                      <th className="py-2 pr-4 font-medium">Ospite</th>
                      <th className="py-2 pr-4 font-medium">Camera</th>
                      <th className="py-2 pr-4 font-medium">Metodo / Circuito</th>
                      <th className="py-2 pr-4 font-medium">Descrizione</th>
                      <th className="py-2 text-right font-medium">Importo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {rev.recent_payments.map((pay) => (
                      <tr key={pay.id}>
                        <td className="py-2.5 pr-4 font-medium text-stone-900">{pay.guest_name}</td>
                        <td className="py-2.5 pr-4 text-stone-700">{pay.room_number ?? "—"}</td>
                        <td className="py-2.5 pr-4">
                          <span className="rounded-full bg-stone-100 px-2 py-0.5 font-medium text-stone-800">
                            {pay.payment_method}
                            {pay.card_brand ? ` (${pay.card_brand})` : ""}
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
