"""Turn phone photos into a named PDF under the portal size limit (default 200 KB)."""
from __future__ import annotations

import io

import img2pdf
from PIL import Image, ImageOps


class PdfTooLarge(ValueError):
    pass


def image_to_pdf(image_bytes: bytes, max_bytes: int = 200 * 1024, title: str = "document") -> bytes:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
    longest, quality = 2000, 85
    while longest >= 500:
        candidate = img.copy()
        candidate.thumbnail((longest, longest))
        for q in range(quality, 29, -10):
            buf = io.BytesIO()
            candidate.save(buf, format="JPEG", quality=q, optimize=True)
            pdf = img2pdf.convert(buf.getvalue(), title=title)
            if len(pdf) <= max_bytes:
                return pdf
        longest = int(longest * 0.75)
    raise PdfTooLarge(f"could not fit {title} under {max_bytes} bytes")
