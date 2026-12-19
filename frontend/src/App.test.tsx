import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import { type AuthMeResponse, setInMemoryCsrfToken } from "@/lib/api/client";

vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: () => ({
    promise: Promise.resolve({
      numPages: 3,
      getPage: () =>
        Promise.resolve({
          getViewport: () => ({ width: 400, height: 600 }),
          render: () => ({ promise: Promise.resolve(), cancel: () => undefined }),
        }),
      destroy: () => Promise.resolve(),
    }),
    destroy: () => Promise.resolve(),
  }),
}));

const MULTI_PROPERTY_AUTH: AuthMeResponse = {
  user: {
    id: "11111111-1111-1111-1111-111111111111",
    email: "chiara@hotel.it",
    full_name: "Chiara Ferri",
    is_active: true,
  },
  memberships: [
    {
      membership_id: "22222222-2222-2222-2222-222222222222",
      role: "front_desk",
      department: "front_desk",
      property: {
        id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        name: "Grand Hotel Aurora",
        code: "AURORA",
        star_rating: 5,
        timezone: "Europe/Rome",
        default_language: "it",
      },
    },
    {
      membership_id: "33333333-3333-3333-3333-333333333333",
      role: "manager",
      department: "management",
      property: {
        id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        name: "Boutique Villa Sole",
        code: "SOLE",
        star_rating: 4,
        timezone: "Europe/Rome",
        default_language: "it",
      },
    },
  ],
  csrf_token: "rotated.csrf.token",
};

const EMPTY_FRONT_DESK = {
  business_date: "2026-12-16",
  total_rooms: 14,
  occupied_rooms: 0,
  available_clean_rooms: 14,
  occupancy_pct: 0,
  adr_today: "0.00",
  revpar_today: "0.00",
  expected_room_revenue_today: "0.00",
  arrivals: [],
  in_house: [],
  departures: [],
};

const PENDING_GUEST = {
  id: "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
  property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  guest_name: "Anna Verdi",
  guest_email: null,
  guest_phone: null,
  adults: 1,
  children: 0,
  room_id: null,
  room_number: "102",
  check_in: "2026-12-16",
  check_out: "2026-12-18",
  nights: 2,
  source: "direct",
  partner_name: null,
  rate_plan: "BAR",
  nightly_rate: "150.00",
  city_tax_per_night: "7.00",
  total_charges: "314.00",
  total_paid: "0.00",
  balance_due: "314.00",
  notes: null,
  status: "confirmed",
  created_at: "2026-12-10T10:00:00Z",
};

function nightAudit(closed: boolean) {
  return {
    business_date: "2026-12-16",
    is_closed: closed,
    closed_at: closed ? "2026-12-17T01:30:00Z" : null,
    closed_by_name: closed ? "Chiara Ferri" : null,
    close_notes: null,
    total_rooms: 14,
    occupied_rooms: 9,
    occupancy_pct: 64.3,
    in_house_count: 9,
    arrivals_expected: 3,
    arrivals_checked_in: 2,
    departures_expected: 2,
    departures_checked_out: 2,
    pending_arrivals: closed ? [] : [PENDING_GUEST],
    pending_departures: [],
    unpaid_departures: [],
    payments_by_method: [
      { key: "cash", label: "Contanti", transaction_count: 2, total_amount: "180.00" },
    ],
    charges_by_category: [],
    total_payments: "180.00",
    total_charges: "0.00",
    total_adjustments: "12.50",
    adjustments: [
      {
        id: "ffffffff-ffff-ffff-ffff-ffffffffffff",
        reservation_id: PENDING_GUEST.id,
        guest_name: "Mario Rossi",
        room_number: "203",
        entry_type: "adjustment",
        description: "Storno: Minibar",
        reason: "Addebitato per errore",
        amount: "12.50",
        posted_by_name: "Chiara Ferri",
        posted_at: "2026-12-16T18:00:00Z",
      },
    ],
    dirty_rooms: 3,
    open_tickets: 1,
    warnings: closed ? [] : ["1 arrivi non registrati: verranno segnati no show alla chiusura (se confermi)."],
  };
}

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockAuthenticatedFetch(
  customHandler?: (url: string, init?: RequestInit) => Response | Promise<Response> | null,
) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : input.toString();
    if (customHandler) {
      const handled = await customHandler(url, init);
      if (handled) return handled;
    }
    if (url === "/api/auth/me") return jsonRes(MULTI_PROPERTY_AUTH);
    if (url.includes("/pms/front-desk/today")) return jsonRes(EMPTY_FRONT_DESK);
    if (url.endsWith("/pms/rooms/")) return jsonRes([]);
    if (url.includes("/pms/tickets/")) return jsonRes([]);
    return new Response(null, { status: 404 });
  });
}

