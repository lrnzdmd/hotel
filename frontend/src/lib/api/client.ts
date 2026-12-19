import type { components } from "@/lib/api/schema";
import { intlLocale } from "@/i18n/core";

export type HealthResponse = components["schemas"]["HealthResponse"];
export type AuthMeResponse = components["schemas"]["AuthMeResponse"];
export type CsrfTokenResponse = components["schemas"]["CsrfTokenResponse"];
export type LoginRequest = components["schemas"]["LoginRequest"];
export type UserMembership = components["schemas"]["UserMembershipResponse"];
export type Role = components["schemas"]["Role"];
export type DocumentCategory = components["schemas"]["DocumentCategory"];
export type DocumentStatus = components["schemas"]["DocumentStatus"];
export type DocumentResponse = components["schemas"]["DocumentResponse"];
export type SearchHitResponse = components["schemas"]["SearchHitResponse"];
export type SearchResponse = components["schemas"]["SearchResponse"];
export type RoomCategory = components["schemas"]["RoomCategory"];
export type HousekeepingStatus = components["schemas"]["HousekeepingStatus"];
export type RoomResponse = components["schemas"]["RoomResponse"];
export type ReservationResponse = components["schemas"]["ReservationResponse"];
export type TicketDepartment = components["schemas"]["TicketDepartment"];
export type TicketPriority = components["schemas"]["TicketPriority"];
export type TicketStatus = components["schemas"]["TicketStatus"];
export type ServiceTicketResponse = components["schemas"]["ServiceTicketResponse"];
export type ChatMode = components["schemas"]["ChatMode"];
export type ChatStreamRequest = components["schemas"]["ChatStreamRequest"];
export type CitationResponse = components["schemas"]["CitationResponse"];
export type ActionProposalResponse = components["schemas"]["ActionProposalResponse"];
export type ActionProposalStatus = components["schemas"]["ActionProposalStatus"];
export type ActionType = components["schemas"]["ActionType"];
export type AnalyticsOverviewResponse = components["schemas"]["AnalyticsOverviewResponse"];
export type AuditLogResponse = components["schemas"]["AuditLogResponse"];
export type AuditEventItem = components["schemas"]["AuditEventItem"];
export type ContractAlertItem = components["schemas"]["ContractAlertItem"];
export type ShiftVolumeItem = components["schemas"]["ShiftVolumeItem"];
export type SopGapItem = components["schemas"]["SopGapItem"];
export type ReservationSource = components["schemas"]["ReservationSource"];
export type ReservationStatus = components["schemas"]["ReservationStatus"];
export type ReservationCreateRequest = components["schemas"]["ReservationCreateRequest"];
export type ReservationUpdateRequest = components["schemas"]["ReservationUpdateRequest"];
export type FolioEntryType = components["schemas"]["FolioEntryType"];
export type ChargeCategory = components["schemas"]["ChargeCategory"];
export type PaymentMethod = components["schemas"]["PaymentMethod"];
export type CardBrand = components["schemas"]["CardBrand"];
export type FolioTransactionResponse = components["schemas"]["FolioTransactionResponse"];
export type FolioTransactionCreateRequest = components["schemas"]["FolioTransactionCreateRequest"];
export type ReservationFolioResponse = components["schemas"]["ReservationFolioResponse"];
export type FrontDeskTodayResponse = components["schemas"]["FrontDeskTodayResponse"];
export type OccupancyCalendarResponse = components["schemas"]["OccupancyCalendarResponse"];
export type RevenueSummaryResponse = components["schemas"]["RevenueSummaryResponse"];
export type FolioAdjustmentRequest = components["schemas"]["FolioAdjustmentRequest"];
export type NightAuditResponse = components["schemas"]["NightAuditResponse"];
export type NightAuditCloseRequest = components["schemas"]["NightAuditCloseRequest"];
export type NightAuditCloseResponse = components["schemas"]["NightAuditCloseResponse"];
export type GuestDocumentType = components["schemas"]["GuestDocumentType"];
export type GuestRegistrationFields = components["schemas"]["GuestRegistrationFields"];
export type GuestRegistrationRequest = components["schemas"]["GuestRegistrationRequest"];
export type GuestRegistrationResponse = components["schemas"]["GuestRegistrationResponse"];
export type CityTaxSuggestionResponse = components["schemas"]["CityTaxSuggestionResponse"];
export type CityTaxSettings = components["schemas"]["CityTaxSettings-Output"];
export type CityTaxSettingsInput = components["schemas"]["CityTaxSettings-Input"];
export type DocumentScanRequest = components["schemas"]["DocumentScanRequest"];
export type DocumentScanResponse = components["schemas"]["DocumentScanResponse"];

