"""PDF reading and writing without PyMuPDF.

PyMuPDF is AGPL-licensed: a program that ships it must offer its whole source to everyone who gets
the program. This module does what the OCR path needs with permissively licensed libraries
(pypdfium2: BSD/Apache, Pillow: HPND), so a build that leaves PyMuPDF out can still handle PDFs:

  - count pages and detect encrypted or corrupt files,
  - render every page to a picture,
  - write protected pictures back as a PDF (one picture per page, same page size, no metadata).

Every PDF takes the OCR path in such a build: the text layer is not edited, the pages are read from
their pixels and the output holds only protected pictures. When PyMuPDF IS installed the service
still uses it for PDFs with a usable text layer; GOVSHIELD_NO_PYMUPDF=1 turns that off.
"""
import os

from PIL import Image


class PdfError(Exception):
    """A short, fixed-wording reason (never the content of the file)."""


def have_pymupdf():
    if os.environ.get("GOVSHIELD_NO_PYMUPDF") == "1":
        return False
    try:
        import pymupdf  # noqa: F401
        return True
    except Exception:
        return False


def have_pdfium():
    try:
        import pypdfium2  # noqa: F401
        return True
    except Exception:
        return False


def _open(data):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(data)
    except Exception as exc:
        text = str(exc).lower()
        if "password" in text:
            raise PdfError("encrypted PDF not supported")
        raise PdfError("unreadable or corrupt PDF")


def _bytes(src):
    if isinstance(src, (bytes, bytearray)):
        return bytes(src)
    with open(src, "rb") as f:
        return f.read()


def page_count(src, max_pages=None):
    pdf = _open(_bytes(src))
    try:
        n = len(pdf)
    finally:
        pdf.close()
    if n == 0:
        raise PdfError("empty PDF")
    if max_pages is not None and n > max_pages:
        raise PdfError("too many pages")
    return n


def render_pages(src, dpi, max_pages, max_pixels):
    """Yield (RGB picture, width in points, height in points) for every page."""
    pdf = _open(_bytes(src))
    try:
        n = len(pdf)
        if n == 0:
            raise PdfError("empty PDF")
        if n > max_pages:
            raise PdfError("too many pages")
        for i in range(n):
            page = pdf[i]
            try:
                w_pt, h_pt = page.get_size()
                if int(w_pt * dpi / 72) * int(h_pt * dpi / 72) > max_pixels:
                    raise PdfError("page too large")
                img = page.render(scale=dpi / 72.0).to_pil().convert("RGB")
            finally:
                page.close()
            yield img, float(w_pt), float(h_pt)
    finally:
        pdf.close()


def images_to_pdf(images, dst, dpi):
    """Write the pictures as the pages of a PDF at `dst`: page size = picture size at `dpi`."""
    pics = [im.convert("RGB") for im in images]
    if not pics:
        raise PdfError("no pages")
    pics[0].save(dst, "PDF", save_all=True, append_images=pics[1:], resolution=float(dpi),
                 quality=95, title="", author="", subject="", keywords="", creator="", producer="")


def images_to_pdf_bytes(images, dpi, quality=95, scale=1.0, gray=False):
    """Like images_to_pdf but returns the bytes, with a quality/scale/grayscale knob so a result can be
    fitted to a size budget."""
    import io
    pics = []
    for im in images:
        if scale != 1.0:
            im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))))
        pics.append(im.convert("L" if gray else "RGB"))
    if not pics:
        raise PdfError("no pages")
    buf = io.BytesIO()
    pics[0].save(buf, "PDF", save_all=True, append_images=pics[1:], resolution=float(dpi) * scale,
                 quality=int(quality), title="", author="", subject="", keywords="", creator="", producer="")
    return buf.getvalue()
