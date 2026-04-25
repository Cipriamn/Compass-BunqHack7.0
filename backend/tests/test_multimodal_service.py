from pathlib import Path

from app.services import multimodal_service


def test_extract_reads_image_metadata(tmp_path):
    from PIL import Image, PngImagePlugin

    fpath = tmp_path / "boarding-pass.png"
    pnginfo = PngImagePlugin.PngInfo()
    pnginfo.add_text("Description", "Flight to Barcelona on May 10")

    img = Image.new("RGB", (320, 160), color="white")
    img.save(fpath, pnginfo=pnginfo)

    extracted = multimodal_service.extract(
        Path(fpath),
        mime="image/png",
        original_filename="boarding-pass.png",
    )

    assert "image format PNG" in extracted.text
    assert "image size 320x160" in extracted.text
    assert "Flight to Barcelona on May 10" in extracted.text


def test_extract_appends_ocr_text(monkeypatch, tmp_path):
    from PIL import Image

    fpath = tmp_path / "receipt.png"
    img = Image.new("RGB", (240, 80), color="white")
    img.save(fpath)

    monkeypatch.setattr(
        multimodal_service,
        "_ocr_image",
        lambda img: "Receipt total 42 EUR in Barcelona",
    )

    extracted = multimodal_service.extract(
        Path(fpath),
        mime="image/png",
        original_filename="receipt.png",
    )

    assert "Receipt total 42 EUR in Barcelona" in extracted.text


def _make_text_pdf(path, lines):
    """Build a simple text-only PDF with PyMuPDF for tests."""
    import fitz  # type: ignore

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 80), "\n".join(lines), fontsize=12)
    doc.save(str(path))
    doc.close()


def test_extract_pdf_embedded_text(tmp_path):
    pytest = __import__("pytest")
    try:
        import fitz  # noqa: F401
    except ImportError:
        pytest.skip("fitz not installed")

    fpath = tmp_path / "itinerary.pdf"
    _make_text_pdf(
        fpath,
        ["Trip to Barcelona", "Dates: May 10 to May 15", "Hotel: Hotel Sants 240 EUR"],
    )

    extracted = multimodal_service.extract(
        Path(fpath),
        mime="application/pdf",
        original_filename="itinerary.pdf",
    )

    assert "Barcelona" in extracted.text
    assert "May 10" in extracted.text
    assert "240 EUR" in extracted.text


def test_extract_pdf_falls_back_when_empty(monkeypatch, tmp_path):
    """A PDF that PyMuPDF can't make sense of falls back to the byte
    heuristic instead of returning an empty string."""
    pytest = __import__("pytest")
    try:
        import fitz  # noqa: F401
    except ImportError:
        pytest.skip("fitz not installed")

    fpath = tmp_path / "blob.pdf"
    fpath.write_bytes(b"%PDF-1.4\nGarbled content with EUR 99.99 inside\n%%EOF")

    extracted = multimodal_service.extract(
        Path(fpath),
        mime="application/pdf",
        original_filename="blob.pdf",
    )

    # Either fitz reads "EUR 99.99" or the byte heuristic does — either way
    # the substring must appear in the extracted text.
    assert "EUR 99.99" in extracted.text or "99.99" in extracted.text


def test_extract_pdf_includes_links(tmp_path):
    pytest = __import__("pytest")
    try:
        import fitz  # type: ignore
    except ImportError:
        pytest.skip("fitz not installed")

    fpath = tmp_path / "with-link.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 80), "See booking", fontsize=12)
    page.insert_link(
        {
            "kind": fitz.LINK_URI,
            "from": fitz.Rect(50, 70, 200, 90),
            "uri": "https://example.com/booking/12345",
        }
    )
    doc.save(str(fpath))
    doc.close()

    extracted = multimodal_service.extract(
        Path(fpath),
        mime="application/pdf",
        original_filename="with-link.pdf",
    )

    assert "https://example.com/booking/12345" in extracted.text