export function formatEuro(value: string | number): string {
  const num = typeof value === "string" ? Number(value) : value;
  if (Number.isNaN(num)) return "€ 0,00";
  return new Intl.NumberFormat(intlLocale(), {
    style: "currency",
    currency: "EUR",
  }).format(num);
}

export type ChatStreamEvent =
  | { event: "session"; data: { session_id: string } }
  | { event: "tool_start"; data: { tool_name: string } }
  | { event: "tool_result"; data: { tool_name: string; ok: boolean } }
  | { event: "token"; data: { delta: string } }
  | { event: "citations"; data: { citations: CitationResponse[] } }
  | { event: "action_proposal"; data: { proposal: ActionProposalResponse } }
  | {
      event: "done";
      data: {
        message_id: string;
        session_id: string;
        unanswered: boolean;
        confidence_score: number | null;
        latency_ms: number;
      };
    }
  | { event: "error"; data: { detail: string } };

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

// Strictly kept in memory (never localStorage / sessionStorage).
let inMemoryCsrfToken: string | null = null;

export function setInMemoryCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(detail: string, status: number) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.length > 0) {
      return data.detail;
    }
  } catch {
    // Ignore JSON parse errors on non-JSON responses.
  }
  return `Richiesta non riuscita (codice ${response.status})`;
}

export async function ensureCsrfToken(): Promise<string> {
  if (inMemoryCsrfToken) {
    return inMemoryCsrfToken;
  }
  const response = await fetch("/api/auth/csrf", {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status);
  }
  const data = (await response.json()) as CsrfTokenResponse;
  inMemoryCsrfToken = data.csrf_token;
  return data.csrf_token;
}

export async function apiFetch<T>(input: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const headers = new Headers(init?.headers);
  headers.set("Accept", "application/json");

  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  if (init?.body && !isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (UNSAFE_METHODS.has(method)) {
    const csrf = await ensureCsrfToken();
    headers.set("X-CSRF-Token", csrf);
  }

  const response = await fetch(input, {
    credentials: "include",
    ...init,
    method,
    headers,
  });

  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/health");
}

export async function fetchCurrentUser(): Promise<AuthMeResponse | null> {
  const response = await fetch("/api/auth/me", {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });

  if (response.status === 401) {
    inMemoryCsrfToken = null;
    return null;
  }

  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status);
  }

  const data = (await response.json()) as AuthMeResponse;
  inMemoryCsrfToken = data.csrf_token;
  return data;
}

export async function login(payload: LoginRequest): Promise<AuthMeResponse> {
  inMemoryCsrfToken = null;
  await ensureCsrfToken();

  const data = await apiFetch<AuthMeResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  inMemoryCsrfToken = data.csrf_token;
  return data;
}

export async function logout(): Promise<void> {
  await apiFetch<void>("/api/auth/logout", {
    method: "POST",
  });
  inMemoryCsrfToken = null;
}

export function listDocuments(
  propertyId: string,
  params?: {
    category?: DocumentCategory;
    include_expired?: boolean;
    q?: string;
  },
): Promise<DocumentResponse[]> {
  const searchParams = new URLSearchParams();
  if (params?.category) searchParams.set("category", params.category);
  if (params?.include_expired !== undefined) {
    searchParams.set("include_expired", String(params.include_expired));
  }
  if (params?.q && params.q.trim()) searchParams.set("q", params.q.trim());
  const qs = searchParams.toString();
  return apiFetch<DocumentResponse[]>(
    `/api/properties/${propertyId}/documents/${qs ? `?${qs}` : ""}`,
  );
}

