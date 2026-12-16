from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import DocumentCategory, TicketDepartment

ShiftKey = Literal["morning", "afternoon", "night"]


class ShiftVolumeItem(BaseModel):
    shift: ShiftKey
    label: str
    questions: int
    unanswered: int
    actions_proposed: int


class DepartmentVolumeItem(BaseModel):
    department: str
    questions: int
    unanswered: int


class SopGapItem(BaseModel):
    """Anonymized unanswered question for training/SOP gap discovery (Art. 4 / GDPR safe)."""

    question: str
    department: str
    shift: ShiftKey
    asked_at: datetime


class ActionSummary(BaseModel):
    total: int
    executed: int
    rejected: int
    pending_approval: int
    escalation_count: int
    escalation_rate: float


class TicketDepartmentCount(BaseModel):
    department: TicketDepartment
    open_count: int
    in_progress_count: int
    done_count: int


class ContractAlertItem(BaseModel):
    document_id: UUID
    title: str
    partner_name: str | None
    category: DocumentCategory
    valid_to: date
    days_remaining: int
    is_expired: bool


class AnalyticsOverviewResponse(BaseModel):
    period_days: int
    total_questions: int
    unanswered_questions: int
    shift_volumes: list[ShiftVolumeItem]
    department_volumes: list[DepartmentVolumeItem]
    sop_gaps: list[SopGapItem]
    action_summary: ActionSummary
    ticket_summary: list[TicketDepartmentCount]
    contract_alerts: list[ContractAlertItem]


class AuditEventItem(BaseModel):
    id: UUID
    event_type: str
    target_type: str
    target_id: str
    actor_email: str | None
    actor_name: str | None
    metadata: dict[str, Any]
    created_at: datetime


class AuditLogResponse(BaseModel):
    items: list[AuditEventItem]
    total: int
    limit: int
    offset: int
