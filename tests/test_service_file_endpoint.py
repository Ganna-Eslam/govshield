"""The file endpoint of the local service: POST /api/v1/protect/file.

Run from the repo root:  py -m pytest tests/test_service_file_endpoint.py -q
The NER models are off (tests/conftest.py), so this runs offline and fast.
The OCR cases only assert the routing: without Tesseract they must say so
plainly, and with it they must produce tokens.
"""
import base64
import importlib.util
import io
import os
import re
import sys

import pymupdf
import pytest
from fastapi.testclient import TestClient

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

os.environ.setdefault("GOVSHIELD_TOKEN", "test-token")

_spec = importlib.util.spec_from_file_location(
    "govshield_local_service", os.path.join(SERVICE_DIR, "main.py"))
_service = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_service)

TOKEN = _service.TOKEN   # the token this module actually loaded (another test file may have set its own first)
HEADERS = {"x-govshield-token": TOKEN}
client = TestClient(_service.app)

TOKEN_RE = re.compile(r"\[\[[A-Z][A-Z0-9_]{0,40}\]\]")


def post_file(content, name="notes.txt", mime="text/plain", token=TOKEN, session_id="s-1"):
    headers = {"x-govshield-token": token} if token is not None else {}
    return client.post(
        "/api/v1/protect/file",
        files={"file": (name, content, mime)},
        data={"session_id": session_id, "mode": "token"},
        headers=headers,
    )


def protected(resp):
    body = resp.json()
    assert body["status"] == "protected", body
    return base64.b64decode(body["bytes_b64"]), body


def tokens_in(text):
    return TOKEN_RE.findall(text)


def make_text_pdf(*lines):
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((72, 72 + 18 * i), line)
    raw = doc.tobytes()
    doc.close()
    return raw


def make_image_only_pdf():
    """A page with no text layer, i.e. a scan."""
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), False)
    pix.set_rect(pix.irect, (250, 250, 250))
    page.insert_image(pymupdf.Rect(72, 72, 300, 220), pixmap=pix)
    raw = doc.tobytes()
    doc.close()
    return raw


def render_png(width, height, *lines, dpi=200):
    """A picture drawn by pymupdf, so the test needs no font files."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    for x, y, size, text in lines:
        page.insert_text((x, y), text, fontsize=size)
    png = page.get_pixmap(dpi=dpi).tobytes("png")
    doc.close()
    return png


def make_webp(*lines, size=(300, 110), quality=90):
    """A picture in the format ChatGPT actually sends, WebP."""
    from PIL import Image
    png = render_png(size[0], size[1], *lines)
    im = Image.open(io.BytesIO(png))
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=quality)
    return buf.getvalue()


# 8x8, two frames: enough to prove an animation is refused, small enough to sit here.
ANIMATED_WEBP = base64.b64decode(
    "UklGRsAAAABXRUJQVlA4WAoAAAASAAAABwAABwAAQU5JTQYAAAD/////AABBTk1GRgAAAAAAAAAAAAcAAAcA"
    "APQBAABWUDggLgAAAJABAJ0BKggACAACwEwloAJ0ugADmAD+7nZ/8W0joVOr/7aH/60P/1of9KAAAABBTk1G"
    "RgAAAAAAAAAAAAcAAAcAAPQBAABWUDggLgAAAJABAJ0BKggACAACwEwloAJ0ugADmAD+7nZ/8W0joVOr/7aH"
    "/60P/1of9KAAAAA=")


def make_pdf_with_picture(png, rect=(72, 120, 372, 230)):
    """A PDF with a usable text layer and a picture embedded in it."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Employee record")
    page.insert_text((72, 90), "Phone 01099998888")
    page.insert_image(pymupdf.Rect(*rect), stream=png)
    raw = doc.tobytes()
    doc.close()
    return raw


def pictures(raw):
    """The bytes of every picture embedded in a PDF, in page order."""
    doc = pymupdf.open(stream=raw, filetype="pdf")
    out = [doc.extract_image(info[0])["image"] for page in doc for info in page.get_images(full=True)]
    doc.close()
    return out


# ---------------------------------------------------------------- text files

def test_phone_is_tokenised_and_gone():
    out, body = protected(post_file("كلمني على 01012345678 بكرة\n".encode("utf-8")))
    text = out.decode("utf-8")
    assert "01012345678" not in text
    assert "01012345678" in body["mapping"].values()
    assert tokens_in(text)
    assert body["kind"] == "text"
    assert body["mime_type"] == "text/plain"


def test_arabic_name_is_tokenised():
    out, _ = protected(post_file("الاسم: محمد\n".encode("utf-8")))
    assert any(t.startswith("[[PERSON_") for t in tokens_in(out.decode("utf-8")))


