from collections.abc import Callable
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext, require_property_role
from app.models.enums import Role, allowed_min_roles
from app.models.property import Membership, Property
from tests.conftest import create_user_with_membership, login_client


async def _seed_two_properties(db: AsyncSession) -> tuple[Property, Property]:
    aurora = Property(name="Grand Hotel Aurora", code="AURORA", star_rating=5)
    sole = Property(name="Boutique Villa Sole", code="SOLE", star_rating=4)
    db.add_all([aurora, sole])
    await db.commit()
    await db.refresh(aurora)
    await db.refresh(sole)
    return aurora, sole


async def test_cross_property_isolation_always_returns_404_never_403(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, sole = await _seed_two_properties(db_session)

    await create_user_with_membership(
        db_session,
        email="mgr.aurora@hotel.it",
        full_name="Elena Conti",
        memberships=[(aurora, Role.MANAGER, "management")],
    )
    await create_user_with_membership(
        db_session,
        email="desk.aurora@hotel.it",
        full_name="Luca Verdi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    sole_manager = await create_user_with_membership(
        db_session,
        email="mgr.sole@hotel.it",
        full_name="Sofia Neri",
        memberships=[(sole, Role.MANAGER, "management")],
    )

    sole_membership = (
        await db_session.execute(
            select(Membership).where(
                Membership.user_id == sole_manager.id,
                Membership.property_id == sole.id,
            )
        )
    ).scalar_one()

    async with make_client() as mgr_client, make_client() as desk_client:
        mgr_csrf = await login_client(mgr_client, email="mgr.aurora@hotel.it")
        desk_csrf = await login_client(desk_client, email="desk.aurora@hotel.it")

        # 1. Listing properties only returns Aurora (never Villa Sole)
        list_resp = await mgr_client.get("/api/properties/")
        assert list_resp.status_code == 200
        assert [p["code"] for p in list_resp.json()] == ["AURORA"]

        # 2. Manager of Aurora accessing Villa Sole -> 404 (NEVER 403)
        assert (await mgr_client.get(f"/api/properties/{sole.id}")).status_code == 404
        assert (await mgr_client.get(f"/api/properties/{sole.id}/members/")).status_code == 404
        assert (
            await mgr_client.post(
                f"/api/properties/{sole.id}/members/",
                json={
                    "email": "intruder@hotel.it",
                    "full_name": "Intruder",
                    "password": "LongEnoughPassword123!",
                    "role": "front_desk",
                    "department": "front_desk",
                },
                headers={"X-CSRF-Token": mgr_csrf},
            )
        ).status_code == 404

        # 3. Manager of Aurora targeting Villa Sole's membership ID via Aurora URL -> 404
        assert (
            await mgr_client.patch(
                f"/api/properties/{aurora.id}/members/{sole_membership.id}",
                json={"role": "front_desk"},
                headers={"X-CSRF-Token": mgr_csrf},
            )
        ).status_code == 404
        assert (
            await mgr_client.delete(
                f"/api/properties/{aurora.id}/members/{sole_membership.id}",
                headers={"X-CSRF-Token": mgr_csrf},
            )
        ).status_code == 404

        # 4. Front desk of Aurora accessing Villa Sole -> 404 (indistinguishable from nonexistent)
        random_id = uuid4()
        assert (await desk_client.get(f"/api/properties/{sole.id}")).status_code == 404
        assert (await desk_client.get(f"/api/properties/{random_id}")).status_code == 404
        assert (await desk_client.get(f"/api/properties/{sole.id}/members/")).status_code == 404
        assert (
            await desk_client.post(
                f"/api/properties/{sole.id}/members/",
                json={
                    "email": "intruder2@hotel.it",
                    "full_name": "Intruder Two",
                    "password": "LongEnoughPassword123!",
                    "role": "front_desk",
                    "department": "front_desk",
                },
                headers={"X-CSRF-Token": desk_csrf},
            )
        ).status_code == 404


async def test_cross_role_permissions_within_same_property(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, _ = await _seed_two_properties(db_session)

    await create_user_with_membership(
        db_session,
        email="mgr@aurora.it",
        full_name="Elena Conti",
        memberships=[(aurora, Role.MANAGER, "management")],
    )
    await create_user_with_membership(
        db_session,
        email="backoffice@aurora.it",
        full_name="Paolo Riva",
        memberships=[(aurora, Role.BACK_OFFICE, "booking")],
    )
    await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )

    async with (
        make_client() as desk_client,
        make_client() as bo_client,
        make_client() as mgr_client,
    ):
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")
        bo_csrf = await login_client(bo_client, email="backoffice@aurora.it")
        mgr_csrf = await login_client(mgr_client, email="mgr@aurora.it")

        # Front desk and Back office can read their own property
        assert (await desk_client.get(f"/api/properties/{aurora.id}")).status_code == 200
        assert (await bo_client.get(f"/api/properties/{aurora.id}")).status_code == 200

        # Neither Front desk nor Back office can manage staff or create properties -> 403
        for client_obj, csrf in [(desk_client, desk_csrf), (bo_client, bo_csrf)]:
            assert (
                await client_obj.get(f"/api/properties/{aurora.id}/members/")
            ).status_code == 403
            assert (
                await client_obj.post(
                    f"/api/properties/{aurora.id}/members/",
                    json={
                        "email": "new@aurora.it",
                        "full_name": "New Staff",
                        "password": "LongEnoughPassword123!",
                        "role": "front_desk",
                        "department": "front_desk",
                    },
                    headers={"X-CSRF-Token": csrf},
                )
            ).status_code == 403
            assert (
                await client_obj.post(
                    "/api/properties/",
                    json={"name": "Rogue Hotel", "code": "ROGUE"},
                    headers={"X-CSRF-Token": csrf},
                )
            ).status_code == 403

        # Manager CAN list, add, update, and remove staff, and create new properties
        members_resp = await mgr_client.get(f"/api/properties/{aurora.id}/members/")
        assert members_resp.status_code == 200
        assert len(members_resp.json()) == 3

        added_resp = await mgr_client.post(
            f"/api/properties/{aurora.id}/members/",
            json={
                "email": "night@aurora.it",
                "full_name": "Matteo Notti",
                "password": "NightAuditPass123!",
                "role": "front_desk",
                "department": "night_audit",
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert added_resp.status_code == 201
        added_id = added_resp.json()["id"]

        # Promote added member to back_office
        patched = await mgr_client.patch(
            f"/api/properties/{aurora.id}/members/{added_id}",
            json={"role": "back_office", "department": "sales"},
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert patched.status_code == 200
        assert patched.json()["role"] == "back_office"
        assert patched.json()["department"] == "sales"

        # Manager cannot demote/remove the last manager of the property
        mgr_member = next(m for m in members_resp.json() if m["email"] == "mgr@aurora.it")
        demote_last = await mgr_client.patch(
            f"/api/properties/{aurora.id}/members/{mgr_member['id']}",
            json={"role": "front_desk"},
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert demote_last.status_code == 400

        remove_last = await mgr_client.delete(
            f"/api/properties/{aurora.id}/members/{mgr_member['id']}",
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert remove_last.status_code == 400

        # Remove non-manager succeeds
        deleted = await mgr_client.delete(
            f"/api/properties/{aurora.id}/members/{added_id}",
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert deleted.status_code == 204

        # Manager creates a second property and automatically gets manager membership
        created_prop = await mgr_client.post(
            "/api/properties/",
            json={"name": "Aurora Mountain Chalet", "code": "aurora_mt", "star_rating": 5},
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert created_prop.status_code == 201
        assert created_prop.json()["code"] == "AURORA_MT"
        assert created_prop.json()["role"] == "manager"


async def test_multi_property_staff_has_distinct_roles_per_property(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    aurora, sole = await _seed_two_properties(db_session)
    await create_user_with_membership(
        db_session,
        email="multi@group.it",
        full_name="Chiara Ferri",
        memberships=[
            (aurora, Role.FRONT_DESK, "front_desk"),
            (sole, Role.MANAGER, "management"),
        ],
    )

    await login_client(client, email="multi@group.it")

    # Can manage Villa Sole (where they are manager), but NOT Aurora (where they are front_desk)
    assert (await client.get(f"/api/properties/{sole.id}/members/")).status_code == 200
    assert (await client.get(f"/api/properties/{aurora.id}/members/")).status_code == 403


async def test_hidden_role_guard_returns_404_for_cross_role(
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    """Verify hide_as_not_found=True returns 404 for both cross-property and cross-role."""
    aurora, _ = await _seed_two_properties(db_session)
    await create_user_with_membership(
        db_session,
        email="desk.hidden@aurora.it",
        full_name="Front Desk",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    await create_user_with_membership(
        db_session,
        email="bo.hidden@aurora.it",
        full_name="Back Office",
        memberships=[(aurora, Role.BACK_OFFICE, "booking")],
    )

    @app.get("/api/_test/properties/{property_id}/contracts-only")
    async def _contracts_only(
        ctx: Annotated[
            PropertyContext,
            Depends(require_property_role(Role.BACK_OFFICE, hide_as_not_found=True)),
        ],
    ) -> dict[str, str]:
        return {"role": ctx.role.value}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as desk_c:
        await login_client(desk_c, email="desk.hidden@aurora.it")
        resp = await desk_c.get(f"/api/_test/properties/{aurora.id}/contracts-only")
        assert resp.status_code == 404

    async with AsyncClient(transport=transport, base_url="http://testserver") as bo_c:
        await login_client(bo_c, email="bo.hidden@aurora.it")
        resp = await bo_c.get(f"/api/_test/properties/{aurora.id}/contracts-only")
        assert resp.status_code == 200
        assert resp.json() == {"role": "back_office"}


def test_sql_first_allowed_min_roles_hierarchy() -> None:
    assert set(allowed_min_roles(Role.FRONT_DESK)) == {Role.FRONT_DESK}
    assert set(allowed_min_roles(Role.BACK_OFFICE)) == {Role.FRONT_DESK, Role.BACK_OFFICE}
    assert set(allowed_min_roles(Role.MANAGER)) == {
        Role.FRONT_DESK,
        Role.BACK_OFFICE,
        Role.MANAGER,
    }
