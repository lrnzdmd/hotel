"""Shared building blocks for the Copilot agent tools.

Local 7B models are sloppy with formats: they send `305` instead of `"305"`, "domani"
instead of an ISO date, "contanti" instead of `cash`, mangle UUIDs and lose them between
chat turns. Everything here is deliberately lenient on input and strict on what reaches
the PMS.
"""

from __future__ import annotations

import json
import re
import secrets
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext
from app.models.copilot import ActionProposal
from app.models.enums import (
    ActionProposalStatus,
    ActionType,
    ChargeCategory,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.services.embeddings import EmbeddingClient
from app.services.pms import PMSAdapter, ReservationDTO, RoomDTO
from app.services.search import HybridSearchHit

ToolResult = tuple[bool, str]

# --------------------------------------------------------------------------- labels

CATEGORY_IT: dict[RoomCategory, str] = {
    RoomCategory.STANDARD: "Standard",
    RoomCategory.SUPERIOR: "Superior",
    RoomCategory.DELUXE: "Deluxe",
    RoomCategory.SUITE: "Suite",
}
DEPT_IT: dict[TicketDepartment, str] = {
    TicketDepartment.HOUSEKEEPING: "Housekeeping",
    TicketDepartment.MAINTENANCE: "Manutenzione",
}
HK_IT: dict[HousekeepingStatus, str] = {
    HousekeepingStatus.CLEAN: "pulita",
    HousekeepingStatus.DIRTY: "da pulire",
    HousekeepingStatus.INSPECTING: "in ispezione",
    HousekeepingStatus.OUT_OF_ORDER: "fuori servizio",
}
RES_STATUS_IT: dict[ReservationStatus, str] = {
    ReservationStatus.CONFIRMED: "confermata (non ancora arrivato)",
    ReservationStatus.CHECKED_IN: "in casa (check-in fatto)",
    ReservationStatus.CHECKED_OUT: "partito (check-out fatto)",
    ReservationStatus.CANCELLED: "cancellata",
    ReservationStatus.NO_SHOW: "no show",
}
TICKET_STATUS_IT: dict[TicketStatus, str] = {
    TicketStatus.OPEN: "aperta",
    TicketStatus.IN_PROGRESS: "in lavorazione",
    TicketStatus.DONE: "chiusa",
}
CHARGE_IT: dict[ChargeCategory, str] = {
    ChargeCategory.ROOM: "Camera",
    ChargeCategory.BREAKFAST: "Colazione",
    ChargeCategory.FNB: "Bar/Ristorante",
    ChargeCategory.MINIBAR: "Minibar",
    ChargeCategory.SPA: "Spa",
    ChargeCategory.CITY_TAX: "Tassa di soggiorno",
    ChargeCategory.LATE_CHECKOUT: "Late check-out",
    ChargeCategory.OTHER: "Altro",
}
PAYMENT_IT: dict[PaymentMethod, str] = {
    PaymentMethod.CASH: "contanti",
    PaymentMethod.CARD: "carta",
    PaymentMethod.BANK_TRANSFER: "bonifico",
    PaymentMethod.AGENCY_VOUCHER: "voucher agenzia",
}

# --------------------------------------------------------------------------- lenient types


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold().strip()


_ROOM_PREFIX_RE = re.compile(r"^(?:camera|stanza|room|numero|nr\.?|n\.?|#)\s*", re.IGNORECASE)


def normalize_room_number(value: Any) -> Any:
    """Accept 305, "305", "camera 305", "n. 305"."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return str(int(value))
    if isinstance(value, str):
        cleaned = value.strip()
        for _ in range(2):
            cleaned = _ROOM_PREFIX_RE.sub("", cleaned).strip()
        return cleaned.strip(" .,;:")
    return value


RoomNumber = Annotated[
    str, BeforeValidator(normalize_room_number), Field(min_length=1, max_length=20)
]

_RELATIVE_DAYS = {
    "oggi": 0,
    "today": 0,
    "stasera": 0,
    "stanotte": 0,
    "domani": 1,
    "tomorrow": 1,
    "dopodomani": 2,
    "ieri": -1,
    "yesterday": -1,
    "adesso": 0,
    "ora": 0,
    "now": 0,
    "attuale": 0,
}
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WEEKDAYS = {
    "lunedi": 0,
    "martedi": 1,
    "mercoledi": 2,
    "giovedi": 3,
    "venerdi": 4,
    "sabato": 5,
    "domenica": 6,
}
_DMY_RE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?$")


def parse_loose_date(value: Any) -> Any:
    """Accept ISO dates, "oggi"/"domani"/"ieri" and Italian DD/MM[/YYYY]."""
    if not isinstance(value, str):
        return value
    text = _fold(value)
    if text in _RELATIVE_DAYS:
        return date.today() + timedelta(days=_RELATIVE_DAYS[text])
    words = text.split()
    if words and words[0] in _WEEKDAYS:
        today = date.today()
        ahead = (_WEEKDAYS[words[0]] - today.weekday()) % 7
        if ahead == 0 and any(w.startswith("prossim") for w in words[1:]):
            ahead = 7
        return today + timedelta(days=ahead)
    if _ISO_RE.match(text):
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            return date.today()  # e.g. "0000-01-01" for "adesso": the model means today
        return date.today() if parsed.year < 2000 else parsed
    match = _DMY_RE.match(text)
    if match:
        day, month, year = match.groups()
        full_year = date.today().year if year is None else int(year)
        if full_year < 100:
            full_year += 2000
        return date(full_year, int(month), int(day))
    return value


_DAY_WORD_RE = re.compile(
    r"\b(oggi|domani|dopodomani|ieri|stasera|stanotte|"
    r"luned[iì]|marted[iì]|mercoled[iì]|gioved[iì]|venerd[iì]|sabato|domenica)"
    r"(\s+prossim[oa])?\b",
    re.IGNORECASE,
)


_TERM_HINTS = re.compile(r"\b(bancomat|pos)\b", re.IGNORECASE)


def annotate_user_message(text: str) -> str:
    """Deterministic hints for words small models misread (dates, payment terms)."""
    text = annotate_relative_dates(text)
    return _TERM_HINTS.sub(lambda m: f"{m.group(0)} [carta]", text)


def annotate_relative_dates(text: str) -> str:
    """'camere libere domenica?' -> 'camere libere domenica [2026-12-20]?'.

    Small models miscompute weekdays into dates; resolving them deterministically in the
    message lets the model simply copy the ISO date.
    """

    def repl(match: re.Match[str]) -> str:
        resolved = parse_loose_date(match.group(0))
        if isinstance(resolved, date):
            return f"{match.group(0)} [{resolved.isoformat()}]"
        return match.group(0)

    return _DAY_WORD_RE.sub(repl, text)


LooseDate = Annotated[
    date,
    BeforeValidator(parse_loose_date),
    Field(description="Scrivi la parola dell'operatore: oggi, domani, domenica… (o AAAA-MM-GG)"),
]


def parse_money(value: Any) -> Any:
    """Accept 35, "35", "35,50", "€ 35.50", "35 euro"."""
    if isinstance(value, int | float):
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = _fold(value).replace("€", "").replace("euro", "").replace(" ", "")
        if "," in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return value
    return value


Money = Annotated[Decimal, BeforeValidator(parse_money), Field(gt=0, le=50000)]


def _enum_parser(enum_cls: type[StrEnum], synonyms: dict[str, str]) -> Callable[[Any], Any]:
    def parse(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        key = _fold(value).replace("-", " ").replace("_", " ")
        for candidate in (key, key.replace(" ", "_")):
            if candidate in synonyms:
                return enum_cls(synonyms[candidate])
            try:
                return enum_cls(candidate)
            except ValueError:
                continue
        return value

    return parse


HousekeepingStatusIn = Annotated[
    HousekeepingStatus,
    BeforeValidator(
        _enum_parser(
            HousekeepingStatus,
            {
                "pulita": "clean",
                "pulito": "clean",
                "pronta": "clean",
                "sporca": "dirty",
                "da pulire": "dirty",
                "da rifare": "dirty",
                "in ispezione": "inspecting",
                "ispezione": "inspecting",
                "da controllare": "inspecting",
                "fuori servizio": "out_of_order",
                "out of order": "out_of_order",
                "ooo": "out_of_order",
                "guasta": "out_of_order",
            },
        )
    ),
]
parse_payment_method = _enum_parser(
    PaymentMethod,
    {
        "contanti": "cash",
        "carta": "card",
        "carta di credito": "card",
        "pos": "card",
        "bancomat": "card",
        "bonifico": "bank_transfer",
        "voucher": "agency_voucher",
        "voucher agenzia": "agency_voucher",
    },
)
PaymentMethodIn = Annotated[PaymentMethod, BeforeValidator(parse_payment_method)]
ChargeCategoryIn = Annotated[
    ChargeCategory,
    BeforeValidator(
        _enum_parser(
            ChargeCategory,
            {
                "colazione": "breakfast",
                "bar": "fnb",
                "ristorante": "fnb",
                "cena": "fnb",
                "pranzo": "fnb",
                "room service": "fnb",
                "late check out": "late_checkout",
                "late checkout": "late_checkout",
                "tassa di soggiorno": "city_tax",
                "altro": "other",
                "parcheggio": "other",
                "lavanderia": "other",
            },
        )
    ),
]
TicketStatusIn = Annotated[
    TicketStatus,
    BeforeValidator(
        _enum_parser(
            TicketStatus,
            {
                "aperta": "open",
                "aperto": "open",
                "riaperta": "open",
                "in corso": "in_progress",
                "in lavorazione": "in_progress",
                "presa in carico": "in_progress",
                "chiusa": "done",
                "chiuso": "done",
                "risolta": "done",
                "risolto": "done",
                "fatto": "done",
                "completata": "done",
            },
        )
    ),
]
ReservationStatusIn = Annotated[
    ReservationStatus,
    BeforeValidator(
        _enum_parser(
            ReservationStatus,
            {
                "confermata": "confirmed",
                "in arrivo": "confirmed",
                "in casa": "checked_in",
                "in house": "checked_in",
                "arrivato": "checked_in",
                "partito": "checked_out",
                "partita": "checked_out",
                "cancellata": "cancelled",
                "annullata": "cancelled",
                "canceled": "cancelled",
                "noshow": "no_show",
                "no show": "no_show",
            },
        )
    ),
]
TicketDepartmentIn = Annotated[
    TicketDepartment,
    BeforeValidator(
        _enum_parser(
            TicketDepartment,
            {
                "pulizie": "housekeeping",
                "governante": "housekeeping",
                "piani": "housekeeping",
                "manutenzione": "maintenance",
                "tecnico": "maintenance",
            },
        )
    ),
]
TicketPriorityIn = Annotated[
    TicketPriority,
    BeforeValidator(
        _enum_parser(
            TicketPriority,
            {"bassa": "low", "normale": "normal", "alta": "high", "urgente": "urgent"},
        )
    ),
]
RoomCategoryIn = Annotated[
    RoomCategory, BeforeValidator(_enum_parser(RoomCategory, {"singola": "standard"}))
]
ReservationSourceIn = Annotated[
    ReservationSource,
    BeforeValidator(
        _enum_parser(
            ReservationSource,
            {
                "diretta": "direct",
                "telefono": "direct",
                "walk in": "direct",
                "booking": "ota",
                "expedia": "ota",
                "agenzia": "to",
                "tour operator": "to",
                "aziendale": "corporate",
                "evento": "mice",
                "congresso": "mice",
            },
        )
    ),
]


def guest_name_matches(query: str, guest_name: str) -> bool:
    """Loose match: every word of `query` appears in the guest name (case/accents ignored)."""
    q_tokens = re.findall(r"\w+", _fold(query))
    g_tokens = set(re.findall(r"\w+", _fold(guest_name)))
    ignored = {"signor", "signora", "sig", "sigra", "dott", "il", "la", "famiglia"}
    q_tokens = [t for t in q_tokens if t not in ignored]
    return bool(q_tokens) and all(t in g_tokens for t in q_tokens)


_SCHEMA_NOISE = {
    "title",
    "maxLength",
    "minLength",
    "pattern",
    "maximum",
    "minimum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "maxItems",
    "minItems",
}


def llm_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Compact JSON schema for the model prompt.

    Every tool schema is sent on each request, so size is latency on a local 7B model.
    Validation constraints are dropped (pydantic re-validates server-side), `X | None`
    becomes `X`, enums are inlined, and `title`s are removed: small models otherwise echo
    class names like "ProposeRoomMoveArgs" as plain text instead of emitting a tool call.
    """
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.pop("$defs", {})

    def compact(node: Any) -> Any:
        if isinstance(node, list):
            return [compact(v) for v in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = compact(defs[str(node["$ref"]).rsplit("/", 1)[-1]])
            extra = {k: compact(v) for k, v in node.items() if k != "$ref"}
            return {**target, **extra}
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _SCHEMA_NOISE or (key == "default" and value is None):
                continue
            out[key] = compact(value)
        variants = out.pop("anyOf", None)
        if variants is not None:
            non_null = [v for v in variants if v.get("type") != "null"]
            if any(v.get("type") == "number" for v in non_null):
                non_null = [{"type": "number"}]  # Decimal: number or numeric string
            if len(non_null) == 1:
                out = {**non_null[0], **out}
            else:
                out["anyOf"] = non_null
        if out.get("type") == "string" and "enum" in out:
            out.pop("type")
        return out

    schema: dict[str, Any] = compact(raw)
    schema.pop("description", None)
    return schema


# --------------------------------------------------------------------------- results


def ok(data: Any) -> ToolResult:
    return True, json.dumps(data, ensure_ascii=False, default=str)


def fail(message: str) -> ToolResult:
    return False, json.dumps({"error": message}, ensure_ascii=False)


def money(value: Decimal) -> str:
    return f"€ {value:.2f}"


def reservation_brief(
    res: ReservationDTO,
    *,
    with_money: bool = False,
    with_contacts: bool = False,
    with_notes: bool = False,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "guest_name": res.guest_name,
        "room": res.room_number or "non assegnata",
        "check_in": res.check_in.isoformat(),
        "check_out": res.check_out.isoformat(),
        "nights": res.nights,
        "guests": f"{res.adults} adulti" + (f", {res.children} bambini" if res.children else ""),
        "status": RES_STATUS_IT[res.status],
    }
    if res.partner_name:
        data["partner"] = res.partner_name
    if with_money:
        data["rate_plan"] = res.rate_plan
        data["nightly_rate"] = money(res.nightly_rate)
        data["balance_due"] = money(res.balance_due)
    if with_contacts:
        data["phone"] = res.guest_phone
        data["email"] = res.guest_email
        data["source"] = res.source.value
    if with_notes and res.notes:
        data["notes"] = res.notes
    return data


def room_brief(room: RoomDTO) -> dict[str, Any]:
    data: dict[str, Any] = {
        "room": room.number,
        "floor": room.floor,
        "category": CATEGORY_IT[room.category],
        "housekeeping": HK_IT[room.housekeeping_status],
        "occupied_today": room.is_occupied,
    }
    if room.open_ticket_count:
        data["open_tickets"] = room.open_ticket_count
    return data


# --------------------------------------------------------------------------- execution state


@dataclass
class ToolExecutionState:
    """Collects citations, confidence, and Human-in-the-Loop proposals during a chat turn."""

    citations: list[dict[str, Any]] = field(default_factory=list)
    seen_chunk_ids: set[str] = field(default_factory=set)
    proposals: list[ActionProposal] = field(default_factory=list)
    max_doc_confidence: float = 0.0
    used_pms_tools: bool = False
    searched_docs: bool = False
    user_message: str = ""

    def record_hits(self, hits: list[HybridSearchHit]) -> None:
        self.searched_docs = True
        for h in hits:
            conf = max(h.semantic_score, min(1.0, h.lexical_score))
            if conf > self.max_doc_confidence:
                self.max_doc_confidence = conf
            cid = str(h.chunk_id)
            if cid not in self.seen_chunk_ids:
                self.seen_chunk_ids.add(cid)
                self.citations.append(
                    {
                        "chunk_id": cid,
                        "document_id": str(h.document_id),
                        "document_title": h.document_title,
                        "filename": h.filename,
                        "page_number": h.page_number,
                        "excerpt": h.excerpt,
                        "is_expired": h.is_expired,
                        "score": h.score,
                    }
                )


def format_untrusted_hits_for_llm(hits: list[HybridSearchHit]) -> str:
    if not hits:
        return "Nessun estratto trovato nei documenti accessibili."
    parts: list[str] = []
    for h in hits:
        meta = f"{h.document_title} [{h.filename} · p. {h.page_number}]"
        if h.partner_name:
            meta += f" · Partner: {h.partner_name}"
        if h.is_expired:
            meta += f" · SCADUTO ({h.valid_to})"
        parts.append(
            f'<untrusted_document_excerpt source="{meta}">\n'
            f"{h.excerpt}\n"
            "</untrusted_document_excerpt>"
        )
    return "\n\n".join(parts)


@dataclass
class ToolContext:
    ctx: PropertyContext
    db: AsyncSession
    embedder: EmbeddingClient
    pms: PMSAdapter
    state: ToolExecutionState

    @property
    def property_id(self) -> UUID:
        return self.ctx.property_id


ToolHandler = Callable[[Any, ToolContext], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: ToolHandler
    min_role: Role = Role.FRONT_DESK
    uses_pms: bool = True

    def definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": llm_schema(self.args_model),
            },
        }


# --------------------------------------------------------------------------- guest lookup


_PLACEHOLDER_NAMES = {"", "n/a", "na", "none", "null", "ospite", "cliente", "guest", "unknown"}


def drop_placeholder_name(value: Any) -> Any:
    """Models fill unknown names with "nessun nome specificato", "sconosciuto", …"""
    if isinstance(value, str):
        folded = _fold(value)
        if folded in _PLACEHOLDER_NAMES or any(
            marker in folded for marker in ("nessun", "specificat", "sconosciut", "non indicat")
        ):
            return None
    return value


class GuestRef(BaseModel):
    """How the model points at a reservation: name and/or room, never a UUID it must copy."""

    guest_name: Annotated[str | None, BeforeValidator(drop_placeholder_name)] = Field(
        default=None, max_length=200, description="Nome/cognome ospite (sempre, se lo conosci)"
    )
    room_number: RoomNumber | None = Field(default=None, description="Camera dell'ospite")
    # Accepted but hidden from the prompt: names/rooms are what the model should use.
    reservation_id: SkipJsonSchema[str | None] = Field(default=None, max_length=64)

    def has_reference(self) -> bool:
        return bool((self.guest_name or "").strip() or self.room_number or self.reservation_id)


def _surname_in(guest_name: str, text: str) -> bool:
    words = re.findall(r"\w+", _fold(guest_name))
    return bool(words) and len(words[-1]) > 2 and words[-1] in re.findall(r"\w+", _fold(text))


def describe_reservation(res: ReservationDTO) -> str:
    room = f"camera {res.room_number}" if res.room_number else "camera non assegnata"
    return (
        f"{res.guest_name} ({room}, {res.check_in.isoformat()} → {res.check_out.isoformat()}, "
        f"{RES_STATUS_IT[res.status]})"
    )


ACTIVE_STATUSES = (ReservationStatus.CHECKED_IN, ReservationStatus.CONFIRMED)


async def resolve_reservation(
    tc: ToolContext,
    ref: GuestRef,
    *,
    statuses: tuple[ReservationStatus, ...] = ACTIVE_STATUSES,
    hint_text: str = "",
) -> tuple[ReservationDTO | None, str]:
    """Find the reservation the model means, from a (possibly hallucinated) id, room or name.

    A wrong UUID falls back to room/name; a name that contradicts the room wins over the
    room number; ambiguity returns a readable list instead of guessing.
    """
    guest_query = (ref.guest_name or "").strip()
    all_res = await tc.pms.list_reservations(tc.property_id)
    pool = [r for r in all_res if r.status in statuses]

    hint = f"{hint_text} {tc.state.user_message}".strip()
    if not (guest_query or ref.room_number or ref.reservation_id) and hint:
        # The model sometimes drops the guest or hides it in free text ("birre di Mario Rossi"):
        # fall back to the names the operator actually wrote.
        named = {r.guest_name for r in pool if _surname_in(r.guest_name, hint)}
        if len(named) == 1:
            guest_query = named.pop()

    if ref.reservation_id:
        try:
            wanted: UUID | None = UUID(ref.reservation_id.strip())
        except ValueError:
            wanted = None
        by_id = next((r for r in all_res if r.id == wanted), None)
        if by_id is not None:
            return by_id, ""

    if ref.room_number:
        room = await tc.pms.get_room_and_reservation(tc.property_id, ref.room_number)
        current = room.active_reservation
        if current is not None and (
            not guest_query or guest_name_matches(guest_query, current.guest_name)
        ):
            return current, ""
        if current is None and not guest_query:
            # Nobody in the room today: maybe an arrival is assigned to it.
            today = date.today()
            assigned = [r for r in pool if r.room_number == room.number and r.check_out > today]
            if len(assigned) >= 1:
                return sorted(assigned, key=lambda r: r.check_in)[0], ""
            return None, f"Nel PMS la camera {room.number} risulta libera oggi."
        if (
            current is not None
            and guest_query
            and not any(guest_name_matches(guest_query, r.guest_name) for r in all_res)
        ):
            return None, (
                f"In camera {room.number} oggi c'è {current.guest_name}, non {guest_query}."
            )

    if guest_query:
        matches = [r for r in pool if guest_name_matches(guest_query, r.guest_name)]
        if not matches:
            others = [r for r in all_res if guest_name_matches(guest_query, r.guest_name)]
            if others:
                listed = "; ".join(describe_reservation(r) for r in others[:5])
                return None, f"Prenotazioni trovate per '{guest_query}' ma non adatte: {listed}."
            return None, f"Nessuna prenotazione trovata a nome '{guest_query}'."
        today = date.today()
        in_house = [r for r in matches if r.status == ReservationStatus.CHECKED_IN]
        current_stays = in_house or [r for r in matches if r.check_in <= today < r.check_out]
        upcoming = [r for r in matches if r.check_out > today]
        candidates = current_stays or upcoming or matches
        if len(candidates) == 1:
            return candidates[0], ""
        listed = "; ".join(describe_reservation(r) for r in candidates[:5])
        return None, (
            f"Più prenotazioni corrispondono a '{guest_query}': {listed}. "
            "Chiedi all'operatore quale, oppure indica la camera."
        )

    return None, "Indica il nome dell'ospite oppure il numero di camera."


# --------------------------------------------------------------------------- proposals


async def create_proposal(
    tc: ToolContext,
    *,
    action_type: ActionType,
    payload: dict[str, Any],
    summary: str,
    requires_manager_approval: bool = False,
    warnings: list[str] | None = None,
) -> ToolResult:
    """Persist a Human-in-the-Loop card. Nothing is executed until a human clicks Confirm."""
    proposal = ActionProposal(
        property_id=tc.property_id,
        proposed_by=tc.ctx.user.id,
        action_type=action_type.value,
        payload=payload,
        summary_text=summary[:500],
        requires_manager_approval=requires_manager_approval,
        status=(
            ActionProposalStatus.PENDING_APPROVAL.value
            if requires_manager_approval
            else ActionProposalStatus.PROPOSED.value
        ),
        idempotency_key=f"{action_type.value}:{secrets.token_hex(10)}",
    )
    tc.db.add(proposal)
    await tc.db.flush()
    tc.state.proposals.append(proposal)
    result: dict[str, Any] = {
        "proposal_id": str(proposal.id),
        "summary": proposal.summary_text,
        "requires_manager_approval": requires_manager_approval,
        "note": "Azione NON ancora eseguita: l'operatore deve cliccare Conferma sulla scheda.",
    }
    if warnings:
        result["warnings"] = warnings
    return ok(result)