export function uploadDocument(propertyId: string, formData: FormData): Promise<DocumentResponse> {
  return apiFetch<DocumentResponse>(`/api/properties/${propertyId}/documents/`, {
    method: "POST",
    body: formData,
  });
}

export function archiveDocument(propertyId: string, documentId: string): Promise<void> {
  return apiFetch<void>(`/api/properties/${propertyId}/documents/${documentId}`, {
    method: "DELETE",
  });
}

export function searchDocuments(
  propertyId: string,
  params: {
    q: string;
    category?: DocumentCategory;
    include_expired?: boolean;
    limit?: number;
  },
): Promise<SearchResponse> {
  const searchParams = new URLSearchParams({ q: params.q });
  if (params.category) searchParams.set("category", params.category);
  if (params.include_expired) searchParams.set("include_expired", "true");
  if (params.limit) searchParams.set("limit", String(params.limit));
  return apiFetch<SearchResponse>(
    `/api/properties/${propertyId}/search/?${searchParams.toString()}`,
  );
}

export function documentFileUrl(
  propertyId: string,
  documentId: string,
  pageNumber?: number,
): string {
  const base = `/api/properties/${propertyId}/documents/${documentId}/file`;
  return pageNumber ? `${base}#page=${pageNumber}` : base;
}

export function listPmsRooms(propertyId: string): Promise<RoomResponse[]> {
  return apiFetch<RoomResponse[]>(`/api/properties/${propertyId}/pms/rooms/`);
}

/** Rooms free for a whole stay (out-of-order excluded). */
export function listAvailableRooms(
  propertyId: string,
  params: {
    checkIn: string;
    checkOut: string;
    excludeReservationId?: string;
    onlyClean?: boolean;
  },
): Promise<RoomResponse[]> {
  const qs = new URLSearchParams({ check_in: params.checkIn, check_out: params.checkOut });
  if (params.excludeReservationId) qs.set("exclude_reservation_id", params.excludeReservationId);
  if (params.onlyClean) qs.set("only_clean", "true");
  return apiFetch<RoomResponse[]>(`/api/properties/${propertyId}/pms/rooms/available?${qs}`);
}

export function updateRoomHousekeeping(
  propertyId: string,
  roomId: string,
  housekeeping_status: HousekeepingStatus,
): Promise<RoomResponse> {
  return apiFetch<RoomResponse>(`/api/properties/${propertyId}/pms/rooms/${roomId}/housekeeping`, {
    method: "PATCH",
    body: JSON.stringify({ housekeeping_status }),
  });
}

export function listPmsTickets(
  propertyId: string,
  params?: { department?: TicketDepartment; status?: TicketStatus },
): Promise<ServiceTicketResponse[]> {
  const sp = new URLSearchParams();
  if (params?.department) sp.set("department", params.department);
  if (params?.status) sp.set("status", params.status);
  const qs = sp.toString();
  return apiFetch<ServiceTicketResponse[]>(
    `/api/properties/${propertyId}/pms/tickets/${qs ? `?${qs}` : ""}`,
  );
}

