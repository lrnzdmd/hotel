import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ReservationFolioModal } from "@/components/ReservationFolioModal";
import { setInMemoryCsrfToken } from "@/lib/api/client";

const RES = {
  id: "res-1",
  property_id: "prop-1",
  guest_name: "Mario Rossi",
  guest_email: null,
  guest_phone: null,
  adults: 2,
  children: 0,
  room_id: "r-203",
  room_number: "203",
  check_in: "2026-12-18",
  check_out: "2026-12-21",
  nights: 3,
  source: "direct",
  partner_name: null,
  rate_plan: "BB_FLEX",
  nightly_rate: "185.00",
  city_tax_per_night: "7.00",
  total_charges: "555.00",
  total_paid: "0.00",
  balance_due: "555.00",
  notes: null,
  status: "checked_in",
  created_at: "2026-12-10T10:00:00Z",
};

function jsonRes(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  setInMemoryCsrfToken(null);
  vi.restoreAllMocks();
});

describe("ReservationFolioModal extras", () => {
  it("follows the category in the description and suggests the city tax", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/reservations/res-1/folio"))
        return jsonRes({ reservation: RES, entries: [] });
      if (url.endsWith("/reservations/res-1/city-tax")) {
        return jsonRes({
          city: "Firenze",
          rate: "7.00",
          taxable_guests: 2,
          taxable_nights: 3,
          expected_total: "42.00",
          already_charged: "0.00",
          amount: "42.00",
          description: "Tassa di soggiorno (2 persone × 3 notti × €7.00)",
        });
      }
      if (url.endsWith("/guests")) return jsonRes([]);
      return jsonRes([]);
    });

    const user = userEvent.setup();
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ReservationFolioModal
          propertyId="prop-1"
          reservationId="res-1"
          initialEntryType="charge"
          onClose={() => undefined}
        />
      </QueryClientProvider>,
    );

    const category = await screen.findByRole("combobox", { name: "Categoria addebito" });
    const description = screen.getByDisplayValue("Extra minibar / bar");

    await user.selectOptions(category, "city_tax");
    expect(await screen.findByRole("note")).toHaveTextContent("Comune di Firenze");
    // Intl puts a non-breaking space before the euro sign.
    expect((description as HTMLInputElement).value.replace(/\s/g, " ")).toBe(
      "Tassa di soggiorno (2 persone × 3 notti × 7,00 €)",
    );
    expect(screen.getByRole("spinbutton", { name: "Importo movimento" })).toHaveValue(42);

    await user.selectOptions(category, "spa");
    expect(description).toHaveValue("Spa & benessere");

    // Text written by the operator is never overwritten.
    await user.clear(description);
    await user.type(description, "Massaggio di coppia");
    await user.selectOptions(category, "breakfast");
    expect(description).toHaveValue("Massaggio di coppia");
  });
});
