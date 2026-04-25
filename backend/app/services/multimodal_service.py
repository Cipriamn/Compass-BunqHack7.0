"""Multimodal upload ingest.

Text extraction strategy:
    * PDF → extract embedded text with PyMuPDF (``fitz``); if the text is
      sparse (scanned PDF), render each page as an image and run OCR.
    * Image → load via Pillow, run OCR via Tesseract when available.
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

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Tesseract binary locations to probe when it is not on PATH.
_TESSERACT_CANDIDATES = [
    "/opt/homebrew/bin/tesseract",   # macOS Homebrew (Apple Silicon + Intel)
    "/usr/local/bin/tesseract",       # macOS Homebrew (Intel legacy)
    "/usr/bin/tesseract",             # Linux apt
]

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
    """Extract everything we can from a PDF, regardless of how it was made.

    Combines the following layers, all best-effort, then concatenates
    whatever produced output:

    1. Embedded text (the normal case — text-based PDFs).
    2. Form widget values (fillable PDFs).
    3. Annotation content (sticky notes, comments).
    4. Hyperlink / URI targets in page links.
    5. OCR of each page rendered to an image (covers scanned PDFs,
       image-only PDFs, and any text-as-image content embedded inside
       otherwise text-based pages — e.g. flight tickets where the QR/
       layout block isn't extracted as text).

    Encrypted PDFs are tried with an empty password (covers the common
    "owner-password only" / placeholder-encrypted variant). Anything
    that fails completely falls back to the printable-bytes heuristic
    so we never return an empty string for a non-empty PDF.
    """
    chunks: list[str] = []
    try:
        import fitz  # type: ignore
    except ImportError:
        logger.info("PyMuPDF not available — using byte heuristic for %s", path.name)
        return _read_bytes_heuristic(path)

    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        logger.warning("fitz could not open %s: %s", path.name, exc)
        return _read_bytes_heuristic(path)

    try:
        # Encrypted PDFs: try the empty owner-password first.
        if getattr(doc, "is_encrypted", False):
            try:
                doc.authenticate("")
            except Exception:
                pass

        embedded_pages: list[str] = []
        for page in doc:
            try:
                embedded_pages.append(page.get_text("text") or "")
            except Exception:
                embedded_pages.append("")
        embedded_text = "\n".join(p for p in embedded_pages if p.strip())
        if embedded_text.strip():
            chunks.append(embedded_text)

        # Form fields (e.g. "Name: …", "Date of birth: …" in a filled-in form).
        try:
            widget_lines: list[str] = []
            for page in doc:
                widgets = page.widgets() or []
                for w in widgets:
                    val = (getattr(w, "field_value", None) or "").strip()
                    if val:
                        label = (
                            getattr(w, "field_label", None)
                            or getattr(w, "field_name", None)
                            or "field"
                        )
                        widget_lines.append(f"{label}: {val}")
            if widget_lines:
                chunks.append("Form fields:\n" + "\n".join(widget_lines))
        except Exception:
            pass

        # Annotations (sticky notes, highlights with comment text).
        try:
            annot_lines: list[str] = []
            for page in doc:
                try:
                    annots = list(page.annots() or [])
                except Exception:
                    annots = []
                for annot in annots:
                    try:
                        info = annot.info or {}
                    except Exception:
                        info = {}
                    content = (info.get("content") or "").strip()
                    if content:
                        annot_lines.append(content)
            if annot_lines:
                chunks.append("Annotations:\n" + "\n".join(annot_lines))
        except Exception:
            pass

        # Hyperlinks — useful when an itinerary embeds booking URLs.
        try:
            link_urls: list[str] = []
            for page in doc:
                for link in page.get_links() or []:
                    uri = link.get("uri")
                    if uri:
                        link_urls.append(uri)
            if link_urls:
                chunks.append("Links:\n" + "\n".join(link_urls))
        except Exception:
            pass

        # OCR — always run when embedded text is sparse (scanned/image-only
        # PDFs). Cheap-skip when there's already plenty of embedded text.
        page_count = max(1, len(embedded_pages))
        embedded_density = sum(len(p) for p in embedded_pages) / page_count
        if embedded_density < 100:
            ocr_text = _ocr_pdf_pages(doc)
            if ocr_text:
                chunks.append(ocr_text)
    finally:
        try:
            doc.close()
        except Exception:
            pass

    combined = "\n\n".join(chunk for chunk in chunks if chunk and chunk.strip())
    if not combined.strip():
        # PyMuPDF gave us nothing usable — last resort, scan the bytes.
        return _read_bytes_heuristic(path)
    return combined[:30_000]


def _ocr_pdf_pages(doc) -> str:
    """Render each PDF page as a PIL image and run Tesseract OCR on it."""
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return ""

    tesseract_cmd = _find_tesseract()
    if not tesseract_cmd:
        return ""

    try:
        import pytesseract  # type: ignore
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    except ImportError:
        return ""

    chunks: list[str] = []
    for page in doc:
        try:
            pix = page.get_pixmap(dpi=150)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            text = pytesseract.image_to_string(img)
            if text.strip():
                chunks.append(text.strip())
        except Exception:
            continue
    return "\n\n".join(chunks)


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
            ]

            # Include only plain-text metadata values — skip binary blobs
            # (ICC profiles, raw EXIF bytes, etc.) which add noise.
            info = img.info or {}
            _SKIP_KEYS = {"icc_profile", "exif", "xmp", "XML:com.adobe.xmp"}
            for key, value in info.items():
                if key in _SKIP_KEYS:
                    continue
                if isinstance(value, str):
                    clean = value.strip()
                    # Only keep short, printable strings (e.g. XMP text nodes)
                    if clean and len(clean) < 500 and clean.isprintable():
                        chunks.append(f"{key}: {clean}")

            ocr_text = _ocr_image(img)
            if ocr_text:
                chunks.append(ocr_text)

            return "\n".join(chunks)
    except Exception:
        return ""


def _find_tesseract() -> str | None:
    """Return the path to the tesseract binary, or None if not found."""
    cmd = shutil.which("tesseract")
    if cmd:
        return cmd
    for candidate in _TESSERACT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def _ocr_image(img) -> str:
    tesseract_cmd = _find_tesseract()
    if not tesseract_cmd:
        return ""

    try:
        import pytesseract  # type: ignore
    except ImportError:
        return ""

    try:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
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
