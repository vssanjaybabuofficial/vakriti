"""M7: every upload becomes a PDF under 200 KB (pikepdf recompress, then rasterise), with sha256 + phash, stored
per client; retention sweep."""
import io
import os
from datetime import timedelta

import pikepdf
import pytest
from PIL import Image

from app.docs.compress import UnsupportedDocument, prepare_upload
from app.store.entities import Document
from app.store.models import utcnow

LIMIT = 200 * 1024


def noisy_jpeg(w=2400, h=1800, quality=95) -> bytes:
    img = Image.frombytes("RGB", (w, h), os.urandom(w * h * 3))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def big_pdf(pages=3) -> bytes:
    """A scanned-looking PDF well over the limit (full-resolution noisy JPEG pages)."""
    imgs = [Image.open(io.BytesIO(noisy_jpeg())) for _ in range(pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:], resolution=300)
    return buf.getvalue()


def test_large_pdf_is_compressed_under_200kb():
    data = big_pdf()
    assert len(data) > 2 * 1024 * 1024
    p = prepare_upload(data, "application/pdf", LIMIT, "ration_card")
    assert len(p.pdf) <= LIMIT and p.method in {"pikepdf", "raster"}
    assert p.pages == 3 and p.original_bytes == len(data) and len(p.sha256) == 64 and p.phash
    with pikepdf.open(io.BytesIO(p.pdf)) as pdf:  # still a valid PDF with every page
        assert len(pdf.pages) == 3


def test_small_pdf_kept_as_is_and_photo_converted():
    img = Image.new("RGB", (600, 400), (240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, "PDF")
    small = buf.getvalue()
    p = prepare_upload(small, "application/pdf", LIMIT)
    assert p.method == "as_is" and p.pdf == small
    photo = prepare_upload(noisy_jpeg(3000, 2000), "image/jpeg", LIMIT)
    assert photo.method == "image" and photo.pdf.startswith(b"%PDF") and len(photo.pdf) <= LIMIT


def test_bad_files_are_refused():
    with pytest.raises(UnsupportedDocument):
        prepare_upload(b"MZ\x90\x00 not a document", "application/x-msdownload", LIMIT)
    with pytest.raises(UnsupportedDocument):
        prepare_upload(b"%PDF-1.4 broken", "application/pdf", LIMIT)
    with pytest.raises(UnsupportedDocument):
        prepare_upload(b"\x89PNG\r\n\x1a\n garbage", "image/png", LIMIT)


async def test_upload_api_stores_document_rows(api, services):
    from tests.conftest import hdr, login

    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    case = (await api.post("/api/cases", headers=hdr(h), json={"client_id": cid, "scheme": "DHAS"})).json()
    r = await api.post(f"/api/cases/{case['id']}/documents", headers=hdr(h), data={"doc_type": "ration_card"},
                       files={"file": ("scan.pdf", big_pdf(2), "application/pdf")})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert {"id", "doc_type", "status", "issues", "holder_name", "bytes"} <= set(doc)
    assert doc["doc_type"] == "ration_card" and doc["bytes"] <= LIMIT and doc["status"] == "verified"
    r = await api.post(f"/api/cases/{case['id']}/documents", headers=hdr(h),
                       files={"file": ("x.exe", b"MZ\x90\x00", "application/octet-stream")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_document"
    async with services.repo.sessions() as s:
        row = await s.get(Document, doc["id"])
    until = row.retention_until.replace(tzinfo=utcnow().tzinfo)  # SQLite returns naive datetimes
    assert row.client_id == cid and row.sha256 and row.phash and until > utcnow() + timedelta(days=300)
    card = (await api.get(f"/api/cases/{case['id']}", headers=hdr(h))).json()
    assert [d["doc_type"] for d in card["documents"]] == ["ration_card"]
    client = (await api.get(f"/api/clients/{cid}", headers=hdr(h))).json()
    assert client["documents"][0]["id"] == doc["id"]  # reusable across the client's cases

    # retention: past-due files are deleted by /tasks/retention
    async with services.repo.sessions() as s:
        (await s.get(Document, doc["id"])).retention_until = utcnow() - timedelta(days=1)
        await s.commit()
    r = await api.post("/tasks/retention", headers={"X-Dev-Task": "vakriti-local-task-token"})
    assert r.json()["documents_deleted"] == 1
    async with services.repo.sessions() as s:
        row = await s.get(Document, doc["id"])
    assert row.deleted_at is not None and row.uri is None