def test_same_value_twice_gets_one_token():
    out, body = protected(post_file("اتصل على 01012345678، وبعدها 01012345678 تاني\n".encode("utf-8")))
    toks = tokens_in(out.decode("utf-8"))
    assert len(body["mapping"]) == 1, body["mapping"]
    assert len(set(toks)) == 1 and toks.count(toks[0]) == 2, toks


def test_value_repeated_across_chunks_gets_one_token():
    filler = "سطر عادي من غير بيانات حساسة\n" * 400        # forces several chunks
    raw = ("البداية 01012345678\n" + filler + "والنهاية 01012345678\n").encode("utf-8")
    out, body = protected(post_file(raw))
    text = out.decode("utf-8")
    assert len(body["mapping"]) == 1, body["mapping"]
    token = list(body["mapping"])[0]
    assert text.count(token) == 2, "the second occurrence was not replaced"
    assert "01012345678" not in text


def test_csv_keeps_its_shape_and_gets_tokens():
    raw = "name,phone\nمحمد,01012345678\nسارة,01112345678\n".encode("utf-8")
    out, body = protected(post_file(raw, name="people.csv", mime="text/csv"))
    text = out.decode("utf-8")
    lines = text.splitlines()
    assert len(lines) == 3, lines
    assert "01012345678" not in text and "01112345678" not in text
    assert len(body["mapping"]) >= 2
    assert lines[0] == "name,phone"
    assert all(line.count(",") == 1 for line in lines), lines


def test_utf8_bom_is_accepted():
    raw = b"\xef\xbb\xbf" + "رقم 01012345678\n".encode("utf-8")
    out, body = protected(post_file(raw))
    assert "01012345678" not in out.decode("utf-8")
    assert any("UTF-8-BOM" in n for n in body["notes"]), body["notes"]


def test_clean_text_has_no_tokens():
    out, body = protected(post_file("لا يوجد هنا أي رقم أو اسم\n".encode("utf-8")))
    assert tokens_in(out.decode("utf-8")) == []
    assert body["mapping"] == {}
    assert body["detections_count"] == 0


def test_mapping_reaches_the_restore_endpoint():
    out, body = protected(post_file("رقمه 01012345678\n".encode("utf-8"), session_id="s-restore"))
    token = list(body["mapping"])[0]
    r = client.post("/api/v1/restore/response",
                    json={"session_id": "s-restore", "text": "الرقم هو " + token},
                    headers=HEADERS)
    assert r.json()["text"] == "الرقم هو 01012345678"


def test_octet_stream_text_is_treated_as_text():
    body = post_file("phone 01012345678\n".encode("utf-8"), name="notes.txt",
                     mime="application/octet-stream").json()
    assert body["status"] == "protected", body
    assert "01012345678" in body["mapping"].values()


# ---------------------------------------------------------------- spreadsheet

