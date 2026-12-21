"""DOCX masking: every piece of text in a Word file goes through the same pipeline as typed text.

What is covered
- body paragraphs and tables, headers, footers, footnotes, endnotes, comments, glossary
- field codes (w:instrText, w:fldSimple) and picture alt text
- tracked deletions are removed (they still hold the old text); comment / revision authors are renamed
- external link targets (mailto:, http...) are replaced by "#" when they hold a personal value
- metadata: author, last modified by, title, subject, keywords, company, manager, custom properties
- pictures are replaced by blank pictures of the same size and format

What is refused (DocxBlocked, nothing is produced)
- a secret the policy says BLOCK, or any value the pipeline cannot clean (fail-closed)
- macros, embedded objects / OLE, alternative-format chunks
- a picture format that cannot be blanked safely (EMF, WMF, SVG, ...)
- custom XML data that holds a personal value
- a masked value still found anywhere in the output (final check)

Limits
- a paragraph that had a value masked is rewritten into its first run: bold/colour changes
  inside that one paragraph are lost; untouched paragraphs keep their formatting exactly.
- the token map lives in the pipeline session (RAM only), like typed text.
"""
from __future__ import annotations

import html
import io
import os
import re
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from lxml import etree

_base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # privacy-engine/
for _sub in ("", "detection", "masking", "validation", "policy", "vault", "files"):
    _p = os.path.join(_base, _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
_W = "{%s}" % W

CONTENT_PART = re.compile(
    r"^word/(document|header\d*|footer\d*|comments|footnotes|endnotes|glossary/document)\.xml$")
REFUSED_PARTS = (
    ("word/vbaProject.bin", "macros"),
    ("word/embeddings/", "embedded objects"),
    ("word/activeX/", "ActiveX controls"),
)
ALT_CHUNK_REL = "/aFChunk"
BLANKABLE = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".gif": "GIF", ".bmp": "BMP"}
MIN_CHECK_LEN = 4                        # shorter values (CVV) would false-match random XML
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False,
                          remove_blank_text=False)
_HAS_WORD = re.compile(r"[\w@]", re.UNICODE)


class DocxBlocked(RuntimeError):
    """A short reason. It never holds a value from the file."""


@dataclass
class DocxResult:
    data: bytes = field(repr=False)
    counts: Counter                       # detected type -> number of values masked
    paragraphs_changed: int
    images_blanked: int
    links_cleared: int
    deletions_removed: int
    metadata_scrubbed: list[str]
    session_id: str | None


# ------------------------------------------------------------------ the text pipeline

def _default_protect(session_id, policy):
    import file_masker
    import pipeline

    def protect(text):
        return pipeline.protect_verbose(text, session_id=session_id, policy=policy,
                                        extra_detectors=[file_masker.find_addresses],
                                        adjust=file_masker._trim_addresses)
    return protect


class _Masker:
    """Runs text through protect(), counts what was found, remembers the values for the leak check."""

    def __init__(self, protect):
        self.protect = protect
        self.counts: Counter = Counter()
        self.values: set[str] = set()

    def __call__(self, text: str, where: str) -> str:
        if not text or not _HAS_WORD.search(text):
            return text
        r = self.protect(text)
        if r.get("status") != "protected":
            raise DocxBlocked(f"{where}: {r.get('reason', 'blocked by policy')}")
        for d in r.get("dets", []):
            self.counts[d.type] += 1
            v = d.value.strip()
            if len(v) >= MIN_CHECK_LEN:
                self.values.add(v)
        return r["safe_text"]


# ------------------------------------------------------------------ Word XML parts

def _own_paragraph(node):
    p = node.getparent()
    while p is not None and p.tag != _W + "p":
        p = p.getparent()
    return p


