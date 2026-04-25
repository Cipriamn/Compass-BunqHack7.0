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
