"""Fit any upload (photo or PDF) under the portal limit (200 KB by default).

PDFs: 1) re-save with pikepdf, recompressing embedded images as JPEG; 2) if still too big, render each page
with pypdfium2 and rebuild the PDF from JPEGs (the same approach as `image_to_pdf`, at falling scale/quality).
Images: the existing `image_to_pdf`."""
from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass

import img2pdf
from PIL import Image

from app.docs.pdf import PdfTooLarge, image_to_pdf

log = logging.getLogger(__name__)

IMAGE_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "image/heif"}
PDF_MIMES = {"application/pdf"}


class UnsupportedDocument(ValueError):
    pass


@dataclass
class Prepared:
    pdf: bytes
    pages: int
    sha256: str  # of the original upload
    phash: str | None
    original_bytes: int
    method: str  # as_is | pikepdf | raster | image


def sniff_mime(data: bytes, declared: str | None) -> str:
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return (declared or "application/octet-stream").lower()


def perceptual_hash(img: Image.Image) -> str | None:
    try:
        import imagehash

        return str(imagehash.phash(img.convert("RGB")))
    except Exception:  # noqa: BLE001 - a missing hash only weakens the duplicate check
        return None


def _pdf_pages(data: bytes) -> int:
    import pikepdf

    with pikepdf.open(io.BytesIO(data)) as pdf:
        return len(pdf.pages)


def _pikepdf_recompress(data: bytes, quality: int = 60, max_side: int = 1600) -> bytes:
    import pikepdf
    from pikepdf import Name, PdfImage

    with pikepdf.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            images = page.get_images() if hasattr(page, "get_images") else page.images  # pikepdf >= 10
            for _, raw in list(images.items()):
                try:
                    if Name.SMask in raw or Name.Mask in raw:
                        continue
                    pil = PdfImage(raw).as_pil_image().convert("RGB")
                    pil.thumbnail((max_side, max_side))
                    buf = io.BytesIO()
                    pil.save(buf, format="JPEG", quality=quality, optimize=True)
                    raw.write(buf.getvalue(), filter=Name.DCTDecode)
                    raw.Width, raw.Height = pil.width, pil.height
                    raw.ColorSpace, raw.BitsPerComponent = Name.DeviceRGB, 8
                    if Name.DecodeParms in raw:
                        del raw.DecodeParms
                except Exception as exc:  # noqa: BLE001 - leave an image we cannot recompress as it is
                    log.debug("pikepdf: image left as is (%s)", exc)
        out = io.BytesIO()
        pdf.remove_unreferenced_resources()
        pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        return out.getvalue()


# Rasterising is the expensive path: bounded so one upload cannot hold a CPU for minutes.
MAX_PDF_PAGES = 200  # longer PDFs over the size limit are refused before any work
MAX_RASTER_PAGES = 20
MAX_RENDER_SIDE_PX = 1700  # a page is never rendered larger than this, whatever its MediaBox says
RASTER_PASSES = ((1.0, 70), (0.75, 55), (0.55, 40), (0.4, 30))  # (scale, JPEG quality), at most 4 passes
MIN_JPEG_BYTES_PER_PAGE = 2500  # below this per page no pass can fit: give up without rendering


def _raster(data: bytes, max_bytes: int, title: str) -> bytes:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(data)
    try:
        n = len(doc)
        if n > MAX_RASTER_PAGES:
            raise PdfTooLarge(f"{title} has {n} pages; upload at most {MAX_RASTER_PAGES} pages or a smaller file")
        if n * MIN_JPEG_BYTES_PER_PAGE > max_bytes:
            raise PdfTooLarge(f"could not fit {title} under {max_bytes} bytes")
        sizes = [doc[i].get_size() for i in range(n)]
        for scale, quality in RASTER_PASSES:
            jpegs = []
            for i in range(n):
                w, h = sizes[i]
                page_scale = min(scale, MAX_RENDER_SIDE_PX / max(w, h, 1.0))
                pil = doc[i].render(scale=page_scale).to_pil().convert("RGB")
                buf = io.BytesIO()
                pil.save(buf, format="JPEG", quality=quality, optimize=True)
                jpegs.append(buf.getvalue())
            pdf = img2pdf.convert(jpegs, title=title)
            if len(pdf) <= max_bytes:
                return pdf
    finally:
        doc.close()
    raise PdfTooLarge(f"could not fit {title} under {max_bytes} bytes")


def first_page_image(data: bytes) -> Image.Image | None:
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        try:
            return doc[0].render(scale=0.5).to_pil() if len(doc) else None
        finally:
            doc.close()
    except Exception:  # noqa: BLE001
        return None


def compress_pdf(data: bytes, max_bytes: int = 200 * 1024, title: str = "document") -> tuple[bytes, str]:
    """Return (pdf, method). Raises PdfTooLarge / UnsupportedDocument."""
    try:
        _pdf_pages(data)
    except Exception as exc:
        raise UnsupportedDocument("the PDF could not be opened (damaged or password protected)") from exc
    if len(data) <= max_bytes:
        return data, "as_is"
    pages = _pdf_pages(data)
    if pages > MAX_PDF_PAGES:
        raise PdfTooLarge(f"{title} has {pages} pages; upload at most {MAX_PDF_PAGES} pages")
    try:
        smaller = _pikepdf_recompress(data)
        if len(smaller) <= max_bytes:
            return smaller, "pikepdf"
    except Exception as exc:  # noqa: BLE001
        log.info("pikepdf recompression failed (%s); rasterising", exc)
    return _raster(data, max_bytes, title), "raster"


def prepare_upload(data: bytes, declared_mime: str | None, max_bytes: int = 200 * 1024,
                   title: str = "document") -> Prepared:
    """Any accepted upload -> a PDF under `max_bytes`, plus hashes for duplicate checks."""
    mime = sniff_mime(data, declared_mime)
    sha = hashlib.sha256(data).hexdigest()
    if mime in PDF_MIMES:
        pdf, method = compress_pdf(data, max_bytes, title)
        img = first_page_image(pdf)
        return Prepared(pdf, _pdf_pages(pdf), sha, perceptual_hash(img) if img else None, len(data), method)
    if mime in IMAGE_MIMES:
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception as exc:
            raise UnsupportedDocument("the photo could not be opened") from exc
        return Prepared(image_to_pdf(data, max_bytes, title), 1, sha, perceptual_hash(img), len(data), "image")
    raise UnsupportedDocument(f"unsupported file type {mime}; send a PDF, JPEG or PNG")