export function updatePmsTicketStatus(
  propertyId: string,
  ticketId: string,
  status: TicketStatus,
): Promise<ServiceTicketResponse> {
  return apiFetch<ServiceTicketResponse>(`/api/properties/${propertyId}/pms/tickets/${ticketId}`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

function dispatchSseFrame(rawFrame: string, onEvent: (event: ChatStreamEvent) => void): void {
  const trimmed = rawFrame.trim();
  if (!trimmed) return;

  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of trimmed.split(/\r?\n/)) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (dataLines.length === 0) return;
  const parsed = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
  onEvent({ event: eventName, data: parsed } as ChatStreamEvent);
}

export async function streamChat(
  propertyId: string,
  body: ChatStreamRequest,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const csrf = await ensureCsrfToken();
  const response = await fetch(`/api/properties/${propertyId}/chat/stream`, {
    method: "POST",
    credentials: "include",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "X-CSRF-Token": csrf,
    },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status);
  }

  if (!response.body) {
    throw new ApiError("Risposta streaming non disponibile", 500);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIdx = buffer.indexOf("\n\n");
    while (sepIdx !== -1) {
      const frame = buffer.slice(0, sepIdx);
      buffer = buffer.slice(sepIdx + 2);
      dispatchSseFrame(frame, onEvent);
      sepIdx = buffer.indexOf("\n\n");
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    dispatchSseFrame(buffer, onEvent);
  }
}

export function listActionProposals(
  propertyId: string,
  params?: { status?: ActionProposalStatus; pending_approval_only?: boolean },
): Promise<ActionProposalResponse[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set("status", params.status);
  if (params?.pending_approval_only) sp.set("pending_approval_only", "true");
  const qs = sp.toString();
  return apiFetch<ActionProposalResponse[]>(
    `/api/properties/${propertyId}/actions/${qs ? `?${qs}` : ""}`,
  );
}

export function confirmActionProposal(
  propertyId: string,
  actionId: string,
): Promise<ActionProposalResponse> {
  return apiFetch<ActionProposalResponse>(
    `/api/properties/${propertyId}/actions/${actionId}/confirm`,
    { method: "POST" },
  );
}

export function rejectActionProposal(
  propertyId: string,
  actionId: string,
): Promise<ActionProposalResponse> {
  return apiFetch<ActionProposalResponse>(
    `/api/properties/${propertyId}/actions/${actionId}/reject`,
    { method: "POST" },
  );
}

export function fetchAnalyticsOverview(
  propertyId: string,
  days = 30,
): Promise<AnalyticsOverviewResponse> {
  return apiFetch<AnalyticsOverviewResponse>(
    `/api/properties/${propertyId}/analytics/overview/?days=${days}`,
  );
}

export function fetchAuditLog(
  propertyId: string,
  params?: { event_type?: string; target_type?: string; limit?: number; offset?: number },
): Promise<AuditLogResponse> {
  const sp = new URLSearchParams();
  if (params?.event_type) sp.set("event_type", params.event_type);
  if (params?.target_type) sp.set("target_type", params.target_type);
  if (params?.limit !== undefined) sp.set("limit", String(params.limit));
  if (params?.offset !== undefined) sp.set("offset", String(params.offset));
  const qs = sp.toString();
  return apiFetch<AuditLogResponse>(`/api/properties/${propertyId}/audit/${qs ? `?${qs}` : ""}`);
}

export function getFrontDeskToday(
  propertyId: string,
  targetDate?: string,
): Promise<FrontDeskTodayResponse> {
  const qs = targetDate ? `?target_date=${encodeURIComponent(targetDate)}` : "";
  return apiFetch<FrontDeskTodayResponse>(
    `/api/properties/${propertyId}/pms/front-desk/today${qs}`,
  );
}

export function getOccupancyCalendar(
  propertyId: string,
  params?: { start_date?: string; days?: number },
): Promise<OccupancyCalendarResponse> {
  const sp = new URLSearchParams();
  if (params?.start_date) sp.set("start_date", params.start_date);
  if (params?.days !== undefined) sp.set("days", String(params.days));
  const qs = sp.toString();
  return apiFetch<OccupancyCalendarResponse>(
    `/api/properties/${propertyId}/pms/calendar${qs ? `?${qs}` : ""}`,
  );
}

export function createReservation(
  propertyId: string,
  payload: ReservationCreateRequest,
): Promise<ReservationResponse> {
  return apiFetch<ReservationResponse>(`/api/properties/${propertyId}/pms/reservations/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateReservation(
  propertyId: string,
  reservationId: string,
  payload: ReservationUpdateRequest,
): Promise<ReservationResponse> {
  return apiFetch<ReservationResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function checkInReservation(
  propertyId: string,
  reservationId: string,
  roomNumber?: string,
): Promise<ReservationResponse> {
  return apiFetch<ReservationResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/check-in`,
    {
      method: "POST",
      body: JSON.stringify(roomNumber ? { room_number: roomNumber } : {}),
    },
  );
}

export function checkOutReservation(
  propertyId: string,
  reservationId: string,
): Promise<ReservationResponse> {
  return apiFetch<ReservationResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/check-out`,
    { method: "POST" },
  );
}

export function getReservationFolio(
  propertyId: string,
  reservationId: string,
): Promise<ReservationFolioResponse> {
  return apiFetch<ReservationFolioResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/folio`,
  );
}

