import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Info, Settings } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { ApiError, getCityTaxSettings, updateCityTaxSettings } from "@/lib/api/client";

interface PropertySettingsViewProps {
  propertyId: string;
}

export function PropertySettingsView({ propertyId }: PropertySettingsViewProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const settingsQuery = useQuery({
    queryKey: ["settings", "city-tax", propertyId],
    queryFn: () => getCityTaxSettings(propertyId),
  });

  const [city, setCity] = useState("");
  const [rate, setRate] = useState("");
  const [maxNights, setMaxNights] = useState("");
  const [childrenExempt, setChildrenExempt] = useState(true);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCity(s.city ?? "");
    setRate(String(s.city_tax_per_night));
    setMaxNights(s.city_tax_max_nights ? String(s.city_tax_max_nights) : "");
    setChildrenExempt(s.city_tax_children_exempt ?? true);
  }, [settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: () =>
      updateCityTaxSettings(propertyId, {
        city: city.trim() || null,
        city_tax_per_night: rate.replace(",", ".") || "0",
        city_tax_max_nights: maxNights ? Number(maxNights) : null,
        city_tax_children_exempt: childrenExempt,
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings", "city-tax", propertyId], data);
      void queryClient.invalidateQueries({ queryKey: ["pms", "city-tax", propertyId] });
      setSaved(true);
      setError(null);
    },
    onError: (err) => {
      setSaved(false);
      setError(err instanceof ApiError ? err.detail : m.settings.saveFailed);
    },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    saveMutation.mutate();
  }

  return (
    <section className="space-y-6">
      <div className="flex items-center gap-2.5 rounded-2xl border border-stone-200 bg-white px-6 py-4 shadow-sm">
        <Settings className="h-5 w-5 text-stone-700" aria-hidden="true" />
        <div>
          <h2 className="text-lg font-semibold text-stone-900">{m.settings.title}</h2>
          <p className="text-xs text-stone-500">{m.settings.subtitle}</p>
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        aria-label={m.settings.cityTax}
        className="space-y-4 rounded-2xl border border-stone-200 bg-white p-6 shadow-sm"
      >
        <h3 className="text-sm font-semibold text-stone-900">{m.settings.cityTax}</h3>
        <p className="flex items-start gap-2 rounded-lg bg-sky-50 px-3 py-2 text-xs text-sky-900">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          {m.settings.cityTaxInfo}
        </p>

        {settingsQuery.isPending ? (
          <p className="text-xs text-stone-500">{m.common.loading}</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-xs font-medium text-stone-700">
              {m.settings.city}
              <input
                type="text"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                placeholder={m.settings.cityPlaceholder}
                className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm"
              />
            </label>
            <label className="block text-xs font-medium text-stone-700">
              {m.settings.rate}
              <input
                type="number"
                step="0.01"
                min="0"
                max="100"
                required
                value={rate}
                onChange={(e) => setRate(e.target.value)}
                className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums"
              />
            </label>
            <label className="block text-xs font-medium text-stone-700">
              {m.settings.maxNights}
              <input
                type="number"
                min="1"
                max="365"
                value={maxNights}
                onChange={(e) => setMaxNights(e.target.value)}
                className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums"
              />
            </label>
            <label className="flex items-center gap-2 self-end pb-2 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={childrenExempt}
                onChange={(e) => setChildrenExempt(e.target.checked)}
              />
              {m.settings.childrenExempt}
            </label>
          </div>
        )}

        {error && (
          <p role="alert" className="text-xs text-red-700">
            {error}
          </p>
        )}
        <div className="flex items-center gap-3">
          <Button type="submit" size="sm" disabled={saveMutation.isPending}>
            {m.common.save}
          </Button>
          {saved && (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              {m.settings.saved}
            </span>
          )}
        </div>
      </form>
    </section>
  );
}