def _mask_paragraphs(root, mask: _Masker, where: str) -> int:
    changed = 0
    for p in root.iter(_W + "p"):
        ts = [t for t in p.iter(_W + "t") if _own_paragraph(t) is p]
        if not ts:
            continue
        text = "".join(t.text or "" for t in ts)
        safe = mask(text, where)
        if safe == text:
            continue
        ts[0].text = safe
        ts[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        for t in ts[1:]:
            t.text = ""
        changed += 1
    return changed


def _mask_word_part(xml: bytes, mask: _Masker, name: str, stats: dict) -> bytes:
    root = etree.fromstring(xml, _PARSER)

    # tracked deletions and moved-away text still carry the old words
    for tag in ("del", "moveFrom"):
        for el in list(root.iter(_W + tag)):
            el.getparent().remove(el)
            stats["deletions"] += 1
    for el in root.iter(_W + "delText"):               # deletion inside a run property change
        el.text = ""

    # who wrote a comment or a revision
    for el in root.iter():
        for attr in (_W + "author", _W + "initials"):
            if el.get(attr):
                el.set(attr, "GovShield" if attr.endswith("author") else "GS")

    stats["paragraphs"] += _mask_paragraphs(root, mask, name)

    for el in root.iter(_W + "instrText"):             # field codes: HYPERLINK "mailto:..."
        el.text = mask(el.text or "", name)
    for el in root.iter(_W + "fldSimple"):
        if el.get(_W + "instr"):
            el.set(_W + "instr", mask(el.get(_W + "instr"), name))
    for el in root.iter("{%s}docPr" % WP):              # picture alt text
        for attr in ("descr", "title", "name"):
            if el.get(attr):
                el.set(attr, mask(el.get(attr), name))

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _mask_rels(xml: bytes, mask: _Masker, name: str, stats: dict) -> bytes:
    root = etree.fromstring(xml, _PARSER)
    for rel in root.iter("{%s}Relationship" % PKG_REL):
        if rel.get("Type", "").endswith(ALT_CHUNK_REL):
            raise DocxBlocked("documents with embedded alternative-format chunks are not supported")
        if rel.get("TargetMode") == "External":
            target = rel.get("Target", "")
            if mask(target, name) != target:
                rel.set("Target", "#")
                stats["links"] += 1
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# ------------------------------------------------------------------ metadata

_CORE_CLEAN = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               b'<cp:coreProperties xmlns:cp="%s" xmlns:dc="http://purl.org/dc/elements/1.1/" '
               b'xmlns:dcterms="http://purl.org/dc/terms/" '
               b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>' % CP.encode())
_APP_DROP = ("Company", "Manager", "HyperlinkBase", "Template")


def _clean_app(xml: bytes) -> bytes:
    root = etree.fromstring(xml, _PARSER)
    for tag in _APP_DROP:
        for el in list(root.iter("{%s}%s" % (EP, tag))):
            el.getparent().remove(el)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _drop_from_package(files: dict, part: str) -> None:
    """Remove a part plus its content-type override and its package relationship."""
    files.pop(part, None)
    ct = etree.fromstring(files["[Content_Types].xml"], _PARSER)
    for o in list(ct.iter("{%s}Override" % CT)):
        if o.get("PartName") == "/" + part:
            ct.remove(o)
    files["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone=True)
    if "_rels/.rels" in files:
        rels = etree.fromstring(files["_rels/.rels"], _PARSER)
        for r in list(rels.iter("{%s}Relationship" % PKG_REL)):
            if r.get("Target", "").lstrip("/") == part:
                rels.remove(r)
        files["_rels/.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)


# ------------------------------------------------------------------ pictures

def _blank_picture(data: bytes, fmt: str) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        size = im.size
        if size[0] * size[1] > 40_000_000:
            raise DocxBlocked("a picture in this document is too large")
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, fmt)
    return out.getvalue()


# ------------------------------------------------------------------ main entry

def protect_docx_bytes(raw: bytes, protect=None, session_id: str | None = None, policy=None) -> DocxResult:
    """Mask a .docx given as bytes. The caller runs guards.file_validator first (size, bombs)."""
    if protect is None:
        import pipeline
        if session_id is None:
            session_id = pipeline.new_session()
        protect = _default_protect(session_id, policy)
    mask = _Masker(protect)

    try:
        zin = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise DocxBlocked("the Word file is corrupted") from None
    with zin:
        infos = zin.infolist()
        names = [i.filename for i in infos]
        files = {i.filename: zin.read(i) for i in infos}

    if "word/document.xml" not in files or "[Content_Types].xml" not in files:
        raise DocxBlocked("this is not a Word (.docx) document")
    for prefix, what in REFUSED_PARTS:
        if any(n == prefix or n.startswith(prefix) for n in names):
            raise DocxBlocked(f"documents with {what} are not supported")

    stats = {"paragraphs": 0, "deletions": 0, "links": 0, "images": 0}
    scrubbed: list[str] = []
    try:
        for name in names:
            low = name.lower()
            if CONTENT_PART.match(name):
                files[name] = _mask_word_part(files[name], mask, name, stats)
            elif low.endswith(".rels"):
                files[name] = _mask_rels(files[name], mask, name, stats)
            elif low.startswith("word/media/"):
                fmt = BLANKABLE.get(os.path.splitext(low)[1])
                if fmt is None:
                    raise DocxBlocked(f"picture format {os.path.splitext(low)[1] or '?'} in a Word file "
                                      "is not supported")
                files[name] = _blank_picture(files[name], fmt)
                stats["images"] += 1
            elif low.startswith("customxml/item") and low.endswith(".xml") and "props" not in low:
                text = " ".join(etree.fromstring(files[name], _PARSER).itertext())
                if mask(text, name) != text:
                    raise DocxBlocked("custom XML data inside the document holds personal values")
    except etree.XMLSyntaxError:
        raise DocxBlocked("the Word file has a broken XML part") from None
    except DocxBlocked:
        raise
    except (OSError, ValueError):
        raise DocxBlocked("a part of the Word file could not be read") from None

    if "docProps/core.xml" in files:
        files["docProps/core.xml"] = _CORE_CLEAN
        scrubbed.append("core properties (author, title, subject, keywords)")
    if "docProps/app.xml" in files:
        files["docProps/app.xml"] = _clean_app(files["docProps/app.xml"])
        scrubbed.append("company / manager / template")
    if "docProps/custom.xml" in files:
        _drop_from_package(files, "docProps/custom.xml")
        scrubbed.append("custom properties")
    if "word/people.xml" in files:                      # names and e-mails of everyone who commented
        people = etree.fromstring(files["word/people.xml"], _PARSER)
        for child in list(people):
            people.remove(child)
        files["word/people.xml"] = etree.tostring(people, xml_declaration=True, encoding="UTF-8",
                                                  standalone=True)
        scrubbed.append("comment authors list")

    _leak_check(files, mask.values)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in [n for n in names if n in files]:
            zout.writestr(name, files[name])
    return DocxResult(out.getvalue(), mask.counts, stats["paragraphs"], stats["images"], stats["links"],
                      stats["deletions"], scrubbed, session_id)


def _leak_check(files: dict, values: set[str]) -> None:
    """Fail-closed: no value that was masked may still be in any part of the output."""
    if not values:
        return
    for name, data in files.items():
        if name.lower().startswith("word/media/"):
            continue
        text = html.unescape(data.decode("utf-8", errors="ignore"))   # &#1575; and &amp; too
        plain = re.sub(r"<[^>]+>", "", text)            # also catch a value split only by tags
        for v in values:
            if v in text or v in plain:
                raise DocxBlocked(f"a masked value was still found in {name}; the file was not produced")