def test_xlsx_is_masked_with_tokens():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "رواتب_محمد"
    ws.append(["Name", "Phone"])
    ws.append(["محمد", "01012345678"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()

    out, body = protected(post_file(buf.getvalue(), name="people.xlsx",
                                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    assert body["kind"] == "xlsx"
    assert body["mapping"], "no tokens for the spreadsheet"
    assert body["mime_type"].endswith("spreadsheetml.sheet")

    check = openpyxl.load_workbook(io.BytesIO(out))
    assert check.sheetnames == ["Sheet_1"], check.sheetnames
    values = [c.value for row in check["Sheet_1"].iter_rows() for c in row]
    assert "01012345678" not in [str(v) for v in values], values
    check.close()


# ---------------------------------------------------------------- pdf

def test_text_pdf_is_rebuilt_with_tokens():
    raw = make_text_pdf("Employee record", "Phone 01012345678", "Name: Mohamed Ali")
    out, body = protected(post_file(raw, name="record.pdf", mime="application/pdf"))
    assert body["kind"] == "pdf_text"
    assert body["mapping"], "no tokens in the PDF"
    text = "".join(page.get_text("text") for page in pymupdf.open(stream=out, filetype="pdf"))
    assert "01012345678" not in text
    assert tokens_in(text), text


def test_scanned_pdf_routes_to_ocr():
    import ocr_engine
    ready, _reason = ocr_engine.ocr_ready()
    out = post_file(make_image_only_pdf(), name="scan.pdf", mime="application/pdf").json()
    if not ready:
        assert out["status"] == "blocked"
        assert "OCR" in out["reason"], out["reason"]
    else:
        assert out["status"] in ("protected", "blocked")


def test_image_routes_to_ocr():
    import ocr_engine
    ready, _reason = ocr_engine.ocr_ready()
    png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 128)
    out = post_file(png, name="scan.png", mime="image/png").json()
    if not ready:
        assert out["status"] == "blocked"
        assert "OCR" in out["reason"], out["reason"]


# ------------------------------------------------------- pictures inside a PDF
# A text layer says nothing about what is printed on the pictures in it. Each
# picture goes through the same engine as an uploaded image, a picture with
# nothing in it keeps its bytes, and a picture that cannot be protected refuses
# the whole file.

def test_a_picture_in_a_text_pdf_is_masked_too():
    png = render_png(300, 110, (20, 40, 14, "Employee ID copy"), (20, 85, 22, "Tel 01012345678"))
    raw = make_pdf_with_picture(png)
    body = post_file(raw, name="mixed.pdf", mime="application/pdf").json()
    if body["status"] == "blocked":       # no OCR on this machine: fail closed, say why
        assert "picture" in body["reason"].lower(), body["reason"]
        return
    assert body["status"] == "protected", body
    out = base64.b64decode(body["bytes_b64"])
    assert body["kind"] == "pdf_text", "a usable text layer must not be rasterised"
    assert pictures(out) != pictures(raw), "the picture went out exactly as it came in"
    assert "01012345678" in body["mapping"].values(), body["mapping"]
    assert "01099998888" in body["mapping"].values(), body["mapping"]
    text = "".join(page.get_text("text") for page in pymupdf.open(stream=out, filetype="pdf"))
    assert "01099998888" not in text and tokens_in(text), text


def test_a_picture_with_nothing_in_it_keeps_its_bytes():
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=80)
    page.draw_rect(pymupdf.Rect(20, 20, 80, 60), color=(0.1, 0.3, 0.7), fill=(0.1, 0.3, 0.7))
    page.draw_line(pymupdf.Point(100, 40), pymupdf.Point(180, 40), color=(0.1, 0.3, 0.7), width=6)
    png = page.get_pixmap(dpi=200).tobytes("png")
    doc.close()
    body = post_file(make_pdf_with_picture(png), name="logo.pdf", mime="application/pdf").json()
    if body["status"] == "blocked":
        assert "picture" in body["reason"].lower(), body["reason"]
        return
    assert body["status"] == "protected", body
    assert pictures(base64.b64decode(body["bytes_b64"])) == pictures(
        make_pdf_with_picture(png)), "a picture with nothing sensitive in it must not be re-encoded"


def test_a_picture_too_small_to_hold_a_value_is_never_opened():
    png = render_png(40, 20, (2, 14, 9, "01012345678"), dpi=72)
    raw = make_pdf_with_picture(png, rect=(72, 120, 112, 140))
    body = post_file(raw, name="tiny.pdf", mime="application/pdf").json()
    assert body["status"] == "protected", body
    assert pictures(base64.b64decode(body["bytes_b64"])) == pictures(raw)


# ---------------------------------------------------------------- webp pictures
# ChatGPT re-encodes an uploaded picture to WebP before the PUT the extension
# intercepts, so WebP is what this path actually sees. It has to come back as WebP,
# and an animation must never be half masked.

def test_a_webp_picture_is_masked_and_stays_webp():
    webp = make_webp((20, 40, 14, "Employee ID copy"), (20, 85, 22, "Tel 01012345678"))
    body = post_file(webp, name="card.webp", mime="image/webp").json()
    if body["status"] == "blocked":
        assert "OCR" in body["reason"], body["reason"]
        return
    assert body["status"] == "protected", body
    out = base64.b64decode(body["bytes_b64"])
    assert body["mime_type"] == "image/webp", body["mime_type"]
    assert out[:4] == b"RIFF" and out[8:12] == b"WEBP", out[:16]
    assert out != webp, "the picture went out exactly as it came in"
    assert "01012345678" in body["mapping"].values(), body["mapping"]


def test_a_masked_webp_keeps_the_original_length():
    # The image upload flow declares the picture's size before the bytes are sent and
    # never restates it, so a masked picture of a different length fails at the server.
    webp = make_webp((20, 40, 14, "Employee ID copy"), (20, 85, 22, "Tel 01012345678"))
    body = post_file(webp, name="card.webp", mime="image/webp").json()
    if body["status"] == "blocked":
        assert "OCR" in body["reason"], body["reason"]
        return
    out = base64.b64decode(body["bytes_b64"])
    assert len(out) == len(webp), "masked %d bytes for a %d-byte original" % (len(out), len(webp))
    assert out[:4] == b"RIFF" and out[8:12] == b"WEBP", out[:16]
    assert int.from_bytes(out[4:8], "little") == len(out) - 8, "RIFF size field is wrong"
    from PIL import Image
    assert Image.open(io.BytesIO(out)).size == Image.open(io.BytesIO(webp)).size


def test_an_animated_webp_is_refused_instead_of_half_masked():
    body = post_file(ANIMATED_WEBP, name="anim.webp", mime="image/webp").json()
    assert body["status"] == "blocked", body
    assert "animated" in body["reason"].lower(), body["reason"]


# ---------------------------------------------------------------- refusals

PEM = (b"-----BEGIN RSA PRIVATE KEY-----\n"
       b"MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj\n"
       b"-----END RSA PRIVATE KEY-----\n")


def test_plain_secret_is_removed_and_the_file_continues():
    out, body = protected(post_file("password: Hunter2xyz\nرقم 01012345678\n".encode("utf-8")))
    text = out.decode("utf-8")
    assert "Hunter2xyz" not in text and "[[SECRET_REMOVED]]" in text, text
    assert "Hunter2xyz" not in " ".join(body["mapping"].values()), "a secret must never be stored"
    assert "01012345678" in body["mapping"].values()      # the phone still comes back


def test_plain_secret_in_a_csv_cell_is_removed():
    raw = "name,notes\nAhmed,password: Hunter2xyz\n".encode("utf-8")
    out, body = protected(post_file(raw, name="people.csv", mime="text/csv"))
    assert "Hunter2xyz" not in out.decode("utf-8")
    assert "Hunter2xyz" not in " ".join(body["mapping"].values())


def test_private_key_blocks_the_file():
    body = post_file(PEM).json()
    assert body["status"] == "blocked" and body["outbound_allowed"] is False
    assert "key" in body["reason"].lower()


def test_zip_members_are_masked():
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "01012345678")
    out, _body = protected(post_file(buf.getvalue(), name="bundle.zip", mime="application/zip"))
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        assert b"01012345678" not in zf.read("file_1.txt")


@pytest.mark.parametrize("mime", ["application/zip", "application/x-zip-compressed",
                                  "application/octet-stream"])
def test_zip_without_a_name_is_opened(mime):
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "01012345678")
    out, body = protected(post_file(buf.getvalue(), name="upload", mime=mime))
    assert body["kind"] == "zip"
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        assert b"01012345678" not in zf.read("file_1.txt")


