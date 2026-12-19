import { Languages } from "lucide-react";

import { LOCALE_NAMES, LOCALES, type Locale, useI18n } from "@/i18n";

export function LanguageSelect({ tone = "dark" }: { tone?: "dark" | "light" }) {
  const { m, locale, setLocale } = useI18n();
  const style =
    tone === "dark"
      ? "border-slate-700 bg-slate-800 text-slate-100"
      : "border-stone-300 bg-white text-stone-800";
  return (
    <label className="inline-flex items-center gap-1.5">
      <Languages
        className={tone === "dark" ? "h-3.5 w-3.5 text-slate-400" : "h-4 w-4 text-stone-500"}
        aria-hidden="true"
      />
      <select
        aria-label={m.common.language}
        value={locale}
        onChange={(e) => setLocale(e.target.value as Locale)}
        className={`rounded-lg border px-2 py-1.5 text-xs font-medium ${style}`}
      >
        {LOCALES.map((l) => (
          <option key={l} value={l}>
            {LOCALE_NAMES[l]}
          </option>
        ))}
      </select>
    </label>
  );
}
