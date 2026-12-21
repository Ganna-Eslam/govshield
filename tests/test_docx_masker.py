"""DOCX masking: every place Word keeps text is masked, metadata is scrubbed, and anything
that cannot be cleaned stops the file (fail-closed)."""
import io
import os
import sys
import zipfile

import pytest

docx = pytest.importorskip("docx")
from docx.oxml.ns import qn                   # noqa: E402
from docx.oxml import OxmlElement             # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))
from docx_masker import DocxBlocked, protect_docx_bytes   # noqa: E402
import pipeline                                           # noqa: E402
from policy_engine import Policy                          # noqa: E402

NID = "29801011234567"
PHONE = "01012345678"
EMAIL = "ahmed.test@example.com"


def save(d) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def all_text(raw: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return "\n".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist()
                         if not n.startswith("word/media/"))


def rich_doc() -> bytes:
    d = docx.Document()
    d.core_properties.author = "Ahmed Secret Author"
    d.core_properties.title = f"ملف {NID}"
    d.core_properties.keywords = PHONE
    d.add_paragraph(f"الرقم القومي للمواطن {NID} وموبايله {PHONE}")
    p = d.add_paragraph("تليفون مكسور على كذا run: ")
    for part in ("010", "1234", "5678"):                  # Word often splits a number like this
        p.add_run(part).bold = True
    p.add_run(" نهاية")
    d.add_paragraph("فقرة عادية مفيهاش بيانات")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "الإيميل", EMAIL
    t.cell(1, 0).text, t.cell(1, 1).text = "الرقم", NID
    sec = d.sections[0]
    sec.header.paragraphs[0].text = f"سري - {PHONE}"
    sec.footer.paragraphs[0].text = f"للتواصل {EMAIL}"
    return save(d)


def protect(raw, **kw):
    sid = pipeline.new_session()
    return protect_docx_bytes(raw, session_id=sid, **kw), sid


# ------------------------------------------------------------------ body, tables, header, footer

def test_values_masked_everywhere_and_restorable():
    r, sid = protect(rich_doc())
    text = all_text(r.data)
    for v in (NID, PHONE, EMAIL, "01012345678"):
        assert v not in text
    assert "[[NID_" in text and "[[PHONE_" in text and "[[EMAIL_" in text
    assert "فقرة عادية مفيهاش بيانات" in text                    # untouched text stays
    assert r.counts["NID"] >= 2 and r.counts["PHONE"] >= 3

    # the AI reply holding the tokens comes back with the real values (same session vault)
    body = docx.Document(io.BytesIO(r.data)).paragraphs[0].text
    assert pipeline.restore_text(body, sid) == f"الرقم القومي للمواطن {NID} وموبايله {PHONE}"


def test_split_runs_are_joined_before_detection():
    r, _ = protect(rich_doc())
    p = docx.Document(io.BytesIO(r.data)).paragraphs[1]
    assert "[[PHONE_" in p.text and "نهاية" in p.text


def test_output_opens_and_untouched_formatting_is_kept():
    d = docx.Document()
    d.add_paragraph("عنوان").runs[0].bold = True
    d.add_paragraph(f"رقم {NID}")
    r, _ = protect(save(d))
    out = docx.Document(io.BytesIO(r.data))
    assert out.paragraphs[0].runs[0].bold is True
    assert r.paragraphs_changed == 1


# ------------------------------------------------------------------ metadata

def test_metadata_scrubbed():
    r, _ = protect(rich_doc())
    props = docx.Document(io.BytesIO(r.data)).core_properties
    assert props.author == "" and props.title == "" and props.keywords == ""
    assert "Ahmed Secret Author" not in all_text(r.data)
    assert r.metadata_scrubbed


def test_custom_properties_removed():
    raw = rich_doc()
    custom = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
              'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
              '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="Owner">'
              f'<vt:lpwstr>{NID}</vt:lpwstr></property></Properties>')
    raw = add_part(raw, "docProps/custom.xml", custom,
                   ct='<Override PartName="/docProps/custom.xml" ContentType='
                      '"application/vnd.openxmlformats-officedocument.custom-properties+xml"/>')
    r, _ = protect(raw)
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        assert "docProps/custom.xml" not in z.namelist()
        assert "custom.xml" not in z.read("[Content_Types].xml").decode()


# ------------------------------------------------------------------ comments, revisions, fields, links

def test_comments_masked_and_authors_renamed():
    d = docx.Document()
    p = d.add_paragraph("فقرة عليها تعليق")
    if not hasattr(d, "add_comment"):
        pytest.skip("python-docx without comments support")
    d.add_comment(p.runs, text=f"اتصل بالعميل على {PHONE}", author="Mona Reviewer", initials="MR")
    r, _ = protect(save(d))
    text = all_text(r.data)
    assert PHONE not in text and "Mona Reviewer" not in text and "[[PHONE_" in text


