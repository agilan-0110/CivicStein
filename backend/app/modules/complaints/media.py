"""Content-based media validation, SHA-256 and perceptual hashing.

Validation never trusts the declared MIME type or file name. Hashes detect
re-used files; they do not prove that evidence is authentic.
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from app.core.exceptions import AppError

PHOTO_MAX_BYTES = 8 * 1024 * 1024
AUDIO_MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
NEAR_DUPLICATE_DISTANCE = 6

_PIL_FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}


class EvidenceRejectedError(AppError):
    status_code = 422
    code = "EVIDENCE_INVALID"

    def __init__(self, kind: str, rule: str) -> None:
        super().__init__(message=f"The {kind} could not be accepted.", detail={"kind": kind, "rule": rule})


@dataclass(frozen=True)
class MediaInfo:
    content_type: str
    extension: str
    size_bytes: int
    sha256: str
    perceptual_hash: str | None = None
    width: int | None = None
    height: int | None = None


def sniff_image(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def sniff_audio(data: bytes) -> tuple[str, str] | None:
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm", "webm"
    if data.startswith(b"OggS"):
        return "audio/ogg", "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav", "wav"
    if data[4:8] == b"ftyp":
        return "audio/mp4", "m4a"
    if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg", "mp3"
    return None


def dhash(image: Image.Image) -> str:
    """64-bit difference hash (perceptual): robust to resizing and recompression."""
    small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(small.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (pixels[row * 9 + col] < pixels[row * 9 + col + 1])
    return f"{bits:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def validate_photo(data: bytes) -> MediaInfo:
    if not data:
        raise EvidenceRejectedError("photo", "empty")
    if len(data) > PHOTO_MAX_BYTES:
        raise EvidenceRejectedError("photo", "too_large")
    sniffed = sniff_image(data)
    if sniffed is None:
        raise EvidenceRejectedError("photo", "unsupported_type")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(BytesIO(data))
            if image.format != sniffed:
                raise EvidenceRejectedError("photo", "unsupported_type")
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise EvidenceRejectedError("photo", "too_many_pixels")
            image.load()  # full decode: truncated or corrupt files fail here
            phash = dhash(image)
    except EvidenceRejectedError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise EvidenceRejectedError("photo", "too_many_pixels") from None
    except Exception:  # noqa: BLE001
        raise EvidenceRejectedError("photo", "corrupt_image") from None
    content_type, extension = _PIL_FORMATS[sniffed]
    return MediaInfo(content_type, extension, len(data), hashlib.sha256(data).hexdigest(), phash, width, height)


def validate_audio(data: bytes) -> MediaInfo:
    if not data:
        raise EvidenceRejectedError("audio", "empty")
    if len(data) > AUDIO_MAX_BYTES:
        raise EvidenceRejectedError("audio", "too_large")
    sniffed = sniff_audio(data)
    if sniffed is None or len(data) < 64:
        raise EvidenceRejectedError("audio", "unsupported_type")
    content_type, extension = sniffed
    return MediaInfo(content_type, extension, len(data), hashlib.sha256(data).hexdigest())
