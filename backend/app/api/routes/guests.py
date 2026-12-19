"""Guest cards (schede ospite) and ID-document scanning at check-in."""

import base64
import binascii
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import PropertyContext, get_property_context
from app.core.config import get_settings
from app.schemas.guests import (
    DocumentScanRequest,
    DocumentScanResponse,
    GuestRegistrationFields,
    GuestRegistrationRequest,
    GuestRegistrationResponse,
)
from app.services.document_scan import (
    DocumentScanError,
    UnsupportedImageError,
    VisionClient,
    get_vision_client,
    scan_document,
    sniff_image_type,
)
from app.services.pms import (
    GuestRegistrationData,
    GuestRegistrationDTO,
    PMSAdapter,
    PMSConflictError,
    PMSNotFoundError,
    get_pms_adapter,
)
from app.services.pms.guest_registry import retention_days

router = APIRouter(
    prefix="/properties/{property_id}/pms/reservations/{reservation_id}/guests",
    tags=["guests"],
)


def _map(dto: GuestRegistrationDTO) -> GuestRegistrationResponse:
    d = dto.data
    return GuestRegistrationResponse(
        id=dto.id,
        reservation_id=dto.reservation_id,
        is_primary=d.is_primary,
        last_name=d.last_name,
        first_name=d.first_name,
        sex=d.sex,
        birth_date=d.birth_date,
        birth_place=d.birth_place,
        birth_country=d.birth_country,
        citizenship=d.citizenship,
        document_type=d.document_type,
        document_number=d.document_number,
        document_issuer=d.document_issuer,
        document_expiry=d.document_expiry,
        source=d.source,
        missing_fields=dto.missing_fields,
        purge_after=dto.purge_after,
        created_at=dto.created_at,
    )


def _to_data(body: GuestRegistrationRequest) -> GuestRegistrationData:
    return GuestRegistrationData(**body.model_dump())


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, PMSNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("", response_model=list[GuestRegistrationResponse], operation_id="listGuests")
async def list_guests(
    reservation_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> list[GuestRegistrationResponse]:
    """Guest cards registered on a reservation (lead guest first)."""
    try:
        rows = await pms.list_guest_registrations(ctx.property_id, reservation_id)
    except PMSNotFoundError as exc:
        raise _http(exc) from exc
    return [_map(r) for r in rows]


@router.post(
    "",
    response_model=GuestRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="createGuest",
)
async def create_guest(
    reservation_id: UUID,
    body: GuestRegistrationRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> GuestRegistrationResponse:
    """Save a guest card confirmed by the operator."""
    try:
        dto = await pms.save_guest_registration(
            ctx.property_id, reservation_id, _to_data(body), actor_user_id=ctx.user.id
        )
    except (PMSNotFoundError, PMSConflictError) as exc:
        raise _http(exc) from exc
    return _map(dto)


@router.put("/{guest_id}", response_model=GuestRegistrationResponse, operation_id="updateGuest")
async def update_guest(
    reservation_id: UUID,
    guest_id: UUID,
    body: GuestRegistrationRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> GuestRegistrationResponse:
    try:
        dto = await pms.save_guest_registration(
            ctx.property_id,
            reservation_id,
            _to_data(body),
            actor_user_id=ctx.user.id,
            guest_id=guest_id,
        )
    except (PMSNotFoundError, PMSConflictError) as exc:
        raise _http(exc) from exc
    return _map(dto)


@router.delete("/{guest_id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteGuest")
async def delete_guest(
    reservation_id: UUID,
    guest_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> Response:
    try:
        await pms.delete_guest_registration(
            ctx.property_id, reservation_id, guest_id, actor_user_id=ctx.user.id
        )
    except PMSNotFoundError as exc:
        raise _http(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _decode_image(encoded: str, max_bytes: int) -> tuple[str, bytes]:
    if encoded.startswith("data:"):
        encoded = encoded.partition(",")[2]
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Foto non leggibile: riprova a caricarla.",
        ) from exc
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Foto troppo grande (massimo {max_bytes // (1024 * 1024)} MB).",
        )
    try:
        return sniff_image_type(data), data
    except UnsupportedImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc


@router.post("/scan", response_model=DocumentScanResponse, operation_id="scanGuestDocument")
async def scan_guest_document(
    reservation_id: UUID,
    body: DocumentScanRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    vision: Annotated[VisionClient, Depends(get_vision_client)],
) -> DocumentScanResponse:
    """Read an ID document photo with the local vision model. Nothing is saved: the image is
    discarded at the end of the request and the operator confirms the fields before saving."""
    try:
        await pms.list_guest_registrations(ctx.property_id, reservation_id)
    except PMSNotFoundError as exc:
        raise _http(exc) from exc

    max_bytes = get_settings().max_scan_image_mb * 1024 * 1024
    images = [_decode_image(body.front, max_bytes)]
    if body.back:
        images.append(_decode_image(body.back, max_bytes))
    try:
        result = await scan_document(images, client=vision)
    except DocumentScanError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    finally:
        images.clear()

    return DocumentScanResponse(
        fields=GuestRegistrationFields.model_validate(result.fields),
        verified_fields=sorted(set(result.verified_fields)),
        mrz_found=result.mrz_found,
        mrz_valid=result.mrz_valid,
        mrz_failed_checks=result.mrz_failed_checks,
        warnings=result.warnings,
        retention_days=retention_days(),
    )
