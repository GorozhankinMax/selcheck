"""Compact new uploads without changing document names or media types."""
import gzip
import io
from threading import Lock

from PIL import Image, ImageOps


_encoder = Lock()


def compact(data: bytes, mime: str, *, product=False) -> bytes:
    if mime == "application/pdf":
        # Preserve text, embedded attachments and digital signatures byte for byte.
        packed = gzip.compress(data, compresslevel=6, mtime=0)
        return packed if len(packed) < len(data) else data
    with _encoder:
        try:
            with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
                fmt = image.format
                if (image.width * image.height > 20_000_000 or getattr(image, "is_animated", False)
                        or Image.MIME[fmt] != mime):
                    return data
                if product and fmt == "WEBP" and max(image.size) <= 900:
                    return data  # Already encoded by the crop editor.
                if image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                    return data
                # Keep small print and long scans legible.
                limit = 900 if product else max(3200, round(1800 * max(image.size) / min(image.size)))
                if max(image.size) > limit:
                    image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
                ImageOps.exif_transpose(image, in_place=True)
                target = io.BytesIO()
                options = {"PNG": {"compress_level": 9}, "JPEG": {"optimize": True, "quality": 90},
                           "WEBP": {"quality": 86, "method": 4}}
                image.save(target, format=fmt, icc_profile=image.info.get("icc_profile"), **options[fmt])
                return target.getvalue() if target.tell() < len(data) else data
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            return data
