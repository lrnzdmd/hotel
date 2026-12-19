import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { LoginScreen } from "@/components/LoginScreen";
import { formatDate, LOCALES, MESSAGES, setLocale } from "@/i18n";
import { formatEuro } from "@/lib/api/client";

/** Every leaf key path of a dictionary, e.g. "login.submit". */
function keyPaths(obj: object, prefix = ""): string[] {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? keyPaths(v as object, `${prefix}${k}.`)
      : [`${prefix}${k}`],
  );
}

afterEach(() => setLocale("it"));

describe("i18n", () => {
  it("has the same texts in every language", () => {
    const italian = keyPaths(MESSAGES.it).sort();
    for (const locale of LOCALES) {
      expect(keyPaths(MESSAGES[locale]).sort(), locale).toEqual(italian);
    }
  });

  it("switches the whole UI language from the selector", async () => {
    const user = userEvent.setup();
    render(<LoginScreen onSuccess={() => undefined} />);
    expect(screen.getByRole("button", { name: /Accedi/ })).toBeInTheDocument();

    await user.selectOptions(screen.getByRole("combobox", { name: "Lingua" }), "en");
    expect(screen.getByRole("button", { name: /Sign in/ })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("en");

    await user.selectOptions(screen.getByRole("combobox", { name: "Language" }), "de");
    expect(screen.getByRole("button", { name: /Anmelden/ })).toBeInTheDocument();
  });

  it("formats money and dates the local way", () => {
    const euro = (v: string) => formatEuro(v).replace(/\s/g, " ");
    expect(euro("12345.5")).toBe("12.345,50 €");
    expect(formatDate("2026-12-19")).toBe("19/12/2026");
    setLocale("en");
    expect(euro("12345.5")).toBe("€12,345.50");
    expect(formatDate("2026-12-19")).toBe("19/12/2026");
    setLocale("de");
    expect(formatDate("2026-12-19")).toBe("19.12.2026");
  });
});
