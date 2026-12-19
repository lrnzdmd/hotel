from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    AuthContext,
    PropertyContext,
    get_current_auth,
    get_property_context,
    require_property_role,
)
from app.core.database import get_db
from app.core.security import hash_password
from app.models.copilot import AuditEvent
from app.models.enums import Role
from app.models.property import Membership, Property
from app.models.user import User
from app.schemas.auth import (
    PropertyCreateRequest,
    PropertyMemberCreateRequest,
    PropertyMemberResponse,
    PropertyMemberUpdateRequest,
    PropertyWithRoleResponse,
)
from app.schemas.property_settings import CityTaxSettings

router = APIRouter(prefix="/properties", tags=["properties"])


def _to_property_with_role(prop: Property, membership: Membership) -> PropertyWithRoleResponse:
    return PropertyWithRoleResponse(
        id=prop.id,
        name=prop.name,
        code=prop.code,
        star_rating=prop.star_rating,
        timezone=prop.timezone,
        default_language=prop.default_language,
        role=Role(membership.role),
        department=membership.department,
        created_at=prop.created_at,
    )


def _to_member_response(membership: Membership) -> PropertyMemberResponse:
    return PropertyMemberResponse(
        id=membership.id,
        user_id=membership.user.id,
        email=membership.user.email,
        full_name=membership.user.full_name,
        is_active=membership.user.is_active,
        role=Role(membership.role),
        department=membership.department,
        created_at=membership.created_at,
    )


@router.get("/", response_model=list[PropertyWithRoleResponse], operation_id="listProperties")
async def list_properties(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[PropertyWithRoleResponse]:
    """List only properties where the authenticated user holds a membership."""
    stmt = (
        select(Membership)
        .options(selectinload(Membership.hotel_property))
        .where(Membership.user_id == auth.user.id)
    )
    result = await db.execute(stmt)
    memberships = sorted(
        result.scalars().all(),
        key=lambda m: (m.hotel_property.name.lower(), m.hotel_property.code),
    )
    return [_to_property_with_role(m.hotel_property, m) for m in memberships]


@router.post(
    "/",
    response_model=PropertyWithRoleResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="createProperty",
)
async def create_property(
    body: PropertyCreateRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PropertyWithRoleResponse:
    """Create a new hotel property. Restricted to users with a manager role."""
    manager_check = await db.execute(
        select(Membership.id)
        .where(
            Membership.user_id == auth.user.id,
            Membership.role == Role.MANAGER.value,
        )
        .limit(1)
    )
    if manager_check.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can create properties",
        )

    existing = await db.execute(select(Property.id).where(Property.code == body.code))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A property with this code already exists",
        )

    hotel_property = Property(
        name=body.name.strip(),
        code=body.code,
        star_rating=body.star_rating,
        timezone=body.timezone,
        default_language=body.default_language,
    )
    db.add(hotel_property)
    await db.flush()

    membership = Membership(
        user_id=auth.user.id,
        property_id=hotel_property.id,
        role=Role.MANAGER.value,
        department="management",
    )
    db.add(membership)
    await db.commit()
    await db.refresh(hotel_property)
    await db.refresh(membership)

    return _to_property_with_role(hotel_property, membership)


@router.get(
    "/{property_id}",
    response_model=PropertyWithRoleResponse,
    operation_id="getProperty",
)
async def get_property(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
) -> PropertyWithRoleResponse:
    """Get a single property. Cross-property access returns 404."""
    return _to_property_with_role(ctx.hotel_property, ctx.membership)


