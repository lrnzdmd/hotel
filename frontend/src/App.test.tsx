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

describe("Auth, Property Selector, Instant Search & Archive", () => {
  it("shows login form when unauthenticated and logs in with CSRF header", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ csrf_token: "prelogin.csrf" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    renderApp();
    const user = userEvent.setup();

    await screen.findByLabelText("Email aziendale");
    await user.type(screen.getByLabelText("Email aziendale"), "chiara@hotel.it");
    await user.type(screen.getByLabelText("Password"), "HotelSecurePass123!");
    await user.click(screen.getByRole("button", { name: "Accedi" }));

    expect(await screen.findByRole("heading", { name: "Grand Hotel Aurora" })).toBeInTheDocument();

    const loginCall = fetchMock.mock.calls[2];
    expect(loginCall?.[0]).toBe("/api/auth/login");
    const loginHeaders = new Headers(loginCall?.[1]?.headers);
    expect(loginHeaders.get("X-CSRF-Token")).toBe("prelogin.csrf");
  });

  it("allows multi-property staff to switch active property and log out", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    renderApp();
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Grand Hotel Aurora" })).toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText("Seleziona struttura"),
      "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    );
    expect(screen.getByRole("heading", { name: "Boutique Villa Sole" })).toBeInTheDocument();
    expect(screen.getByLabelText("Includi scaduti")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Esci" }));
    expect(await screen.findByRole("button", { name: "Accedi" })).toBeInTheDocument();

    const logoutCall = fetchMock.mock.calls[1];
    expect(logoutCall?.[0]).toBe("/api/auth/logout");
    const logoutHeaders = new Headers(logoutCall?.[1]?.headers);
    expect(logoutHeaders.get("X-CSRF-Token")).toBe("rotated.csrf.token");
  });

  it("runs instant search and displays page-cited results", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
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
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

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
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify([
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
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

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
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify([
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
                room_id: "r-203",
                room_number: "203",
                check_in: "2026-12-14",
                check_out: "2026-12-17",
                source: "direct",
                partner_name: null,
                rate_plan: "BB_FLEX",
                notes: null,
                status: "checked_in",
                created_at: "2026-12-14T10:00:00Z",
              },
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify([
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
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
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
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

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

    const sseStream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(ssePayload));
        controller.close();
      },
    });

    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(sseStream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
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
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    await user.type(screen.getByLabelText("Chiedi a Desk Copilot"), "Sposta Mario Rossi dalla 203");
    await user.click(screen.getByRole("button", { name: "Invia" }));

    expect(
      await screen.findByText("Camera 305 libera e pulita secondo procedura."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "[SOP_FrontDesk_Aurora.pdf · p. 2]" })).toBeInTheDocument();

    // Right-side PDF viewer automatically jumped to cited page 2
    const pdfPane = screen.getByLabelText("Viewer PDF documento citato");
    expect(pdfPane).toHaveTextContent("Estratto citato · Pagina 2");
    expect(pdfPane).toHaveTextContent("Pagina 2 / 3");

    // Click 1-click Confirm on the Action Card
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

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return Promise.resolve(
          new Response(JSON.stringify(MULTI_PROPERTY_AUTH), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/actions/?pending_approval_only=true")) {
        return Promise.resolve(
          new Response(JSON.stringify([pendingUpgrade]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/analytics/overview/")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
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
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/audit/")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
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
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/actions/upg-1/confirm") && init?.method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ ...pendingUpgrade, status: "executed" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    });

    renderApp();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Grand Hotel Aurora" });
    // Front Desk on Aurora does NOT see Management Insights tab
    expect(screen.queryByRole("button", { name: "Management Insights" })).not.toBeInTheDocument();

    // Switch to Boutique Villa Sole (where Chiara is manager)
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
});
