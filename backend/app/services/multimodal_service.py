"""Multimodal upload ingest.

Text extraction strategy:
    * PDF → extract embedded text with PyMuPDF (``fitz``); if parsing
      fails we fall back to bytes-to-ascii heuristics (good enough to
      catch EUR amounts in many invoices/itineraries).
    * Image → load via Pillow and extract basic metadata (dimensions,
      format, textual metadata / EXIF), then run OCR via Tesseract when
      available.
    * Text/CSV/JSON → read as UTF-8.
    * Everything else → return filename-based hints only.

The extracted text is then fed to the same regex extractors the chat
agent uses, so uploading a flight screenshot named
"flight-barcelona-may10-15.jpg" already tells us:
    * destination = Barcelona
    * start_date ≈ May 10
    * end_date ≈ May 15
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}
PDF_MIMES = {"application/pdf"}
TEXT_MIMES = {"text/plain", "text/csv", "application/json"}
AUDIO_MIMES = {
    "audio/mpeg", "audio/mp3", "audio/mp4", "audio/wav", "audio/wave",
    "audio/webm", "audio/ogg", "audio/flac", "audio/x-flac",
    "audio/m4a", "audio/aac", "audio/opus", "audio/x-wav",
}
AUDIO_SUFFIXES = {".mp3", ".wav", ".ogg", ".webm", ".flac", ".m4a", ".aac", ".opus"}


@dataclass
class ExtractedUpload:
    text: str
    hints: dict[str, Any]


def extract(path: Path, *, mime: str | None, original_filename: str) -> ExtractedUpload:
    # Title-case filename-derived text so the agent's destination regex
    # (which expects capitalised tokens) can find cities in file names
    # like "flight-barcelona-may10-15.jpg".
    filename_text = original_filename.replace("-", " ").replace("_", " ")
    title_cased = " ".join(word.title() if word.isalpha() else word for word in filename_text.split())
    text_chunks: list[str] = [filename_text, title_cased]
    hints: dict[str, Any] = {"filename": original_filename}

    mime_lower = (mime or "").lower()
    suffix = path.suffix.lower()

    try:
        if mime_lower in TEXT_MIMES or suffix in {".txt", ".md", ".csv", ".json"}:
            text_chunks.append(_read_text(path))
        elif mime_lower in PDF_MIMES or suffix == ".pdf":
            text_chunks.append(_read_pdf(path))
        elif mime_lower in IMAGE_MIMES or suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            text_chunks.append(_read_image(path))
        elif mime_lower in AUDIO_MIMES or suffix in AUDIO_SUFFIXES:
            text_chunks.append(_transcribe_audio(path))
        else:
            logger.debug("Unknown mime %s for %s — filename-only.", mime, original_filename)
    except Exception as exc:  # pragma: no cover — extraction is best-effort
        logger.warning("Extraction failed for %s: %s", original_filename, exc)
        hints["extraction_error"] = str(exc)

    text = "\n".join(chunk for chunk in text_chunks if chunk)
    hints["kind"] = _guess_kind(original_filename, text)
    return ExtractedUpload(text=text, hints=hints)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")[:20_000]


def _read_pdf(path: Path) -> str:
    try:
        import fitz  # type: ignore
        with fitz.open(str(path)) as doc:
            return "\n".join(page.get_text() for page in doc)[:20_000]
    except Exception:
        return _read_bytes_heuristic(path)


def _read_bytes_heuristic(path: Path) -> str:
    try:
        raw = path.read_bytes()[:200_000]
    except Exception:
        return ""
    # Grab readable ASCII runs — plenty to catch "EUR 340.00" style text.
    return re.sub(rb"[^\x20-\x7E\n]+", b" ", raw).decode("ascii", errors="ignore")


def _read_image(path: Path) -> str:
    from PIL import Image, ImageOps  # type: ignore

    try:
        with Image.open(str(path)) as img:
            image_format = img.format or "unknown"
            img = ImageOps.exif_transpose(img)
            chunks: list[str] = [
                f"image format {image_format}",
                f"image size {img.width}x{img.height}",
                f"image mode {img.mode}",
            ]

            info = img.info or {}
            for key, value in info.items():
                if isinstance(value, bytes):
                    try:
                        decoded = value.decode("utf-8", errors="ignore").strip()
                    except Exception:
                        decoded = ""
                    if decoded:
                        chunks.append(f"{key}: {decoded}")
                elif isinstance(value, str) and value.strip():
                    chunks.append(f"{key}: {value.strip()}")

            exif = getattr(img, "getexif", lambda: None)()
            if exif:
                for _, value in exif.items():
                    if isinstance(value, str) and value.strip():
                        chunks.append(value.strip())

            ocr_text = _ocr_image(img)
            if ocr_text:
                chunks.append(ocr_text)

            return "\n".join(chunks)
    except Exception:
        return ""


def _ocr_image(img) -> str:
    if shutil.which("tesseract") is None:
        return ""

    try:
        import pytesseract  # type: ignore
    except ImportError:
        return ""

    try:
        grayscale = img.convert("L")
        text = pytesseract.image_to_string(grayscale)
    except Exception:
        return ""
    return text.strip()


def _transcribe_audio(path: Path) -> str:
    try:
        from openai import OpenAI
    except ImportError:
        logger.warning("openai package not installed; cannot transcribe audio")
        return ""

    from ..config import get_settings
    api_key = get_settings().openai_api_key_value()
    if not api_key:
        logger.warning("OPENAI_API_KEY not set; skipping audio transcription")
        return ""

    try:
        client = OpenAI(api_key=api_key)
        with open(path, "rb") as f:
            response = client.audio.transcriptions.create(model="whisper-1", file=f)
        logger.info("Whisper transcribed %s (%d chars)", path.name, len(response.text))
        return response.text
    except Exception as exc:
        logger.warning("Whisper transcription failed for %s: %s", path.name, exc)
        return ""


def _guess_kind(filename: str, text: str) -> str:
    name = filename.lower()
    if any(name.endswith(ext) for ext in AUDIO_SUFFIXES):
        return "voice_note"
    if any(kw in name for kw in ("flight", "boarding", "airline", "klm", "ryanair")):
        return "flight"
    if any(kw in name for kw in ("hotel", "booking", "airbnb", "hostel")):
        return "hotel"
    if any(kw in name for kw in ("receipt", "invoice", "bill")):
        return "receipt"
    if any(kw in name for kw in ("itinerary", "plan", "schedule")):
        return "itinerary"
    lowered = text.lower()
    if "boarding" in lowered or "flight" in lowered:
        return "flight"
    if "check-in" in lowered or "reservation" in lowered:
        return "hotel"
    return "unknown"


def summarise(extracted: ExtractedUpload) -> str:
    """Return a one-liner suitable as a chat message body."""
    kind = extracted.hints.get("kind", "document")
    filename = extracted.hints.get("filename", "upload")
    return f"Uploaded a {kind} ({filename})."
