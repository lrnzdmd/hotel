import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GuestRegistrationPanel } from "@/components/GuestRegistrationPanel";
import {
  type GuestRegistrationResponse,
  type ReservationResponse,
  setInMemoryCsrfToken,
} from "@/lib/api/client";

const RESERVATION = {
  id: "res-1",
  adults: 1,
  children: 0,
  status: "confirmed",
} as unknown as ReservationResponse;

const SCAN = {
  fields: {
    last_name: "Bianchi",
    first_name: "Giulia",
    sex: "F",
    birth_date: "1985-03-12",
    birth_place: "Firenze (FI)",
    birth_country: "Italia",
    citizenship: "Italia",
    document_type: "id_card",
    document_number: "CA12345AB",
    document_issuer: "Comune di Firenze",
    document_expiry: "2032-03-10",
  },
  verified_fields: ["birth_date", "document_number", "last_name", "first_name"],
  mrz_found: true,
  mrz_valid: true,
  mrz_failed_checks: [],
  warnings: [],
  retention_days: 30,
};

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  setInMemoryCsrfToken("csrf-test");
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  setInMemoryCsrfToken(null);
  vi.restoreAllMocks();
});

describe("GuestRegistrationPanel", () => {
  it("reads a document photo, shows verified fields and saves the confirmed card", async () => {
    const saved: GuestRegistrationResponse[] = [];
    let savedBody: Record<string, unknown> | null = null;
    let scanBody: { front: string; back: string | null } | null = null;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/guests/scan")) {
        scanBody = JSON.parse(String(init?.body)) as { front: string; back: string | null };
        return jsonRes(SCAN);
      }
      if (url.endsWith("/guests") && init?.method === "POST") {
        savedBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        const card = {
          ...SCAN.fields,
          id: "g-1",
          reservation_id: "res-1",
          is_primary: true,
          source: "scan",
          missing_fields: [],
          purge_after: "2027-01-21",
          created_at: "2026-12-19T10:00:00Z",
        } as GuestRegistrationResponse;
        saved.push(card);
        return jsonRes(card, 201);
      }
      if (url.endsWith("/guests")) return jsonRes(saved);
      return new Response(null, { status: 404 });
    });

    const user = userEvent.setup();
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <GuestRegistrationPanel propertyId="prop-1" reservation={RESERVATION} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Nessuna scheda ospite/)).toBeInTheDocument();
    expect(screen.getByText(/non viene salvata/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Scansiona documento/ }));
    const photo = new File([new Uint8Array([0xff, 0xd8, 0xff])], "cie.jpg", { type: "image/jpeg" });
    await user.upload(screen.getByLabelText("Foto fronte documento"), photo);
    await user.click(screen.getByRole("button", { name: /Leggi documento/ }));

    expect(await screen.findByText(/Dati verificati con la banda/)).toBeInTheDocument();
    expect(scanBody).toMatchObject({
      front: expect.stringMatching(/^data:image\/jpeg;base64,/),
      back: null,
    });
    expect(screen.getByDisplayValue("CA12345AB")).toBeInTheDocument();
    expect(screen.getAllByLabelText("verificato").length).toBe(4);
    expect(screen.getByRole("checkbox", { name: /Capofamiglia/ })).toBeChecked();

    await user.click(screen.getByRole("button", { name: /Conferma e salva scheda/ }));
    await waitFor(() => expect(savedBody).not.toBeNull());
    expect(savedBody).toMatchObject({
      last_name: "Bianchi",
      document_number: "CA12345AB",
      document_type: "id_card",
      is_primary: true,
      source: "scan",
    });
    expect(await screen.findByText(/cancellati in automatico il 21\/01\/2027/)).toBeInTheDocument();
    expect(screen.getByText("Capofamiglia")).toBeInTheDocument();
    const csrfHeaders = fetchMock.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([, init]) => new Headers(init?.headers).get("X-CSRF-Token"));
    expect(csrfHeaders).toEqual(["csrf-test", "csrf-test"]);
  });
});