@router.get(
    "/{property_id}/members/",
    response_model=list[PropertyMemberResponse],
    operation_id="listPropertyMembers",
)
async def list_property_members(
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[PropertyMemberResponse]:
    """List staff memberships for a property (manager-only; cross-property -> 404)."""
    stmt = (
        select(Membership)
        .options(selectinload(Membership.user))
        .where(Membership.property_id == ctx.property_id)
    )
    result = await db.execute(stmt)
    memberships = sorted(result.scalars().all(), key=lambda m: m.user.full_name.lower())
    return [_to_member_response(m) for m in memberships]


@router.post(
    "/{property_id}/members/",
    response_model=PropertyMemberResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="addPropertyMember",
)
async def add_property_member(
    body: PropertyMemberCreateRequest,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PropertyMemberResponse:
    """Add an existing or new staff user to this property (manager-only; cross-property -> 404)."""
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    if user is None:
        if not body.full_name or not body.password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="full_name and password are required when creating a new user",
            )
        user = User(
            email=body.email,
            full_name=body.full_name.strip(),
            password_hash=hash_password(body.password),
            is_active=True,
        )
        db.add(user)
        await db.flush()
    else:
        existing_membership = await db.execute(
            select(Membership.id).where(
                Membership.user_id == user.id,
                Membership.property_id == ctx.property_id,
            )
        )
        if existing_membership.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="User is already a member of this property",
            )

    membership = Membership(
        user_id=user.id,
        property_id=ctx.property_id,
        role=body.role.value,
        department=body.department.strip(),
    )
    db.add(membership)
    await db.commit()

    refreshed = await db.execute(
        select(Membership)
        .options(selectinload(Membership.user))
        .where(Membership.id == membership.id)
    )
    return _to_member_response(refreshed.scalar_one())


async def _count_managers(db: AsyncSession, property_id: UUID) -> int:
    result = await db.execute(
        select(func.count(Membership.id)).where(
            Membership.property_id == property_id,
            Membership.role == Role.MANAGER.value,
        )
    )
    return int(result.scalar_one())


@router.patch(
    "/{property_id}/members/{membership_id}",
    response_model=PropertyMemberResponse,
    operation_id="updatePropertyMember",
)
async def update_property_member(
    membership_id: UUID,
    body: PropertyMemberUpdateRequest,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PropertyMemberResponse:
    """Update a staff member's role/department within this property."""
    result = await db.execute(
        select(Membership)
        .options(selectinload(Membership.user))
        .where(
            Membership.id == membership_id,
            Membership.property_id == ctx.property_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership not found",
        )

    if (
        body.role is not None
        and membership.role == Role.MANAGER.value
        and body.role != Role.MANAGER
        and await _count_managers(db, ctx.property_id) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot demote the last manager of a property",
        )

    if body.role is not None:
        membership.role = body.role.value
    if body.department is not None:
        membership.department = body.department.strip()

    await db.commit()
    await db.refresh(membership)
    return _to_member_response(membership)


@router.delete(
    "/{property_id}/members/{membership_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removePropertyMember",
)
async def remove_property_member(
    membership_id: UUID,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Remove a staff member from this property."""
    result = await db.execute(
        select(Membership).where(
            Membership.id == membership_id,
            Membership.property_id == ctx.property_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership not found",
        )

    if membership.role == Role.MANAGER.value and await _count_managers(db, ctx.property_id) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the last manager of a property",
        )

    await db.delete(membership)
    await db.commit()


def _city_tax_settings(prop: Property) -> CityTaxSettings:
    return CityTaxSettings(
        city=prop.city,
        city_tax_per_night=prop.city_tax_per_night,
        city_tax_max_nights=prop.city_tax_max_nights,
        city_tax_children_exempt=prop.city_tax_children_exempt,
    )


@router.get(
    "/{property_id}/settings/city-tax",
    response_model=CityTaxSettings,
    operation_id="getCityTaxSettings",
)
async def get_city_tax_settings(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
) -> CityTaxSettings:
    """The hotel's tassa di soggiorno rules (readable by all staff)."""
    return _city_tax_settings(ctx.hotel_property)


@router.put(
    "/{property_id}/settings/city-tax",
    response_model=CityTaxSettings,
    operation_id="updateCityTaxSettings",
)
async def update_city_tax_settings(
    body: CityTaxSettings,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CityTaxSettings:
    """Set the Comune's rate, cap and exemptions. Applies to new bookings; existing ones keep
    the rate they were booked with."""
    prop = await db.get(Property, ctx.property_id)
    if prop is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Property not found")
    prop.city = body.city.strip() if body.city and body.city.strip() else None
    prop.city_tax_per_night = body.city_tax_per_night
    prop.city_tax_max_nights = body.city_tax_max_nights
    prop.city_tax_children_exempt = body.city_tax_children_exempt
    db.add(
        AuditEvent(
            property_id=prop.id,
            actor_id=ctx.user.id,
            event_type="property.city_tax.updated",
            target_type="property",
            target_id=str(prop.id),
            event_metadata=body.model_dump(mode="json"),
        )
    )
    await db.commit()
    await db.refresh(prop)
    return _city_tax_settings(prop)
