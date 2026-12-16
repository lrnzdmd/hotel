from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.copilot import ActionProposal, ChatMessage
from app.models.document import Document
from app.models.enums import (
    ActionProposalStatus,
    ChatRole,
    DocumentCategory,
    TicketDepartment,
    TicketStatus,
)
from app.models.pms import ServiceTicket
from app.models.property import Property
from app.models.user import utcnow
from app.schemas.management import (
    ActionSummary,
    AnalyticsOverviewResponse,
    ContractAlertItem,
    DepartmentVolumeItem,
    ShiftKey,
    ShiftVolumeItem,
    SopGapItem,
    TicketDepartmentCount,
)

SHIFT_ORDER: tuple[tuple[ShiftKey, str], ...] = (
    ("morning", "Mattina (06–14)"),
    ("afternoon", "Pomeriggio (14–22)"),
    ("night", "Notte (22–06)"),
)


def classify_shift(dt: datetime, tz_name: str) -> ShiftKey:
    """Map a UTC timestamp to the hotel's local operational shift."""
    aware_utc = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    local_hour = aware_utc.astimezone(tz).hour
    if 6 <= local_hour < 14:
        return "morning"
    if 14 <= local_hour < 22:
        return "afternoon"
    return "night"


async def get_property_analytics_overview(
    db: AsyncSession,
    *,
    hotel_property: Property,
    days: int = 30,
    today: date | None = None,
) -> AnalyticsOverviewResponse:
    """Compute Art. 4 / GDPR compliant aggregated operational & training insights.

    Strictly aggregated by property, shift, and department — never exposes per-employee scores.
    """
    property_id = hotel_property.id
    tz_name = hotel_property.timezone or "Europe/Rome"
    cutoff = utcnow() - timedelta(days=days)
    as_of = today or date.today()

    # 1. Chat messages (ordered by session + created_at so we can pair unanswered assistant
    # replies with the immediately preceding user question without exposing any user identity).
    msg_stmt = (
        select(ChatMessage)
        .where(
            ChatMessage.property_id == property_id,
            ChatMessage.created_at >= cutoff,
        )
        .order_by(ChatMessage.session_id.asc(), ChatMessage.created_at.asc())
    )
    messages = (await db.execute(msg_stmt)).scalars().all()

    shift_questions: dict[ShiftKey, int] = defaultdict(int)
    shift_unanswered: dict[ShiftKey, int] = defaultdict(int)
    dept_questions: dict[str, int] = defaultdict(int)
    dept_unanswered: dict[str, int] = defaultdict(int)
    sop_gaps: list[SopGapItem] = []

    total_questions = 0
    unanswered_questions = 0
    last_user_by_session: dict[object, ChatMessage] = {}

    for msg in messages:
        if msg.role == ChatRole.USER.value:
            last_user_by_session[msg.session_id] = msg
            continue

        if msg.role != ChatRole.ASSISTANT.value:
            continue

        total_questions += 1
        shift = classify_shift(msg.created_at, tz_name)
        dept = (msg.department or "front_desk").strip() or "front_desk"

        shift_questions[shift] += 1
        dept_questions[dept] += 1

        if msg.unanswered:
            unanswered_questions += 1
            shift_unanswered[shift] += 1
            dept_unanswered[dept] += 1

            prev_user = last_user_by_session.get(msg.session_id)
            if prev_user is not None and prev_user.content.strip():
                sop_gaps.append(
                    SopGapItem(
                        question=prev_user.content.strip(),
                        department=dept,
                        shift=shift,
                        asked_at=msg.created_at,
                    )
                )

    sop_gaps.sort(key=lambda item: item.asked_at, reverse=True)
    sop_gaps = sop_gaps[:15]

    # 2. Action proposals (volume by shift + execution/escalation summary)
    action_stmt = select(ActionProposal).where(
        ActionProposal.property_id == property_id,
        ActionProposal.created_at >= cutoff,
    )
    proposals = (await db.execute(action_stmt)).scalars().all()

    shift_actions: dict[ShiftKey, int] = defaultdict(int)
    executed = 0
    rejected = 0
    pending_approval = 0
    escalation_count = 0

    for prop in proposals:
        shift = classify_shift(prop.created_at, tz_name)
        shift_actions[shift] += 1
        if prop.requires_manager_approval:
            escalation_count += 1
        if prop.status == ActionProposalStatus.EXECUTED.value:
            executed += 1
        elif prop.status == ActionProposalStatus.REJECTED.value:
            rejected += 1
        elif prop.status == ActionProposalStatus.PENDING_APPROVAL.value:
            pending_approval += 1

    total_actions = len(proposals)
    escalation_rate = round(escalation_count / total_actions, 4) if total_actions > 0 else 0.0

    shift_volumes = [
        ShiftVolumeItem(
            shift=key,
            label=label,
            questions=shift_questions[key],
            unanswered=shift_unanswered[key],
            actions_proposed=shift_actions[key],
        )
        for key, label in SHIFT_ORDER
    ]

    department_volumes = [
        DepartmentVolumeItem(
            department=dept,
            questions=count,
            unanswered=dept_unanswered[dept],
        )
        for dept, count in sorted(
            dept_questions.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    # 3. Service tickets by department
    ticket_stmt = select(ServiceTicket).where(
        ServiceTicket.property_id == property_id,
        ServiceTicket.created_at >= cutoff,
    )
    tickets = (await db.execute(ticket_stmt)).scalars().all()

    ticket_counts: dict[TicketDepartment, dict[str, int]] = {
        TicketDepartment.HOUSEKEEPING: {"open": 0, "in_progress": 0, "done": 0},
        TicketDepartment.MAINTENANCE: {"open": 0, "in_progress": 0, "done": 0},
    }
    for t in tickets:
        dept_enum = TicketDepartment(t.department)
        if t.status == TicketStatus.OPEN.value:
            ticket_counts[dept_enum]["open"] += 1
        elif t.status == TicketStatus.IN_PROGRESS.value:
            ticket_counts[dept_enum]["in_progress"] += 1
        elif t.status == TicketStatus.DONE.value:
            ticket_counts[dept_enum]["done"] += 1

    ticket_summary = [
        TicketDepartmentCount(
            department=dept_enum,
            open_count=counts["open"],
            in_progress_count=counts["in_progress"],
            done_count=counts["done"],
        )
        for dept_enum, counts in ticket_counts.items()
    ]

    # 4. Expiring or expired documents/contracts within 30 days
    alert_horizon = as_of + timedelta(days=30)
    doc_stmt = (
        select(Document)
        .where(
            Document.property_id == property_id,
            Document.archived_at.is_(None),
            Document.valid_to.is_not(None),
            Document.valid_to <= alert_horizon,
        )
        .order_by(Document.valid_to.asc())
    )
    expiring_docs = (await db.execute(doc_stmt)).scalars().all()

    contract_alerts: list[ContractAlertItem] = []
    for doc in expiring_docs:
        if doc.valid_to is None:
            continue
        days_remaining = (doc.valid_to - as_of).days
        contract_alerts.append(
            ContractAlertItem(
                document_id=doc.id,
                title=doc.title,
                partner_name=doc.partner_name,
                category=DocumentCategory(doc.category),
                valid_to=doc.valid_to,
                days_remaining=days_remaining,
                is_expired=days_remaining < 0,
            )
        )

    return AnalyticsOverviewResponse(
        period_days=days,
        total_questions=total_questions,
        unanswered_questions=unanswered_questions,
        shift_volumes=shift_volumes,
        department_volumes=department_volumes,
        sop_gaps=sop_gaps,
        action_summary=ActionSummary(
            total=total_actions,
            executed=executed,
            rejected=rejected,
            pending_approval=pending_approval,
            escalation_count=escalation_count,
            escalation_rate=escalation_rate,
        ),
        ticket_summary=ticket_summary,
        contract_alerts=contract_alerts,
    )