export function postFolioTransaction(
  propertyId: string,
  reservationId: string,
  payload: FolioTransactionCreateRequest,
): Promise<FolioTransactionResponse> {
  return apiFetch<FolioTransactionResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/folio`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function postFolioAdjustment(
  propertyId: string,
  reservationId: string,
  payload: FolioAdjustmentRequest,
): Promise<FolioTransactionResponse> {
  return apiFetch<FolioTransactionResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/folio/adjustments`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function getNightAudit(
  propertyId: string,
  businessDate?: string,
): Promise<NightAuditResponse> {
  const qs = businessDate ? `?business_date=${encodeURIComponent(businessDate)}` : "";
  return apiFetch<NightAuditResponse>(`/api/properties/${propertyId}/pms/night-audit${qs}`);
}

export function closeBusinessDay(
  propertyId: string,
  payload: NightAuditCloseRequest,
): Promise<NightAuditCloseResponse> {
  return apiFetch<NightAuditCloseResponse>(`/api/properties/${propertyId}/pms/night-audit/close`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getRevenueSummary(propertyId: string, days = 30): Promise<RevenueSummaryResponse> {
  return apiFetch<RevenueSummaryResponse>(
    `/api/properties/${propertyId}/pms/revenue/summary?days=${days}`,
  );
}

function guestsUrl(propertyId: string, reservationId: string): string {
  return `/api/properties/${propertyId}/pms/reservations/${reservationId}/guests`;
}

export function listGuests(
  propertyId: string,
  reservationId: string,
): Promise<GuestRegistrationResponse[]> {
  return apiFetch<GuestRegistrationResponse[]>(guestsUrl(propertyId, reservationId));
}

export function saveGuest(
  propertyId: string,
  reservationId: string,
  payload: GuestRegistrationRequest,
  guestId?: string,
): Promise<GuestRegistrationResponse> {
  const base = guestsUrl(propertyId, reservationId);
  return apiFetch<GuestRegistrationResponse>(guestId ? `${base}/${guestId}` : base, {
    method: guestId ? "PUT" : "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteGuest(
  propertyId: string,
  reservationId: string,
  guestId: string,
): Promise<void> {
  return apiFetch<void>(`${guestsUrl(propertyId, reservationId)}/${guestId}`, {
    method: "DELETE",
  });
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Foto non leggibile."));
    reader.readAsDataURL(blob);
  });
}

/**
 * The photos travel as JSON (base64) so that no proxy or server spools them to a temporary
 * file: they are read by the local model in memory and discarded. Nothing is stored.
 */
export async function scanGuestDocument(
  propertyId: string,
  reservationId: string,
  front: Blob,
  back?: Blob | null,
): Promise<DocumentScanResponse> {
  const payload: DocumentScanRequest = {
    front: await blobToDataUrl(front),
    back: back ? await blobToDataUrl(back) : null,
  };
  return apiFetch<DocumentScanResponse>(`${guestsUrl(propertyId, reservationId)}/scan`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Tassa di soggiorno still to charge on a stay, by the hotel's Comune rules. */
export function suggestCityTax(
  propertyId: string,
  reservationId: string,
): Promise<CityTaxSuggestionResponse> {
  return apiFetch<CityTaxSuggestionResponse>(
    `/api/properties/${propertyId}/pms/reservations/${reservationId}/city-tax`,
  );
}

export function getCityTaxSettings(propertyId: string): Promise<CityTaxSettings> {
  return apiFetch<CityTaxSettings>(`/api/properties/${propertyId}/settings/city-tax`);
}

export function updateCityTaxSettings(
  propertyId: string,
  payload: CityTaxSettingsInput,
): Promise<CityTaxSettings> {
  return apiFetch<CityTaxSettings>(`/api/properties/${propertyId}/settings/city-tax`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}
