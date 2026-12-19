import { useSyncExternalStore } from "react";

import {
  getLocale,
  intlLocale,
  LOCALE_NAMES,
  LOCALES,
  type Locale,
  setLocale,
  subscribeLocale,
} from "@/i18n/core";
import { de } from "@/i18n/messages/de";
import { en } from "@/i18n/messages/en";
import { es } from "@/i18n/messages/es";
import { fr } from "@/i18n/messages/fr";
import { it, type Messages } from "@/i18n/messages/it";

export { getLocale, intlLocale, LOCALE_NAMES, LOCALES, type Locale, setLocale };
export type { Messages };

export const MESSAGES: Record<Locale, Messages> = { it, en, es, fr, de };

/** Current language's dictionary; components re-render when the language changes. */
export function useI18n(): { m: Messages; locale: Locale; setLocale: (l: Locale) => void } {
  const locale = useSyncExternalStore(subscribeLocale, getLocale, getLocale);
  return { m: MESSAGES[locale], locale, setLocale };
}

/** For code outside React components (formatters, non-hook helpers). */
export function currentMessages(): Messages {
  return MESSAGES[getLocale()];
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString(intlLocale(), {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

export function formatDateTime(iso: string, opts?: Intl.DateTimeFormatOptions): string {
  return new Date(iso).toLocaleString(
    intlLocale(),
    opts ?? { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" },
  );
}
