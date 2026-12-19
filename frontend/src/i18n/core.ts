/**
 * Tiny typed i18n: Italian is the source dictionary and every other language must provide
 * exactly the same keys (TypeScript fails the build otherwise). Messages are plain strings or
 * small functions for counts and interpolation, so each language handles its own grammar.
 */

export const LOCALES = ["it", "en", "es", "fr", "de"] as const;
export type Locale = (typeof LOCALES)[number];

export const LOCALE_NAMES: Record<Locale, string> = {
  it: "Italiano",
  en: "English",
  es: "Español",
  fr: "Français",
  de: "Deutsch",
};

const INTL_LOCALES: Record<Locale, string> = {
  it: "it-IT",
  en: "en-GB",
  es: "es-ES",
  fr: "fr-FR",
  de: "de-DE",
};

/** Same shape as the Italian dictionary, with any string allowed at the leaves. */
export type Widen<T> = {
  [K in keyof T]: T[K] extends string
    ? string
    : T[K] extends (...args: infer A) => string
      ? (...args: A) => string
      : Widen<T[K]>;
};

const STORAGE_KEY = "hotel.locale";

function isLocale(value: string | null | undefined): value is Locale {
  return !!value && (LOCALES as readonly string[]).includes(value);
}

function initialLocale(): Locale {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (isLocale(saved)) return saved;
  } catch {
    // storage unavailable (private mode): fall back to the browser language
  }
  const browser = typeof navigator !== "undefined" ? navigator.language.slice(0, 2) : "it";
  return isLocale(browser) ? browser : "it";
}

let current: Locale = initialLocale();
const listeners = new Set<() => void>();

export function getLocale(): Locale {
  return current;
}

export function intlLocale(locale: Locale = current): string {
  return INTL_LOCALES[locale];
}

export function setLocale(next: Locale): void {
  if (next === current) return;
  current = next;
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // ignore
  }
  if (typeof document !== "undefined") document.documentElement.lang = next;
  for (const listener of listeners) listener();
}

export function subscribeLocale(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

if (typeof document !== "undefined") document.documentElement.lang = current;
