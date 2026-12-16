from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.copilot import ActionProposal, AuditEvent, ChatMessage, ChatSession
from app.models.document import Document
from app.models.enums import (
    ActionProposalStatus,
    ActionType,
    ChatMode,
    ChatRole,
    DocumentCategory,
    DocumentStatus,
    HousekeepingStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.pms import Room, ServiceTicket
from app.models.property import Property
from tests.conftest import create_user_with_membership, login_client


async def test_management_analytics_art4_compliance_audit_and_isolation(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora = Property(
        name="Grand Hotel Aurora",
        code="AURORA",
        star_rating=5,
        timezone="Europe/Rome",
    )
    sole = Property(name="Boutique Villa Sole", code="SOLE", star_rating=4)
    db_session.add_all([aurora, sole])
    await db_session.flush()

    mgr_aurora = await create_user_with_membership(
        db_session,
        email="mgr@aurora.it",
        full_name="Elena Conti",
        memberships=[(aurora, Role.MANAGER, "management")],
    )
    bo_aurora = await create_user_with_membership(
        db_session,
        email="bo@aurora.it",
        full_name="Paolo Riva",
        memberships=[(aurora, Role.BACK_OFFICE, "booking")],
    )
    desk_aurora = await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    mgr_sole = await create_user_with_membership(
        db_session,
        email="mgr@sole.it",
        full_name="Sofia Neri",
        memberships=[(sole, Role.MANAGER, "management")],
    )

    r203 = Room(
        property_id=aurora.id,
        number="203",
        floor=2,
        category=RoomCategory.STANDARD.value,
        housekeeping_status=HousekeepingStatus.CLEAN.value,
        base_rate=Decimal("180.00"),
    )
    db_session.add(r203)
    await db_session.flush()

    # Chat sessions & messages (1 answered morning front_desk, 1 unanswered night night_audit)
    now = datetime.now(UTC)
    morning_dt = now.replace(hour=9, minute=0, second=0, microsecond=0)
    if morning_dt > now:
        morning_dt -= timedelta(days=1)
    night_dt = now.replace(hour=1, minute=30, second=0, microsecond=0)
    if night_dt > now:
        night_dt -= timedelta(days=1)

    sess_fd = ChatSession(
        property_id=aurora.id,
        user_id=desk_aurora.id,
        mode=ChatMode.SOP.value,
        created_at=morning_dt,
    )
    sess_na = ChatSession(
        property_id=aurora.id,
        user_id=bo_aurora.id,
        mode=ChatMode.ASSISTANT.value,
        created_at=night_dt,
    )
    db_session.add_all([sess_fd, sess_na])
    await db_session.flush()

    db_session.add_all(
        [
            ChatMessage(
                session_id=sess_fd.id,
                property_id=aurora.id,
                role=ChatRole.USER.value,
                department="front_desk",
                content="Come gestisco la tassa di soggiorno?",
                citations=[],
                created_at=morning_dt,
            ),
            ChatMessage(
                session_id=sess_fd.id,
                property_id=aurora.id,
                role=ChatRole.ASSISTANT.value,
                department="front_desk",
                content="7 EUR a notte, esenti under 14.",
                citations=[],
                unanswered=False,
                created_at=morning_dt + timedelta(seconds=2),
            ),
            ChatMessage(
                session_id=sess_na.id,
                property_id=aurora.id,
                role=ChatRole.USER.value,
                department="night_audit",
                content="Procedura chiusura POS NEXI emergenza offline?",
                citations=[],
                created_at=night_dt,
            ),
            ChatMessage(
                session_id=sess_na.id,
                property_id=aurora.id,
                role=ChatRole.ASSISTANT.value,
                department="night_audit",
                content="Non ho trovato riferimenti nei documenti attivi.",
                citations=[],
                unanswered=True,
                created_at=night_dt + timedelta(seconds=2),
            ),
        ]
    )

    # Action proposals (1 executed, 1 pending upgrade escalation, 1 rejected)
    db_session.add_all(
        [
            ActionProposal(
                property_id=aurora.id,
                proposed_by=desk_aurora.id,
                action_type=ActionType.MOVE_GUEST_ROOM.value,
                payload={"from_room": "203", "target_room": "305"},
                summary_text="Sposta ospite 203 -> 305",
                requires_manager_approval=False,
                status=ActionProposalStatus.EXECUTED.value,
                idempotency_key="k1",
                created_at=morning_dt,
            ),
            ActionProposal(
                property_id=aurora.id,
                proposed_by=desk_aurora.id,
                action_type=ActionType.REQUEST_UPGRADE_APPROVAL.value,
                payload={"from_room": "203", "target_room": "401"},
                summary_text="Upgrade Suite 401",
                requires_manager_approval=True,
                status=ActionProposalStatus.PENDING_APPROVAL.value,
                idempotency_key="k2",
                created_at=morning_dt,
            ),
            ActionProposal(
                property_id=aurora.id,
                proposed_by=desk_aurora.id,
                action_type=ActionType.CREATE_TICKET.value,
                payload={"room_number": "203"},
                summary_text="Ticket prova",
                requires_manager_approval=False,
                status=ActionProposalStatus.REJECTED.value,
                idempotency_key="k3",
                created_at=night_dt,
            ),
        ]
    )

    # Service tickets
    db_session.add_all(
        [
            ServiceTicket(
                property_id=aurora.id,
                room_id=r203.id,
                department=TicketDepartment.HOUSEKEEPING.value,
                priority=TicketPriority.NORMAL.value,
                summary="Riassetto 203",
                status=TicketStatus.OPEN.value,
            ),
            ServiceTicket(
                property_id=aurora.id,
                room_id=r203.id,
                department=TicketDepartment.MAINTENANCE.value,
                priority=TicketPriority.HIGH.value,
                summary="Controllo split AC",
                status=TicketStatus.DONE.value,
            ),
        ]
    )

    # Documents: 1 expired, 1 expiring in 10 days, 1 valid in 200 days
    today = date.today()
    db_session.add_all(
        [
            Document(
                property_id=aurora.id,
                title="Alpitour 2024 Scaduto",
                filename="alpitour_2024.pdf",
                content_type="application/pdf",
                sha256="a" * 64,
                storage_path=f"{aurora.id}/exp.pdf",
                category=DocumentCategory.CONTRACT_TO.value,
                min_role=Role.BACK_OFFICE.value,
                department="booking",
                partner_name="Alpitour",
                valid_to=today - timedelta(days=5),
                status=DocumentStatus.READY.value,
            ),
            Document(
                property_id=aurora.id,
                title="Accordo LindoTech",
                filename="lindotech.pdf",
                content_type="application/pdf",
                sha256="b" * 64,
                storage_path=f"{aurora.id}/soon.pdf",
                category=DocumentCategory.SUPPLIER.value,
                min_role=Role.MANAGER.value,
                department="management",
                partner_name="LindoTech Srl",
                valid_to=today + timedelta(days=10),
                status=DocumentStatus.READY.value,
            ),
            Document(
                property_id=aurora.id,
                title="Acme Corp 2026",
                filename="acme_2026.pdf",
                content_type="application/pdf",
                sha256="c" * 64,
                storage_path=f"{aurora.id}/far.pdf",
                category=DocumentCategory.CONTRACT_CORPORATE.value,
                min_role=Role.BACK_OFFICE.value,
                department="sales",
                partner_name="Acme Corp",
                valid_to=today + timedelta(days=200),
                status=DocumentStatus.READY.value,
            ),
        ]
    )

    # Audit events on Aurora (3) and Villa Sole (1)
    db_session.add_all(
        [
            AuditEvent(
                property_id=aurora.id,
                actor_id=desk_aurora.id,
                event_type="action.move_guest_room.confirmed",
                target_type="action_proposal",
                target_id="prop-1",
                event_metadata={"summary": "203 -> 305"},
                created_at=now - timedelta(minutes=30),
            ),
            AuditEvent(
                property_id=aurora.id,
                actor_id=bo_aurora.id,
                event_type="document.restricted.accessed",
                target_type="document",
                target_id="doc-1",
                event_metadata={"title": "Alpitour 2026"},
                created_at=now - timedelta(minutes=20),
            ),
            AuditEvent(
                property_id=aurora.id,
                actor_id=mgr_aurora.id,
                event_type="action.create_ticket.rejected",
                target_type="action_proposal",
                target_id="prop-3",
                event_metadata={"summary": "Ticket prova"},
                created_at=now - timedelta(minutes=10),
            ),
            AuditEvent(
                property_id=sole.id,
                actor_id=mgr_sole.id,
                event_type="action.move_guest_room.confirmed",
                target_type="action_proposal",
                target_id="sole-prop",
                event_metadata={"summary": "Villa Sole only"},
                created_at=now,
            ),
        ]
    )
    await db_session.commit()

    async with (
        make_client() as mgr_c,
        make_client() as bo_c,
        make_client() as desk_c,
        make_client() as sole_c,
    ):
        await login_client(mgr_c, email="mgr@aurora.it")
        await login_client(bo_c, email="bo@aurora.it")
        await login_client(desk_c, email="desk@aurora.it")
        await login_client(sole_c, email="mgr@sole.it")

        # 1. Non-managers on Aurora get 403
        for client_obj in (desk_c, bo_c):
            assert (
                await client_obj.get(f"/api/properties/{aurora.id}/analytics/overview/")
            ).status_code == 403
            assert (await client_obj.get(f"/api/properties/{aurora.id}/audit/")).status_code == 403

        # 2. Cross-property manager gets 404 (never 403)
        assert (
            await sole_c.get(f"/api/properties/{aurora.id}/analytics/overview/")
        ).status_code == 404
        assert (await sole_c.get(f"/api/properties/{aurora.id}/audit/")).status_code == 404

        # 3. Aurora Manager receives aggregated analytics with zero per-employee rankings
        overview_resp = await mgr_c.get(f"/api/properties/{aurora.id}/analytics/overview/")
        assert overview_resp.status_code == 200
        overview = overview_resp.json()

        assert overview["total_questions"] == 2
        assert overview["unanswered_questions"] == 1
        assert len(overview["shift_volumes"]) == 3

        assert len(overview["sop_gaps"]) == 1
        gap = overview["sop_gaps"][0]
        assert gap["question"] == "Procedura chiusura POS NEXI emergenza offline?"
        assert gap["department"] == "night_audit"
        # Art. 4 Statuto dei Lavoratori & GDPR: no employee identifiers in analytics payload
        serialized_overview = str(overview)
        assert "desk@aurora.it" not in serialized_overview
        assert "Giulia Rossi" not in serialized_overview
        assert "Paolo Riva" not in serialized_overview

        assert overview["action_summary"] == {
            "total": 3,
            "executed": 1,
            "rejected": 1,
            "pending_approval": 1,
            "escalation_count": 1,
            "escalation_rate": 0.3333,
        }

        hk_summary = next(
            t for t in overview["ticket_summary"] if t["department"] == "housekeeping"
        )
        assert hk_summary["open_count"] == 1
        maint_summary = next(
            t for t in overview["ticket_summary"] if t["department"] == "maintenance"
        )
        assert maint_summary["done_count"] == 1

        # Contract alerts include only expired + expiring within 30 days (not Acme +200d)
        alert_titles = [a["title"] for a in overview["contract_alerts"]]
        assert alert_titles == ["Alpitour 2024 Scaduto", "Accordo LindoTech"]
        assert overview["contract_alerts"][0]["is_expired"] is True
        assert overview["contract_alerts"][1]["is_expired"] is False

        # 4. Paginated & filterable Audit Log (isolated to Aurora)
        page1 = (
            await mgr_c.get(
                f"/api/properties/{aurora.id}/audit/",
                params={"limit": 2, "offset": 0},
            )
        ).json()
        assert page1["total"] == 3
        assert len(page1["items"]) == 2
        assert page1["items"][0]["event_type"] == "action.create_ticket.rejected"

        filtered = (
            await mgr_c.get(
                f"/api/properties/{aurora.id}/audit/",
                params={"event_type": "document.restricted.accessed"},
            )
        ).json()
        assert filtered["total"] == 1
        assert filtered["items"][0]["actor_email"] == "bo@aurora.it"