afterEach(() => {
  setInMemoryCsrfToken(null);
  vi.restoreAllMocks();
});

function renderApp() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>,
  );
}

describe("Hotel Copilot Frontend", () => {
  it("shows login form when unauthenticated and logs in with CSRF header", async () => {
    let loggedIn = false;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return Promise.resolve(
          loggedIn ? jsonRes(MULTI_PROPERTY_AUTH) : new Response(null, { status: 401 }),
        );
      }
      if (url === "/api/auth/csrf") return Promise.resolve(jsonRes({ csrf_token: "prelogin.csrf" }));
      if (url === "/api/auth/login") {
        loggedIn = true;
        return Promise.resolve(jsonRes(MULTI_PROPERTY_AUTH));
      }
      if (url.includes("/pms/front-desk/today")) return Promise.resolve(jsonRes(EMPTY_FRONT_DESK));
      if (url.endsWith("/pms/rooms/")) return Promise.resolve(jsonRes([]));
      return Promise.resolve(new Response(null, { status: 404 }));
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByLabelText("Email aziendale");
    await user.type(screen.getByLabelText("Email aziendale"), "chiara@hotel.it");
    await user.type(screen.getByLabelText("Password"), "HotelSecurePass123!");
    await user.click(screen.getByRole("button", { name: "Accedi" }));

    expect(await screen.findByRole("heading", { name: "Grand Hotel Aurora" })).toBeInTheDocument();

    const loginCall = fetchMock.mock.calls.find((c) => c[0] === "/api/auth/login");
    expect(loginCall).toBeDefined();
    const loginHeaders = new Headers(loginCall?.[1]?.headers);
    expect(loginHeaders.get("X-CSRF-Token")).toBe("prelogin.csrf");
  });

  it("allows multi-property staff to switch active property and log out", async () => {
    const fetchMock = mockAuthenticatedFetch((url) => {
      if (url === "/api/auth/logout") return new Response(null, { status: 204 });
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Grand Hotel Aurora" })).toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText("Seleziona struttura"),
      "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    );
    expect(screen.getByRole("heading", { name: "Boutique Villa Sole" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Management Insights" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Esci" }));
    expect(await screen.findByRole("button", { name: "Accedi" })).toBeInTheDocument();

    const logoutCall = fetchMock.mock.calls.find((call) => call[0] === "/api/auth/logout");
    expect(logoutCall).toBeDefined();
    const logoutHeaders = new Headers(logoutCall?.[1]?.headers);
    expect(logoutHeaders.get("X-CSRF-Token")).toBe("rotated.csrf.token");
  });

  it("shows the end-of-day report and closes the business day after confirmation", async () => {
    let closeBody: unknown = null;
    mockAuthenticatedFetch((url, init) => {
      if (url.includes("/pms/night-audit/close")) {
        closeBody = JSON.parse(String(init?.body));
        return jsonRes({ audit: nightAudit(true), marked_no_show: [PENDING_GUEST] });
      }
      if (url.includes("/pms/night-audit")) return jsonRes(nightAudit(closeBody !== null));
      if (url === "/api/auth/csrf") return jsonRes({ csrf_token: "rotated.csrf.token" });
      return null;
    });

    renderApp();
    const user = userEvent.setup();
    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.click(screen.getByRole("button", { name: "Chiusura Giornata" }));

    expect(await screen.findByText("Addebitato per errore")).toBeInTheDocument();
    expect(screen.getByText(/verranno segnati no show/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox")).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Chiudi giornata" }));
    expect(closeBody).toBeNull(); // a second, explicit confirmation is required
    await user.click(screen.getByRole("button", { name: "Sì, chiudi la giornata" }));

    expect(await screen.findByText(/Segnati no show: Anna Verdi/)).toBeInTheDocument();
    expect(closeBody).toMatchObject({ business_date: expect.any(String), mark_no_shows: true });
    expect(screen.getByText(/Chiusa da Chiara Ferri/)).toBeInTheDocument();
  });

  it("runs instant search and displays page-cited results", async () => {
    mockAuthenticatedFetch((url) => {
      if (url.includes("/search/")) {
        return jsonRes({
          query: "Cambio camera",
          total: 1,
          latency_ms: 12,
          results: [
            {
              chunk_id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
              document_id: "dddddddd-dddd-dddd-dddd-dddddddddddd",
              document_title: "SOP Front Desk 2026",
              filename: "SOP_FrontDesk.pdf",
              category: "sop",
              partner_name: null,
              valid_to: null,
              is_expired: false,
              page_number: 6,
              excerpt: "Verificare camera pulita stessa categoria e avvisare Housekeeping.",
              score: 0.032,
              semantic_score: 0.89,
              lexical_score: 0.72,
            },
          ],
        });
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.click(screen.getByRole("button", { name: "Ricerca Istantanea" }));
    await user.type(screen.getByLabelText("Cerca nei documenti della struttura"), "Cambio camera");
    await user.click(screen.getByRole("button", { name: "Cerca" }));

    expect(await screen.findByText("SOP Front Desk 2026")).toBeInTheDocument();
    expect(screen.getByText("[SOP_FrontDesk.pdf · p. 6]")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Apri documento \(p\. 6\)/ })).toHaveAttribute(
      "href",
      "/api/properties/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/documents/dddddddd-dddd-dddd-dddd-dddddddddddd/file#page=6",
    );
  });

  it("opens document archive and lists documents for the active property", async () => {
    mockAuthenticatedFetch((url) => {
      if (url.includes("/documents/")) {
        return jsonRes([
          {
            id: "dddddddd-dddd-dddd-dddd-dddddddddddd",
            property_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            title: "Contratto Alpitour 2026",
            filename: "alpitour_2026.pdf",
            content_type: "application/pdf",
            category: "contract_to",
            min_role: "back_office",
            department: "booking",
            partner_name: "Alpitour",
            valid_from: "2026-01-01",
            valid_to: "2026-12-31",
            is_expired: false,
            status: "ready",
            page_count: 8,
            error_message: null,
            created_at: "2026-12-01T10:00:00Z",
            archived_at: null,
          },
        ]);
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.selectOptions(
      screen.getByLabelText("Seleziona struttura"),
      "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    );
    await user.click(screen.getByRole("button", { name: "Archivio Documenti" }));

    expect(await screen.findByText("Contratto Alpitour 2026")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Carica e indicizza" })).toBeInTheDocument();
  });

  it("renders Quadro Camere live room occupancy and updates ticket status with CSRF", async () => {
    const fetchMock = mockAuthenticatedFetch((url, init) => {
      if (url.endsWith("/pms/rooms/")) {
        return jsonRes([
          {
            id: "r-203",
            property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            number: "203",
            floor: 2,
            category: "standard",
            housekeeping_status: "clean",
            base_rate: "180.00",
            is_occupied: true,
            open_ticket_count: 1,
            active_reservation: {
              id: "res-1",
              property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              guest_name: "Mario Rossi",
              guest_email: null,
              guest_phone: null,
              adults: 2,
              children: 0,
              room_id: "r-203",
              room_number: "203",
              check_in: "2026-12-14",
              check_out: "2026-12-17",
              nights: 3,
              source: "direct",
              partner_name: null,
              rate_plan: "BB_FLEX",
              nightly_rate: "180.00",
              city_tax_per_night: "7.00",
              total_charges: "582.00",
              total_paid: "0.00",
              balance_due: "582.00",
              notes: null,
              status: "checked_in",
              created_at: "2026-12-14T10:00:00Z",
            },
          },
        ]);
      }
      if (url.endsWith("/pms/tickets/")) {
        return jsonRes([
          {
            id: "t-1",
            property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            room_id: "r-203",
            room_number: "203",
            department: "maintenance",
            priority: "high",
            summary: "Condizionatore rumoroso in 203",
            status: "open",
            created_by: null,
            created_at: "2026-12-15T10:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/pms/tickets/t-1") && init?.method === "PATCH") {
        return jsonRes({
          id: "t-1",
          property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
          room_id: "r-203",
          room_number: "203",
          department: "maintenance",
          priority: "high",
          summary: "Condizionatore rumoroso in 203",
          status: "done",
          created_by: null,
          created_at: "2026-12-15T10:00:00Z",
        });
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.click(screen.getByRole("button", { name: "Quadro Camere" }));

    expect(await screen.findByText("Mario Rossi")).toBeInTheDocument();
    expect(await screen.findByText("Condizionatore rumoroso in 203")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Completa" }));

    const patchCall = fetchMock.mock.calls.find(
      (call) =>
        call[0] === "/api/properties/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/pms/tickets/t-1" &&
        call[1]?.method === "PATCH",
    );
    expect(patchCall).toBeDefined();
    const patchHeaders = new Headers(patchCall?.[1]?.headers);
    expect(patchHeaders.get("X-CSRF-Token")).toBe("rotated.csrf.token");
  });

  it("streams Desk Copilot SSE, syncs PDF viewer to cited page, and confirms Action Card", async () => {
    const ssePayload = [
      'event: session\ndata: {"session_id":"sess-1"}\n\n',
      'event: tool_start\ndata: {"tool_name":"get_room_and_reservation"}\n\n',
      'event: tool_result\ndata: {"tool_name":"get_room_and_reservation","ok":true}\n\n',
      'event: token\ndata: {"delta":"Camera 305 libera e pulita secondo procedura."}\n\n',
      `event: citations\ndata: ${JSON.stringify({
        citations: [
          {
            chunk_id: "chunk-2",
            document_id: "doc-sop",
            document_title: "SOP Front Desk — Grand Hotel Aurora",
            filename: "SOP_FrontDesk_Aurora.pdf",
            page_number: 2,
            excerpt: "Spostare l'ospite in una camera pulita della stessa categoria.",
            is_expired: false,
            score: 0.032,
          },
        ],
      })}\n\n`,
      `event: action_proposal\ndata: ${JSON.stringify({
        proposal: {
          id: "prop-1",
          property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
          message_id: "msg-1",
          proposed_by: "11111111-1111-1111-1111-111111111111",
          action_type: "move_guest_room",
          payload: { from_room: "203", target_room: "305" },
          summary_text:
            "Sposta Mario Rossi da 203 → 305 · Categoria Standard · Avviso riassetto Housekeeping su 203",
          requires_manager_approval: false,
          status: "proposed",
          idempotency_key: "move:1:305:abc",
          confirmed_by: null,
          confirmed_at: null,
          result: null,
          created_at: "2026-12-15T10:00:00Z",
        },
      })}\n\n`,
      'event: done\ndata: {"message_id":"msg-1","session_id":"sess-1","unanswered":false,"confidence_score":0.85,"latency_ms":42}\n\n',
    ].join("");

    const fetchMock = mockAuthenticatedFetch((url) => {
      if (url.endsWith("/chat/stream")) {
        const sseStream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(ssePayload));
            controller.close();
          },
        });
        return new Response(sseStream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      if (url.endsWith("/actions/prop-1/confirm")) {
        return jsonRes({
          id: "prop-1",
          property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
          message_id: "msg-1",
          proposed_by: "11111111-1111-1111-1111-111111111111",
          action_type: "move_guest_room",
          payload: { from_room: "203", target_room: "305" },
          summary_text:
            "Sposta Mario Rossi da 203 → 305 · Categoria Standard · Avviso riassetto Housekeeping su 203",
          requires_manager_approval: false,
          status: "executed",
          idempotency_key: "move:1:305:abc",
          confirmed_by: "11111111-1111-1111-1111-111111111111",
          confirmed_at: "2026-12-15T10:01:00Z",
          result: { from_room: "203", to_room: "305" },
          created_at: "2026-12-15T10:00:00Z",
        });
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.click(screen.getByRole("button", { name: "Desk Copilot" }));
    await user.type(screen.getByLabelText("Chiedi a Desk Copilot"), "Sposta Mario Rossi dalla 203");
    await user.click(screen.getByRole("button", { name: "Invia" }));

    expect(
      await screen.findByText("Camera 305 libera e pulita secondo procedura."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "[SOP_FrontDesk_Aurora.pdf · p. 2]" }),
    ).toBeInTheDocument();

    const pdfPane = screen.getByLabelText("Viewer PDF documento citato");
    expect(pdfPane).toHaveTextContent("Estratto citato · Pagina 2");
    expect(pdfPane).toHaveTextContent("Pagina 2 / 3");

    await user.click(screen.getByRole("button", { name: "Conferma" }));
    expect(await screen.findByText("Eseguita")).toBeInTheDocument();

    const confirmCall = fetchMock.mock.calls.find(
      (call) =>
        call[0] === "/api/properties/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/actions/prop-1/confirm",
    );
    expect(confirmCall).toBeDefined();
    const confirmHeaders = new Headers(confirmCall?.[1]?.headers);
    expect(confirmHeaders.get("X-CSRF-Token")).toBe("rotated.csrf.token");
  });

  it("shows Management Insights for manager role and approves pending upgrade", async () => {
    const pendingUpgrade = {
      id: "upg-1",
      property_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
      message_id: null,
      proposed_by: "11111111-1111-1111-1111-111111111111",
      action_type: "request_upgrade_approval",
      payload: { from_room: "101", target_room: "203" },
      summary_text: "Richiesta approvazione Direzione: sposta ospite 101 → 203 (Suite)",
      requires_manager_approval: true,
      status: "pending_approval",
      idempotency_key: "move:1:203:upg",
      confirmed_by: null,
      confirmed_at: null,
      result: null,
      created_at: "2026-12-16T09:00:00Z",
    };

    const fetchMock = mockAuthenticatedFetch((url, init) => {
      if (url.includes("/actions/?pending_approval_only=true")) return jsonRes([pendingUpgrade]);
      if (url.includes("/analytics/overview/")) {
        return jsonRes({
          period_days: 30,
          total_questions: 14,
          unanswered_questions: 2,
          shift_volumes: [
            { shift: "morning", label: "Mattina (06–14)", questions: 8, unanswered: 1, actions_proposed: 3 },
            { shift: "afternoon", label: "Pomeriggio (14–22)", questions: 4, unanswered: 0, actions_proposed: 1 },
            { shift: "night", label: "Notte (22–06)", questions: 2, unanswered: 1, actions_proposed: 0 },
          ],
          department_volumes: [{ department: "front_desk", questions: 10, unanswered: 1 }],
          sop_gaps: [
            {
              question: "Procedura POS offline durante Night Audit?",
              department: "night_audit",
              shift: "night",
              asked_at: "2026-12-16T01:20:00Z",
            },
          ],
          action_summary: {
            total: 4,
            executed: 3,
            rejected: 0,
            pending_approval: 1,
            escalation_count: 1,
            escalation_rate: 0.25,
          },
          ticket_summary: [
            { department: "housekeeping", open_count: 2, in_progress_count: 0, done_count: 4 },
            { department: "maintenance", open_count: 1, in_progress_count: 1, done_count: 2 },
          ],
          contract_alerts: [
            {
              document_id: "doc-exp",
              title: "Accordo Fornitore LindoTech",
              partner_name: "LindoTech Srl",
              category: "supplier",
              valid_to: "2026-12-28",
              days_remaining: 12,
              is_expired: false,
            },
          ],
        });
      }
      if (url.includes("/audit/")) {
        return jsonRes({
          total: 1,
          limit: 10,
          offset: 0,
          items: [
            {
              id: "ev-1",
              event_type: "action.move_guest_room.confirmed",
              target_type: "action_proposal",
              target_id: "prop-12345678",
              actor_email: "chiara@hotel.it",
              actor_name: "Chiara Ferri",
              metadata: {},
              created_at: "2026-12-16T08:00:00Z",
            },
          ],
        });
      }
      if (url.endsWith("/actions/upg-1/confirm") && init?.method === "POST") {
        return jsonRes({ ...pendingUpgrade, status: "executed" });
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    expect(screen.queryByRole("button", { name: "Management Insights" })).not.toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText("Seleziona struttura"),
      "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    );
    await user.click(screen.getByRole("button", { name: "Management Insights" }));

    expect(await screen.findByText(/Procedura POS offline durante Night Audit\?/)).toBeInTheDocument();
    expect(await screen.findByText("Accordo Fornitore LindoTech")).toBeInTheDocument();
    expect(await screen.findByText("action.move_guest_room.confirmed")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approva ed esegui" }));

    const approveCall = fetchMock.mock.calls.find(
      (call) =>
        call[0] === "/api/properties/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/actions/upg-1/confirm",
    );
    expect(approveCall).toBeDefined();
    const approveHeaders = new Headers(approveCall?.[1]?.headers);
    expect(approveHeaders.get("X-CSRF-Token")).toBe("rotated.csrf.token");
  });

  it("renders Front Desk Arrivals/In-House, Occupancy Calendar, and Cash/Card Revenue breakdown", async () => {
    const arrivalRes = {
      id: "res-arr-1",
      property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      guest_name: "Giulia Ferrari",
      guest_email: "giulia@example.it",
      guest_phone: null,
      adults: 2,
      children: 0,
      room_id: "r-102",
      room_number: "102",
      check_in: "2026-12-16",
      check_out: "2026-12-19",
      nights: 3,
      source: "direct",
      partner_name: null,
      rate_plan: "BB_FLEX",
      nightly_rate: "180.00",
      city_tax_per_night: "7.00",
      total_charges: "582.00",
      total_paid: "150.00",
      balance_due: "432.00",
      notes: "Arrivo ore 15:00",
      status: "confirmed",
      created_at: "2026-12-15T10:00:00Z",
    };

    const fetchMock = mockAuthenticatedFetch((url, init) => {
      if (url.includes("/pms/front-desk/today")) {
        return jsonRes({
          business_date: "2026-12-16",
          total_rooms: 14,
          occupied_rooms: 7,
          available_clean_rooms: 5,
          occupancy_pct: 50.0,
          adr_today: "192.50",
          revpar_today: "96.25",
          expected_room_revenue_today: "1347.50",
          arrivals: [arrivalRes],
          in_house: [],
          departures: [],
        });
      }
      if (url.endsWith("/pms/rooms/")) {
        return jsonRes([
          {
            id: "r-102",
            property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            number: "102",
            floor: 1,
            category: "standard",
            housekeeping_status: "clean",
            base_rate: "180.00",
            is_occupied: false,
            active_reservation: null,
            open_ticket_count: 0,
          },
        ]);
      }
      if (url.endsWith("/pms/reservations/res-arr-1/check-in") && init?.method === "POST") {
        return jsonRes({ ...arrivalRes, status: "checked_in" });
      }
      if (url.includes("/pms/calendar")) {
        return jsonRes({
          start_date: "2026-12-16",
          days: 14,
          rooms: [
            {
              id: "r-102",
              property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              number: "102",
              floor: 1,
              category: "standard",
              housekeeping_status: "clean",
              base_rate: "180.00",
              is_occupied: true,
              active_reservation: null,
              open_ticket_count: 0,
            },
          ],
          reservations: [{ ...arrivalRes, status: "checked_in" }],
          daily_occupancy: [
            {
              stay_date: "2026-12-16",
              occupied_rooms: 1,
              total_rooms: 1,
              occupancy_pct: 100.0,
              room_revenue: "180.00",
            },
            {
              stay_date: "2026-12-17",
              occupied_rooms: 1,
              total_rooms: 1,
              occupancy_pct: 100.0,
              room_revenue: "180.00",
            },
          ],
        });
      }
      if (url.endsWith("/pms/reservations/res-arr-1/folio")) {
        return jsonRes({
          reservation: arrivalRes,
          entries: [
            {
              id: "tx-1",
              property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              reservation_id: "res-arr-1",
              entry_type: "charge",
              charge_category: "room",
              payment_method: null,
              card_brand: null,
              description: "Pernottamento 3 notti",
              amount: "540.00",
              posted_by: null,
              posted_at: "2026-12-16T09:00:00Z",
            },
            {
              id: "tx-2",
              property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              reservation_id: "res-arr-1",
              entry_type: "charge",
              charge_category: "minibar",
              payment_method: null,
              card_brand: null,
              description: "Minibar Acqua & Snack",
              amount: "42.00",
              posted_by: null,
              posted_at: "2026-12-16T11:00:00Z",
            },
            {
              id: "tx-3",
              property_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              reservation_id: "res-arr-1",
              entry_type: "payment",
              charge_category: null,
              payment_method: "card",
              card_brand: "visa",
              description: "Acconto Carta Visa",
              amount: "150.00",
              posted_by: null,
              posted_at: "2026-12-16T11:30:00Z",
            },
          ],
        });
      }
      if (url.includes("/pms/revenue/summary")) {
        return jsonRes({
          period_days: 30,
          start_date: "2026-11-17",
          end_date: "2026-12-16",
          total_room_revenue: "3200.00",
          total_extras_revenue: "145.00",
          total_city_tax: "112.00",
          total_collected: "2480.00",
          open_balance: "977.00",
          occupied_room_nights: 16,
          available_room_nights: 420,
          occupancy_pct: 3.8,
          adr: "200.00",
          revpar: "7.62",
          payments_by_method: [
            { method: "cash", label: "Contanti", transaction_count: 2, total_amount: "480.00" },
            { method: "card", label: "Carta POS", transaction_count: 4, total_amount: "2000.00" },
            { method: "bank_transfer", label: "Bonifico", transaction_count: 0, total_amount: "0.00" },
            { method: "agency_voucher", label: "Voucher TO / Azienda", transaction_count: 0, total_amount: "0.00" },
          ],
          card_brand_breakdown: [
            { brand: "visa", label: "Visa", transaction_count: 2, total_amount: "1100.00" },
            { brand: "mastercard", label: "Mastercard", transaction_count: 1, total_amount: "500.00" },
            { brand: "amex", label: "American Express", transaction_count: 1, total_amount: "400.00" },
            { brand: "pagobancomat", label: "PagoBANCOMAT", transaction_count: 0, total_amount: "0.00" },
            { brand: "other", label: "Altra Carta", transaction_count: 0, total_amount: "0.00" },
          ],
          revenue_by_source: [
            {
              source: "direct",
              label: "Diretto",
              reservation_count: 3,
              room_nights: 8,
              room_revenue: "1600.00",
              adr: "200.00",
            },
          ],
          recent_payments: [],
        });
      }
      return null;
    });

    renderApp();
    const user = userEvent.setup();

    expect(await screen.findByText("Giulia Ferrari")).toBeInTheDocument();
    expect(screen.getByText(/#RES-ARR-/)).toBeInTheDocument();
    expect(screen.getByText("Pulita")).toBeInTheDocument();

    // Open OPERA Slide-Over Workspace & check Billing Windows + 1-click Salda tutto
    await user.click(screen.getByRole("button", { name: "Conto" }));
    expect(await screen.findByText(/Finestra 1 · Camera & Tasse/)).toBeInTheDocument();
    expect(screen.getByText(/Finestra 2 · Extra & F&B/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Salda tutto/ }));
    expect(screen.getByLabelText("Importo movimento")).toHaveValue(432);
    await user.click(screen.getByRole("button", { name: "Soggiorno & Modifica" }));
    expect(screen.getByRole("button", { name: "Salva modifiche soggiorno" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Chiudi scheda" }));

    await user.click(screen.getByRole("button", { name: "Check-in" }));
    const ciCall = fetchMock.mock.calls.find((c) =>
      String(c[0]).endsWith("/pms/reservations/res-arr-1/check-in"),
    );
    expect(ciCall).toBeDefined();

    await user.click(screen.getByRole("button", { name: "Calendario" }));
    expect(
      await screen.findByRole("heading", { name: /Calendario Occupazione/ }),
    ).toBeInTheDocument();
    const roomDiaryBtn = await screen.findByRole("button", { name: /Giulia Ferrari · €180\.00/ });
    expect(roomDiaryBtn.closest("td")).toHaveAttribute("colspan", "2");

    await user.click(screen.getByRole("button", { name: "Introiti & POS" }));
    expect(
      await screen.findByText("Incassi per Metodo (Cash vs Carta vs Bonifico)"),
    ).toBeInTheDocument();
    expect(screen.getByText("American Express")).toBeInTheDocument();
  });
});
