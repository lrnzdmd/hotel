from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext, get_property_context, require_property_role
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.copilot import AuditEvent
from app.models.document import Document
from app.models.enums import DocumentCategory, DocumentStatus, Role, has_min_role
from app.models.user import utcnow
from app.schemas.documents import DocumentResponse, DocumentUpdateRequest
from app.services.indexing import JobEnqueuer, get_job_enqueuer
from app.services.storage import FileValidationError, LocalFileStorage

router = APIRouter(prefix="/properties/{property_id}/documents", tags=["documents"])


def get_file_storage(settings: Annotated[Settings, Depends(get_settings)]) -> LocalFileStorage:
    return LocalFileStorage(settings.upload_dir)


def _to_document_response(doc: Document, *, today: date | None = None) -> DocumentResponse:
    as_of = today or date.today()
    return DocumentResponse(
        id=doc.id,
        property_id=doc.property_id,
        title=doc.title,
        filename=doc.filename,
        content_type=doc.content_type,
        category=DocumentCategory(doc.category),
        min_role=Role(doc.min_role),
        department=doc.department,
        partner_name=doc.partner_name,
        valid_from=doc.valid_from,
        valid_to=doc.valid_to,
        is_expired=doc.valid_to is not None and doc.valid_to < as_of,
        status=DocumentStatus(doc.status),
        page_count=doc.page_count,
        error_message=doc.error_message,
        created_at=doc.created_at,
        archived_at=doc.archived_at,
    )


async def _get_accessible_document(
    db: AsyncSession,
    *,
    ctx: PropertyContext,
    document_id: UUID,
    include_archived: bool = False,
) -> Document:
    """SQL-first lookup enforcing both property_id and min_role ACLs (always 404 on mismatch)."""
    allowed = [r.value for r in ctx.allowed_roles()]
    stmt = select(Document).where(
        Document.id == document_id,
        Document.property_id == ctx.property_id,
        Document.min_role.in_(allowed),
    )
    if not include_archived:
        stmt = stmt.where(Document.archived_at.is_(None))
    result = await db.execute(stmt)
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return doc


@router.get("/", response_model=list[DocumentResponse], operation_id="listDocuments")
async def list_documents(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    category: DocumentCategory | None = None,
    include_expired: bool = True,
    include_archived: bool = False,
    q: Annotated[str | None, Query(max_length=120)] = None,
) -> list[DocumentResponse]:
    """List documents visible to the caller's role in this property (SQL-first ACL)."""
    allowed = [r.value for r in ctx.allowed_roles()]
    today = date.today()
    stmt = select(Document).where(
        Document.property_id == ctx.property_id,
        Document.min_role.in_(allowed),
    )

    if not (include_archived and ctx.role == Role.MANAGER):
        stmt = stmt.where(Document.archived_at.is_(None))

    if category is not None:
        stmt = stmt.where(Document.category == category.value)

    if not include_expired:
        stmt = stmt.where(or_(Document.valid_to.is_(None), Document.valid_to >= today))

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Document.title.ilike(pattern),
                Document.filename.ilike(pattern),
                Document.partner_name.ilike(pattern),
            )
        )

    stmt = stmt.order_by(Document.created_at.desc())
    docs = (await db.execute(stmt)).scalars().all()
    return [_to_document_response(doc, today=today) for doc in docs]


