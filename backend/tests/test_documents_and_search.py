import io
import zipfile
from collections.abc import Callable
from datetime import date, timedelta

from docx import Document as DocxDocument
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import Role
from app.models.property import Property
from tests.conftest import create_user_with_membership, login_client


def _make_minimal_pdf(pages_text: list[str]) -> bytes:
    """Build a minimal valid multi-page PDF with real extractable text streams."""
    objects: list[bytes] = []
    page_ids: list[int] = []

    # 1: Catalog, 2: Pages, 3: Helvetica font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"")  # Placeholder for Pages object (index 1 -> obj 2)
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    next_obj = 4
    for text in pages_text:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")
        content_id = next_obj
        page_id = next_obj + 1
        next_obj += 2

        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        )
        objects.append(
            (
                f"{page_id} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\n"
                f"endobj\n"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = (
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>\nendobj\n".encode(
            "ascii"
        )
    )

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)

    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buf.write(f"{offset:010d} 00000 n \n".encode("ascii"))

    buf.write(
        (f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode(
            "ascii"
        )
    )
    return buf.getvalue()


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def _seed_hotel_and_staff(
    db: AsyncSession,
) -> tuple[Property, Property]:
    aurora = Property(name="Grand Hotel Aurora", code="AURORA", star_rating=5)
    sole = Property(name="Boutique Villa Sole", code="SOLE", star_rating=4)
    db.add_all([aurora, sole])
    await db.commit()
    await db.refresh(aurora)
    await db.refresh(sole)

    await create_user_with_membership(
        db,
        email="mgr@aurora.it",
        full_name="Elena Conti",
        memberships=[(aurora, Role.MANAGER, "management")],
    )
    await create_user_with_membership(
        db,
        email="bo@aurora.it",
        full_name="Paolo Riva",
        memberships=[(aurora, Role.BACK_OFFICE, "booking")],
    )
    await create_user_with_membership(
        db,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    await create_user_with_membership(
        db,
        email="mgr@sole.it",
        full_name="Sofia Neri",
        memberships=[(sole, Role.MANAGER, "management")],
    )
    return aurora, sole


async def test_upload_magic_bytes_size_and_security_headers(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    aurora, _ = await _seed_hotel_and_staff(db_session)
    csrf = await login_client(client, email="mgr@aurora.it")

    # 1. Spoofed PDF (HTML payload with .pdf filename) -> 400
    bad_pdf = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={"title": "Fake PDF", "category": "sop", "min_role": "front_desk"},
        files={"file": ("spoof.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_pdf.status_code == 400

    # 2. Spoofed DOCX (ZIP without word/document.xml) -> 400
    fake_zip = io.BytesIO()
    with zipfile.ZipFile(fake_zip, "w") as zf:
        zf.writestr("evil.txt", "not a docx")
    bad_docx = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={"title": "Fake DOCX", "category": "sop", "min_role": "front_desk"},
        files={
            "file": (
                "spoof.docx",
                fake_zip.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_docx.status_code == 400

    # 3. Binary disguised as Markdown -> 400
    bad_md = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={"title": "Fake MD", "category": "sop", "min_role": "front_desk"},
        files={"file": ("spoof.md", b"\x7fELF\x00binary", "text/markdown")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_md.status_code == 400

    # 4. Oversized file exceeding max_upload_mb -> 413
    oversized = b"%PDF-1.4\n" + (b"A" * (test_settings.max_upload_mb * 1024 * 1024 + 100))
    too_big = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={"title": "Huge PDF", "category": "sop", "min_role": "front_desk"},
        files={"file": ("huge.pdf", oversized, "application/pdf")},
        headers={"X-CSRF-Token": csrf},
    )
    assert too_big.status_code == 413

    # 5. Valid multi-page PDF -> 202 Accepted, indexed to ready with 2 pages
    pdf_bytes = _make_minimal_pdf(
        [
            "Procedura Check-in Standard: richiedere documento e registrare Alloggiati Web.",
            "Procedura Cambio Camera: verificare camera pulita e aprire ticket Housekeeping.",
        ]
    )
    ok_pdf = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={
            "title": "SOP Front Desk 2026",
            "category": "sop",
            "min_role": "front_desk",
            "department": "front_desk",
        },
        files={"file": ("../../SOP Front Desk.pdf", pdf_bytes, "application/pdf")},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_pdf.status_code == 202, ok_pdf.text
    doc = ok_pdf.json()
    assert doc["status"] == "ready"
    assert doc["page_count"] == 2
    assert ".." not in doc["filename"]

    # 6. Authenticated download returns nosniff + sandbox CSP
    dl = await client.get(f"/api/properties/{aurora.id}/documents/{doc['id']}/file")
    assert dl.status_code == 200
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in dl.headers["content-security-policy"]
    assert dl.content.startswith(b"%PDF-")

    # 7. Valid DOCX also indexes cleanly
    docx_bytes = _make_docx(["Procedura Night Audit: chiusura POS NEXI entro le 02:00."])
    ok_docx = await client.post(
        f"/api/properties/{aurora.id}/documents/",
        data={
            "title": "Night Audit POS",
            "category": "night_audit",
            "min_role": "front_desk",
            "department": "night_audit",
        },
        files={"file": ("night_audit.docx", docx_bytes, "application/octet-stream")},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_docx.status_code == 202
    assert ok_docx.json()["status"] == "ready"

    # 8. Search pinpoints exact page_number == 2 in multi-page PDF
    search = await client.get(
        f"/api/properties/{aurora.id}/search/",
        params={"q": "Cambio Camera Housekeeping"},
    )
    assert search.status_code == 200
    hits = search.json()["results"]
    assert len(hits) >= 1
    assert hits[0]["document_id"] == doc["id"]
    assert hits[0]["page_number"] == 2


async def test_sql_first_acl_isolation_and_contract_expiry_filter(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, sole = await _seed_hotel_and_staff(db_session)

    future_date = (date.today() + timedelta(days=180)).isoformat()
    expired_date = (date.today() - timedelta(days=30)).isoformat()

    async with (
        make_client() as mgr_aurora,
        make_client() as bo_aurora,
        make_client() as desk_aurora,
        make_client() as mgr_sole,
    ):
        mgr_csrf = await login_client(mgr_aurora, email="mgr@aurora.it")
        bo_csrf = await login_client(bo_aurora, email="bo@aurora.it")
        desk_csrf = await login_client(desk_aurora, email="desk@aurora.it")
        sole_csrf = await login_client(mgr_sole, email="mgr@sole.it")

        # Seed Aurora documents across all 3 role levels + 1 expired contract
        sop_resp = await mgr_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={
                "title": "SOP Tassa di Soggiorno",
                "category": "sop",
                "min_role": "front_desk",
                "department": "front_desk",
            },
            files={
                "file": (
                    "tassa.md",
                    b"# Tassa di Soggiorno\nEsenzione minori sotto i 14 anni codice TAX-EX-14.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert sop_resp.status_code == 202
        sop_id = sop_resp.json()["id"]

        to_active_resp = await mgr_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={
                "title": "Contratto Alpitour 2026",
                "category": "contract_to",
                "min_role": "back_office",
                "department": "booking",
                "partner_name": "Alpitour",
                "valid_to": future_date,
            },
            files={
                "file": (
                    "alpitour_2026.md",
                    (
                        b"# Alpitour 2026\n"
                        b"Tariffa netta ALPITOUR-NET-42. Release date 14 giorni, penale 50%."
                    ),
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert to_active_resp.status_code == 202
        alpitour_id = to_active_resp.json()["id"]

        to_expired_resp = await mgr_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={
                "title": "Contratto Alpitour 2024 Scaduto",
                "category": "contract_to",
                "min_role": "back_office",
                "department": "booking",
                "partner_name": "Alpitour",
                "valid_to": expired_date,
            },
            files={
                "file": (
                    "alpitour_2024.md",
                    b"# Alpitour 2024\nClausola storica VECCHIO-CONTRATTO-2024 scaduta.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert to_expired_resp.status_code == 202
        expired_id = to_expired_resp.json()["id"]

        supplier_resp = await mgr_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={
                "title": "Accordo Riservato Fornitore Lavanderia",
                "category": "supplier",
                "min_role": "manager",
                "department": "management",
            },
            files={
                "file": (
                    "lavanderia.md",
                    b"# Riservato Direzione\nSconto confidenziale SECRET-SUPPLIER-99.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert supplier_resp.status_code == 202
        supplier_id = supplier_resp.json()["id"]

        # Seed Villa Sole document
        sole_resp = await mgr_sole.post(
            f"/api/properties/{sole.id}/documents/",
            data={
                "title": "SOP Villa Sole",
                "category": "sop",
                "min_role": "front_desk",
                "department": "front_desk",
            },
            files={
                "file": (
                    "sole.md",
                    b"# Villa Sole\nProcedura esclusiva VILLA-SOLE-ONLY.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": sole_csrf},
        )
        assert sole_resp.status_code == 202
        sole_doc_id = sole_resp.json()["id"]

        # --- FRONT DESK ACL CHECKS ---
        # Front Desk sees ONLY SOP (cannot see back_office contracts or manager supplier doc)
        desk_docs = (await desk_aurora.get(f"/api/properties/{aurora.id}/documents/")).json()
        assert [d["id"] for d in desk_docs] == [sop_id]

        # Front Desk searching for back_office / manager secrets gets 0 hits (filtered in SQL!)
        desk_to_search = await desk_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "ALPITOUR-NET-42"},
        )
        assert desk_to_search.status_code == 200
        assert desk_to_search.json()["results"] == []

        desk_sup_search = await desk_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "SECRET-SUPPLIER-99"},
        )
        assert desk_sup_search.json()["results"] == []

        # Direct metadata & file download for higher-role doc -> 404 (not 403!)
        assert (
            await desk_aurora.get(f"/api/properties/{aurora.id}/documents/{alpitour_id}")
        ).status_code == 404
        assert (
            await desk_aurora.get(f"/api/properties/{aurora.id}/documents/{alpitour_id}/file")
        ).status_code == 404
        assert (
            await desk_aurora.get(f"/api/properties/{aurora.id}/documents/{supplier_id}")
        ).status_code == 404

        # Front Desk cannot upload documents -> 403
        desk_upload = await desk_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={"title": "Unauthorized SOP", "category": "sop", "min_role": "front_desk"},
            files={"file": ("x.md", b"# test", "text/markdown")},
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert desk_upload.status_code == 403

        # --- BACK OFFICE ACL & EXPIRY CHECKS ---
        # Back Office CAN find active Alpitour contract
        bo_active = await bo_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "ALPITOUR-NET-42"},
        )
        assert bo_active.status_code == 200
        assert len(bo_active.json()["results"]) == 1
        assert bo_active.json()["results"][0]["document_id"] == alpitour_id
        assert bo_active.json()["results"][0]["is_expired"] is False

        # Expired contract is EXCLUDED by default!
        bo_expired_default = await bo_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "VECCHIO-CONTRATTO-2024"},
        )
        assert bo_expired_default.status_code == 200
        assert bo_expired_default.json()["results"] == []

        # Expired contract IS returned only when include_expired=true
        bo_expired_included = await bo_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "VECCHIO-CONTRATTO-2024", "include_expired": "true"},
        )
        assert bo_expired_included.status_code == 200
        exp_hits = bo_expired_included.json()["results"]
        assert len(exp_hits) == 1
        assert exp_hits[0]["document_id"] == expired_id
        assert exp_hits[0]["is_expired"] is True

        # Back Office CANNOT see manager-only supplier doc (404 + 0 search hits)
        assert (
            await bo_aurora.get(f"/api/properties/{aurora.id}/documents/{supplier_id}")
        ).status_code == 404
        bo_sup = await bo_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "SECRET-SUPPLIER-99"},
        )
        assert bo_sup.json()["results"] == []

        # Back Office CANNOT upload a manager-only doc (privilege escalation guard -> 403)
        bo_escalate = await bo_aurora.post(
            f"/api/properties/{aurora.id}/documents/",
            data={"title": "Escalate", "category": "supplier", "min_role": "manager"},
            files={"file": ("esc.md", b"# Escalation attempt", "text/markdown")},
            headers={"X-CSRF-Token": bo_csrf},
        )
        assert bo_escalate.status_code == 403

        # --- CROSS-PROPERTY ISOLATION ---
        # Manager of Aurora NEVER sees Villa Sole docs in search or direct access (404)
        mgr_cross_search = await mgr_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "VILLA-SOLE-ONLY"},
        )
        assert mgr_cross_search.json()["results"] == []
        assert (
            await mgr_aurora.get(f"/api/properties/{aurora.id}/documents/{sole_doc_id}")
        ).status_code == 404
        assert (
            await mgr_aurora.get(f"/api/properties/{sole.id}/documents/{sole_doc_id}")
        ).status_code == 404
        assert (
            await mgr_aurora.get(f"/api/properties/{sole.id}/search/", params={"q": "VILLA"})
        ).status_code == 404

        # --- SOFT ARCHIVE ---
        arch = await mgr_aurora.delete(
            f"/api/properties/{aurora.id}/documents/{supplier_id}",
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert arch.status_code == 204
        mgr_after_archive = await mgr_aurora.get(
            f"/api/properties/{aurora.id}/search/",
            params={"q": "SECRET-SUPPLIER-99"},
        )
        assert mgr_after_archive.json()["results"] == []