def test_sql_password_column_is_removed():
    sql = b"INSERT INTO u (phone, password) VALUES ('01012345678', 'Abc@12345');"
    out, _body = protected(post_file(sql, name="d.sql", mime="application/sql"))
    assert b"Abc@12345" not in out and b"01012345678" not in out


def test_eml_base64_body_is_masked():
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"] = "call 01012345678"
    msg.set_content("phone 01112345678", cte="base64")
    out, _body = protected(post_file(msg.as_bytes(), name="m.eml", mime="message/rfc822"))
    assert b"01012345678" not in out and b"01112345678" not in out


def test_old_excel_is_refused():
    body = post_file(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64,
                     name="old.xls", mime="application/vnd.ms-excel").json()
    assert body["status"] == "blocked"
    assert "excel" in body["reason"].lower()


def test_empty_file_is_refused():
    body = post_file(b"").json()
    assert body["status"] == "blocked"
    assert "empty" in body["reason"].lower()


def test_oversized_file_is_refused():
    body = post_file(b"a" * (25 * 1024 * 1024 + 1)).json()
    assert body["status"] == "blocked"
    assert "limit" in body["reason"].lower()


def test_unknown_encoding_is_refused():
    body = post_file("رقم 01012345678\n".encode("utf-16")).json()
    assert body["status"] == "blocked"


# ---------------------------------------------------------------- auth / shape

def test_wrong_token_is_401():
    assert post_file(b"hi", token="wrong").status_code == 401


def test_missing_token_is_401():
    assert post_file(b"hi", token=None).status_code == 401


def test_session_id_is_required():
    r = client.post("/api/v1/protect/file",
                    files={"file": ("a.txt", b"hi", "text/plain")},
                    headers=HEADERS)
    assert r.status_code == 422


# ---------------------------------------------------------------- stability
# The leak check re-reads the masked text. It must give the same answer for the
# same file every time, and it must not mistake a token for the value it stands
# for: [[EMPLOYEE_ID_E269]] sits right after "Employee ID" and looks like an
# employee number to that recognizer, so the same file used to be refused or
# accepted depending on which random characters the token drew.