@router.post(
    "/",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="uploadDocument",
)
async def upload_document(
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.BACK_OFFICE))],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalFileStorage, Depends(get_file_storage)],
    enqueuer: Annotated[JobEnqueuer, Depends(get_job_enqueuer)],
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str, Form(min_length=2, max_length=255)],
    category: Annotated[DocumentCategory, Form()] = DocumentCategory.SOP,
    min_role: Annotated[Role, Form()] = Role.FRONT_DESK,
    department: Annotated[str, Form(min_length=2, max_length=100)] = "front_desk",
    partner_name: Annotated[str | None, Form(max_length=200)] = None,
    valid_from: Annotated[date | None, Form()] = None,
    valid_to: Annotated[date | None, Form()] = None,
) -> DocumentResponse:
    """Validate (magic bytes + size), store with UUID filename, and enqueue async indexing (202)."""
    if not has_min_role(ctx.role, min_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot assign a document visibility role higher than your own role",
        )

    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="valid_to must be on or after valid_from",
        )

    max_bytes = settings.max_upload_mb * 1024 * 1024
    try:
        stored = await storage.save_upload(file, property_id=ctx.property_id, max_bytes=max_bytes)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    doc = Document(
        property_id=ctx.property_id,
        title=title.strip(),
        filename=stored.safe_filename,
        content_type=stored.content_type,
        sha256=stored.sha256,
        storage_path=stored.storage_path,
        category=category.value,
        min_role=min_role.value,
        department=department.strip(),
        partner_name=partner_name.strip() if partner_name and partner_name.strip() else None,
        valid_from=valid_from,
        valid_to=valid_to,
        status=DocumentStatus.PENDING.value,
        uploaded_by=ctx.user.id,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    await enqueuer.enqueue_document_indexing(doc.id)
    await db.refresh(doc)
    return _to_document_response(doc)


@router.get("/{document_id}", response_model=DocumentResponse, operation_id="getDocument")
async def get_document(
    document_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DocumentResponse:
    """Get document metadata (cross-property or insufficient role -> 404)."""
    doc = await _get_accessible_document(db, ctx=ctx, document_id=document_id)
    return _to_document_response(doc)


@router.patch("/{document_id}", response_model=DocumentResponse, operation_id="updateDocument")
async def update_document(
    document_id: UUID,
    body: DocumentUpdateRequest,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.BACK_OFFICE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DocumentResponse:
    """Update document metadata (validity dates, category, partner, visibility role)."""
    doc = await _get_accessible_document(db, ctx=ctx, document_id=document_id)

    if body.min_role is not None and not has_min_role(ctx.role, body.min_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot raise document visibility above your own role",
        )

    new_valid_from = body.valid_from if body.valid_from is not None else doc.valid_from
    new_valid_to = body.valid_to if body.valid_to is not None else doc.valid_to
    if new_valid_from is not None and new_valid_to is not None and new_valid_to < new_valid_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="valid_to must be on or after valid_from",
        )

    if body.title is not None:
        doc.title = body.title.strip()
    if body.category is not None:
        doc.category = body.category.value
    if body.min_role is not None:
        doc.min_role = body.min_role.value
    if body.department is not None:
        doc.department = body.department.strip()
    if body.partner_name is not None:
        doc.partner_name = body.partner_name.strip() or None
    if body.valid_from is not None:
        doc.valid_from = body.valid_from
    if body.valid_to is not None:
        doc.valid_to = body.valid_to

    await db.commit()
    await db.refresh(doc)
    return _to_document_response(doc)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="archiveDocument",
)
async def archive_document(
    document_id: UUID,
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.BACK_OFFICE))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Soft-archive a document so it no longer appears in active search results."""
    doc = await _get_accessible_document(db, ctx=ctx, document_id=document_id)
    doc.archived_at = utcnow()
    await db.commit()


@router.get("/{document_id}/file", operation_id="downloadDocumentFile")
async def download_document_file(
    document_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[LocalFileStorage, Depends(get_file_storage)],
) -> Response:
    """Authenticated document download with nosniff and sandbox CSP (ACL mismatch -> 404)."""
    doc = await _get_accessible_document(db, ctx=ctx, document_id=document_id)
    file_path = storage.resolve_path(doc.storage_path)
    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file missing from storage",
        )

    if doc.min_role != Role.FRONT_DESK.value:
        db.add(
            AuditEvent(
                property_id=ctx.property_id,
                actor_id=ctx.user.id,
                event_type="document.restricted.accessed",
                target_type="document",
                target_id=str(doc.id),
                event_metadata={
                    "title": doc.title,
                    "min_role": doc.min_role,
                    "category": doc.category,
                },
            )
        )
        await db.commit()

    disposition = "inline" if doc.content_type == "application/pdf" else "attachment"
    return Response(
        content=file_path.read_bytes(),
        media_type=doc.content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": f'{disposition}; filename="{doc.filename}"',
            "Cache-Control": "private, no-store",
        },
    )