def test_tracked_deletion_removed():
    d = docx.Document()
    p = d.add_paragraph("النص الحالي ")
    dele = OxmlElement("w:del")
    dele.set(qn("w:id"), "1")
    dele.set(qn("w:author"), "Old Editor")
    run = OxmlElement("w:r")
    dt = OxmlElement("w:delText")
    dt.text = f"الرقم القديم {NID}"
    run.append(dt)
    dele.append(run)
    p._p.append(dele)
    r, _ = protect(save(d))
    text = all_text(r.data)
    assert NID not in text and "Old Editor" not in text
    assert r.deletions_removed == 1


def test_field_code_and_external_link_masked():
    d = docx.Document()
    p = d.add_paragraph("راسلني ")
    part = d.part
    rid = part.relate_to(f"mailto:{EMAIL}", docx.opc.constants.RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), rid)
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "هنا"
    run.append(t)
    h.append(run)
    p._p.append(h)
    fld = d.add_paragraph()._p
    r2 = OxmlElement("w:r")
    instr = OxmlElement("w:instrText")
    instr.text = f'HYPERLINK "mailto:{EMAIL}"'
    r2.append(instr)
    fld.append(r2)
    r, _ = protect(save(d))
    assert EMAIL not in all_text(r.data)
    assert r.links_cleared == 1


# ------------------------------------------------------------------ pictures

def test_pictures_blanked_same_size():
    from PIL import Image
    img = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(img, "PNG")
    d = docx.Document()
    d.add_picture(io.BytesIO(img.getvalue()))
    r, _ = protect(save(d))
    assert r.images_blanked == 1
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        media = [n for n in z.namelist() if n.startswith("word/media/")]
        with Image.open(io.BytesIO(z.read(media[0]))) as im:
            assert im.size == (60, 40) and im.convert("RGB").getpixel((5, 5)) == (255, 255, 255)


def test_unsupported_picture_format_refused():
    raw = add_part(rich_doc(), "word/media/image9.emf", "not really an emf")
    with pytest.raises(DocxBlocked, match="emf"):
        protect(raw)


# ------------------------------------------------------------------ refusals (fail-closed)

def test_secret_blocks_by_default():
    d = docx.Document()
    d.add_paragraph("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----")
    with pytest.raises(DocxBlocked) as e:
        protect(save(d))
    assert "MIIEow" not in str(e.value)


def test_password_removed_when_policy_says_redact():
    d = docx.Document()
    d.add_paragraph("password: Hunter2xyz")
    r, _ = protect(save(d), policy=Policy.from_json({"types": {"SECRET": "REDACT"}}))
    assert "Hunter2xyz" not in all_text(r.data)


@pytest.mark.parametrize("part, why", [
    ("word/vbaProject.bin", "macros"),
    ("word/embeddings/oleObject1.bin", "embedded objects"),
])
def test_active_content_refused(part, why):
    with pytest.raises(DocxBlocked, match=why):
        protect(add_part(rich_doc(), part, "x"))


def test_custom_xml_with_personal_values_refused():
    raw = add_part(rich_doc(), "customXml/item90.xml", f"<root><owner>{NID}</owner></root>")
    with pytest.raises(DocxBlocked, match="custom XML"):
        protect(raw)


def test_not_a_word_file_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(DocxBlocked, match="not a Word"):
        protect(buf.getvalue())


def test_broken_xml_refused():
    raw = replace_part(rich_doc(), "word/document.xml", "<w:document><broken")
    with pytest.raises(DocxBlocked, match="broken XML"):
        protect(raw)


def test_leak_check_sees_entity_encoded_copy():
    encoded = "".join(f"&#{ord(c)};" for c in NID)
    raw = add_part(rich_doc(), "customXml/item90.xml", f"<root><x>{encoded}</x></root>")
    with pytest.raises(DocxBlocked):
        protect(raw)


def test_leak_check_blocks_unprocessed_copy():
    # a copy of a value in a part the masker does not rewrite must stop the file
    raw = add_part(rich_doc(), "word/extra-notes.txt", f"backup {NID}")
    with pytest.raises(DocxBlocked, match="still found"):
        protect(raw)


# ------------------------------------------------------------------ file validator

def test_validator_accepts_docx_and_refuses_fakes():
    from guards.file_validator import validate_file_before_read
    from core.exceptions import FileValidationError, PasswordProtectedFileError
    assert validate_file_before_read("a.docx", rich_doc()) == ".docx"
    with pytest.raises(FileValidationError):
        validate_file_before_read("a.docx", b"%PDF-1.7")
    with pytest.raises(PasswordProtectedFileError):                     # encrypted or old .doc
        validate_file_before_read("a.docx", b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\0" * 600)
    xlsx = io.BytesIO()
    with zipfile.ZipFile(xlsx, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(FileValidationError, match="DOCX structure"):
        validate_file_before_read("a.docx", xlsx.getvalue())


# ------------------------------------------------------------------ helpers

def add_part(raw: bytes, name: str, content: str, ct: str | None = None) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            data = src.read(i)
            if ct and i.filename == "[Content_Types].xml":
                data = data.replace(b"</Types>", ct.encode() + b"</Types>")
            z.writestr(i, data)
        z.writestr(name, content)
    return out.getvalue()


def replace_part(raw: bytes, name: str, content: str) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            z.writestr(i, content if i.filename == name else src.read(i))
    return out.getvalue()
