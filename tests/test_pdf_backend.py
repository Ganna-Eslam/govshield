"""PDFs without PyMuPDF (AGPL): pypdfium2 reads the pages, Pillow writes the result."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("local-service", "privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

pytest.importorskip("pypdfium2")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import pdf_backend  # noqa: E402

FONT_PATHS = ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
FONT = next((p for p in FONT_PATHS if os.path.exists(p)), None)


def _page(text):
    img = Image.new("RGB", (1000, 400), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 150), text, font=ImageFont.truetype(FONT, 40), fill="black")
    return img


def _pdf(tmp_path, texts):
    path = str(tmp_path / "in.pdf")
    pdf_backend.images_to_pdf([_page(t) for t in texts], path, 250)
    return path


def test_round_trip_keeps_pages_and_sizes(tmp_path):
    path = _pdf(tmp_path, ["one", "two"])
    assert pdf_backend.page_count(path) == 2
    pages = list(pdf_backend.render_pages(path, 250, 30, 40_000_000))
    assert len(pages) == 2
    assert abs(pages[0][1] - 1000 * 72 / 250) < 1 and abs(pages[0][2] - 400 * 72 / 250) < 1


def test_no_metadata_is_written(tmp_path):
    raw = open(_pdf(tmp_path, ["x"]), "rb").read()
    for key in (b"/Author", b"/Title", b"/Creator", b"/Producer"):
        assert key not in raw or raw.split(key)[1][:4] in (b" ()\n", b"()/", b"() >", b" () ")


def test_corrupt_and_encrypted_are_refused(tmp_path):
    with pytest.raises(pdf_backend.PdfError):
        pdf_backend.page_count(b"this is not a pdf")
    pikepdf = pytest.importorskip("pikepdf")
    enc = str(tmp_path / "enc.pdf")
    doc = pikepdf.new()
    doc.add_blank_page()
    doc.save(enc, encryption=pikepdf.Encryption(owner="o", user="u"))
    with pytest.raises(pdf_backend.PdfError, match="encrypted"):
        pdf_backend.page_count(enc)


@pytest.mark.skipif(FONT is None, reason="no TrueType font")
def test_protect_pdf_without_pymupdf(tmp_path, monkeypatch):
    import ocr_engine
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        pytest.skip(why)
    monkeypatch.setitem(sys.modules, "pymupdf", None)      # any import of it now fails
    src = _pdf(tmp_path, ["Tel 01012345678", "nothing here"])
    dst = str(tmp_path / "out.pdf")
    vault = ocr_engine.ImageVault()
    result = ocr_engine.protect_file(src, dst, "token", vault)
    assert pdf_backend.page_count(dst) == 2
    assert "01012345678" in vault.mapping.values()
    assert result["unique_tokens"] >= 1


@pytest.mark.skipif(FONT is None, reason="no TrueType font")
def test_service_takes_every_pdf_through_ocr_without_pymupdf(tmp_path, monkeypatch):
    import file_protect
    import ocr_engine
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        pytest.skip(why)
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    raw = open(_pdf(tmp_path, ["Tel 01012345678"]), "rb").read()
    res = file_protect.protect_file_bytes(raw, "application/pdf", "token", "x.pdf")
    assert res["status"] == "protected" and res["kind"] == "pdf_ocr"
    assert res["bytes"][:4] == b"%PDF"
    assert "01012345678" in res["mapping"].values()


def test_page_cap_message_names_the_missing_pymupdf(monkeypatch):
    import file_protect
    import pdf_backend
    import ocr_engine
    monkeypatch.setattr(ocr_engine, "ocr_ready", lambda: (True, "ok"))
    monkeypatch.setattr(pdf_backend, "have_pymupdf", lambda: False)
    with pytest.raises(file_protect.Blocked) as e:
        file_protect._protect_ocr(b"%PDF-", ".pdf", file_protect.OCR_PAGE_CAP + 1)
    assert "PyMuPDF" in e.value.reason
