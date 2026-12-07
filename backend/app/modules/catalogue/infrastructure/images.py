"""Image processing for product photos: max 1600 px JPEG plus a 320 px thumbnail (INV-05)."""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from app.shared.kernel.errors import DomainError

MAX_SIDE = 1600
THUMB_SIDE = 320
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 60_000_000  # guard against decompression bombs


def _encode(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def process_photo(data: bytes) -> tuple[bytes, bytes]:
    """Returns (compressed image, thumbnail), both JPEG with EXIF orientation applied and metadata removed."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise DomainError("Photo is larger than 15 MB", code="IMAGE_TOO_LARGE")
    try:
        img: Image.Image = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise DomainError("File is not a supported image (JPEG, PNG or WebP)", code="INVALID_IMAGE") from exc
    main = img.copy()
    main.thumbnail((MAX_SIDE, MAX_SIDE))
    thumb = img.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE))
    return _encode(main, 85), _encode(thumb, 80)