def test_same_file_gives_the_same_bytes_every_time():
    raw = ("Employee ID: EMP-4471\nPhone: 01012345678\nالاسم: محمد\n"
           "Tax ID: 123-456-789\n").encode("utf-8")
    outs = set()
    for _ in range(6):
        out, _body = protected(post_file(raw))
        outs.add(out)
    assert len(outs) == 1, "the same file must mask to the same bytes every time"


def test_a_token_is_never_read_back_as_a_value():
    raw = ("Employee ID: EMP-4471\nTax ID: 123-456-789\n"
           "Phone Number: 01012345678\n").encode("utf-8")
    for _ in range(10):
        out, body = protected(post_file(raw))
        text = out.decode("utf-8")
        for original in ("EMP-4471", "123-456-789", "01012345678"):
            assert original not in text
        assert body["mapping"], body


def test_masked_text_restores_exactly():
    import file_protect as fp
    raw = ("Employee ID: EMP-4471\nPhone: 01012345678\nIBAN: EG380019000500000000263180002\n"
           "الاسم: محمد علي\n").encode("utf-8")
    out, body = protected(post_file(raw))
    mapping = body["mapping"]
    restored = out.decode("utf-8")
    for token, value in mapping.items():
        restored = restored.replace(token, value)
    assert restored == raw.decode("utf-8"), "restore must give the file back unchanged"
    assert fp is not None


# ---------------------------------------------------------------- token exemption
# The leak check blanks the tokens this operation minted, and nothing else. Text
# that merely looks like a token and came inside the file must stay readable to
# the detectors, or a crafted file could hide a value behind that shape.

def test_neutralize_blanks_only_this_operations_tokens():
    import file_protect as fp
    mapping = {"[[PHONE_A1B2]]": "01012345678"}
    safe = "a [[PHONE_A1B2]] b [[PHONE_9999]] c"
    probe = fp._neutralize(safe, mapping)
    assert "[[PHONE_A1B2]]" not in probe, "our own token must be blanked"
    assert "[[PHONE_9999]]" in probe, "a token we never minted must stay readable"
    assert len(probe) == len(safe), "blanking must keep every offset"


def assert_no_clear_value(raw, secret):
    body = post_file(raw).json()
    if body["status"] == "protected":
        out = base64.b64decode(body["bytes_b64"]).decode("utf-8")
        assert secret not in out, out
        assert secret in body["mapping"].values(), body["mapping"]
    else:
        assert secret not in body["reason"], body["reason"]


def test_value_inside_a_token_shaped_string_is_still_caught():
    assert_no_clear_value(b"Employee ID: [[EMPLOYEE_ID_4471]]\n", "4471")


def test_value_beside_a_token_shaped_string_is_still_caught():
    assert_no_clear_value("تقرير [[PERSON_1111]] وتليفون 01012345678\n".encode("utf-8"),
                          "01012345678")


def test_a_foreign_token_shape_does_not_hide_a_national_id():
    body = post_file(b"[[NID_29801011234567]]\n").json()
    assert body["status"] == "protected", body
    out = base64.b64decode(body["bytes_b64"]).decode("utf-8")
    assert "29801011234567" not in out, out


def test_refusal_reason_carries_no_value():
    body = post_file(PEM).json()
    assert body["status"] == "blocked", body
    assert "MIIEvQ" not in body["reason"], body["reason"]
    assert "7VJTUt9Us8cKj" not in body["reason"], body["reason"]


def test_typed_text_does_not_hide_behind_a_token_shape():
    from pipeline import protect
    r = protect("Employee ID: [[EMPLOYEE_ID_4471]]")
    if r["status"] == "protected":
        assert "4471" not in r["safe_text"], r["safe_text"]
    else:
        assert "4471" not in r["reason"], r["reason"]


def test_typed_text_refusal_carries_no_value():
    from pipeline import protect
    r = protect("password: hunter2-Secret-Value")
    assert r["status"] == "blocked", r
    assert "hunter2" not in r["reason"], r["reason"]


def test_pptx_text_is_masked_and_a_picture_is_kept():
    import zipfile
    from PIL import Image
    pic = io.BytesIO()
    Image.new("RGB", (40, 40), "red").save(pic, "PNG")      # too small for OCR
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("ppt/presentation.xml", "<p/>")
        zf.writestr("ppt/slides/slide1.xml", "<a:p><a:t>0101</a:t><a:t>2345678</a:t></a:p>")
        zf.writestr("ppt/media/image1.png", pic.getvalue())
    mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    out, _body = protected(post_file(buf.getvalue(), name="deck.pptx", mime=mime))
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("ppt/slides/slide1.xml")
        assert b"0101" not in xml and b"2345678" not in xml
        assert "ppt/media/image1.png" in zf.namelist()