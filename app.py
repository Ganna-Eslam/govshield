"""
GOVSHIELD — Unified Privacy Gateway & Omnia File Protection UI.

Run from the project root:
    streamlit run app.py
"""
import csv
import html
import io
import os
import re
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

import video_tab
from ui_i18n import LANG_NAMES, LANGS, get_lang, labels, rtl_css, t

from core.config import POLICY
from core.exceptions import GovShieldError, ScannedPDFDetectedError
from guards.file_validator import validate_file_before_read
from text_pipeline.sanitizer import sanitize_text
from processors.pdf_processor import protect_pdf_bytes
from processors.txt_processor import protect_txt_bytes
from processors.xlsx_processor import protect_xlsx_bytes

# ------------------------------------------------------------------ privacy-engine imports
ROOT = Path(__file__).resolve().parent
for _p in (
    ROOT / "privacy-engine",
    ROOT / "privacy-engine" / "detection",
    ROOT / "privacy-engine" / "masking",
    ROOT / "privacy-engine" / "validation",
    ROOT / "privacy-engine" / "files",
    ROOT / "privacy-engine" / "policy",
    ROOT / "privacy-engine" / "vault",
):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

try:
    import detect as detect_mod  # noqa: E402
    import names as names_mod  # noqa: E402
    import file_masker  # noqa: E402
    import pipeline  # noqa: E402
    from detect import detect  # noqa: E402
    from mask import mask, restore  # noqa: E402
    from ner import NerRecognizer  # noqa: E402
    from policy_engine import Policy  # noqa: E402
    from session_vault import TOKEN_RE  # noqa: E402
    from validate import validate  # noqa: E402

    ENGINE_AVAILABLE = True
except ImportError:
    detect_mod = None
    names_mod = None
    file_masker = None
    pipeline = None
    detect = None
    mask = None
    restore = None
    NerRecognizer = None
    Policy = None
    validate = None
    TOKEN_RE = re.compile(r"\[\[[A-Z][A-Z_]*_[0-9A-F]+\]\]")
    ENGINE_AVAILABLE = False

# ------------------------------------------------------------------ policy limits
MAX_UPLOAD_MB = getattr(POLICY, "max_file_size_bytes", 25 * 1024 * 1024) // (1024 * 1024)
MAX_UNCOMPRESSED_MB = getattr(POLICY, "max_uncompressed_bytes", 100 * 1024 * 1024) // (1024 * 1024)
MAX_PDF_PAGES = getattr(POLICY, "max_pdf_pages", 150)
MAX_XLSX_ROWS = getattr(POLICY, "max_xlsx_rows", 100_000)
MAX_XLSX_SHEETS = getattr(POLICY, "max_xlsx_sheets", 50)

# ------------------------------------------------------------------ constants
OVERRIDE_OPTIONS = ["AUTO", "SKIP", "PERSON", "NID", "PHONE", "EMAIL",
                    "ADDRESS", "PASSWORD", "CARD", "IBAN"]
COLORS = {
    "PERSON": "#ffd54f",
    "NID": "#ff8a80",
    "PHONE": "#80d8ff",
    "LANDLINE": "#80cbc4",
    "EMAIL": "#b9f6ca",
    "CARD": "#ea80fc",
    "IBAN": "#ccff90",
    "SECRET": "#ff5252",
    "ADDRESS": "#ffab91",
}
MIME = {
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
SECRET_MODES = ("BLOCK", "REDACT")          # shown with t("secret.<mode>")
ALL_PACKS = ["core", "finance", "hr", "gov", "health"]
SAMPLES = [
    "حلل شكوى أحمد محمد، رقمه القومي 29012345678901، وتليفونه 01012345678",
    "كلمني على +201112345678 أو ahmed@gmail.com",
    "الرقم القومي ٢٩٠١٢٣٤٥٦٧٨٩٠١ والموبايل ٠١٠١٢٣٤٥٦٧٨",
    "المهندس كريم قال إن الموظفة منى اتأخرت",
    "العميل ساكن في 12 شارع التحرير الدقي الجيزة وموبايله 010-1234-5678",
    "الكارت 4111 1111 1111 1111 والحساب GB82 WEST 1234 5698 7654 32",
    "Dr. Mahmoud Abdelrahman approved the request, contact m.abdelrahman@example.com",
    "password: Hunter2xyz",
]
SAMPLE_HEADER = [
    "الاسم",
    "الرقم القومي",
    "رقم الموبايل",
    "العنوان",
    "كلمة المرور",
    "ملاحظات",
    "المرتب",
]
SAMPLE_ROWS = [
    [
        "أحمد محمد",
        "29012345678901",
        "01012345678",
        "12 شارع التحرير، الدقي، الجيزة",
        "Hunter2xyz",
        "كلمني على ahmed@gmail.com",
        "5000",
    ],
    [
        "منى سيد",
        "29512345678901",
        "010 1234 5679",
        "برج النيل كورنيش المعادي",
        "P@ss-123",
        "العميل ساكن في شارع الهرم",
        "7000",
    ],
    [
        "كريم علي",
        "29812345678901",
        "01234567890",
        "5 ش الجمهورية المنصورة",
        "abc12345",
        "مفيش ملاحظات",
        "6000",
    ],
]


# ================================================================== engine helpers
def apply_engine_settings(use_ner: bool, strict_names: bool, packs: list[str]) -> None:
    """Toggle privacy-engine options at runtime."""
    if not ENGINE_AVAILABLE:
        return
    for r in detect_mod.REGISTRY:
        if isinstance(r, NerRecognizer):
            if not hasattr(r, "_orig_model"):
                r._orig_model = r.model_name
            r.model_name = r._orig_model if use_ner else "none"
    names_mod.STRICT_NAMES = strict_names
    detect_mod.STRICT_NAMES = strict_names
    detect_mod.ENABLED_PACKS = set(packs) | {"core"}


def coded_choice(widget, label, options, state_key, key_for, **kw):
    """A radio/selectbox whose options are codes (e.g. BLOCK, REDACT) shown in the current language.

    The browser remembers a widget by the label text it showed, so after a language switch it would
    keep the old-language label. Each language gets its own widget key, and the chosen code lives in
    st.session_state[state_key], which the rest of the app reads."""
    options = list(options)
    current = st.session_state.get(state_key)
    current = current if current in options else options[0]
    value = widget(label, options, index=options.index(current), key=f"{state_key}__{get_lang()}",
                   format_func=labels(key_for), **kw)
    st.session_state[state_key] = value
    return value


def current_policy():
    if Policy is None:
        return None
    mode = st.session_state.get("secret_mode", "BLOCK")
    mode = mode if mode in SECRET_MODES else "BLOCK"
    return Policy.from_json({"types": {"SECRET": mode}})


def ensure_session() -> str:
    sid = st.session_state.get("session_id")
    if not sid or not pipeline.session_alive(sid):
        sid = pipeline.new_session()
        st.session_state.session_id = sid
    return sid


def run_pipeline(text: str, with_address: bool = True) -> dict:
    """Same engine as pipeline.protect(): policy + encrypted in-memory vault, fail-closed.
    Falls back to the core sanitizer only when the privacy-engine cannot be imported."""
    if not ENGINE_AVAILABLE:
        steps = []
        try:
            sanitized = sanitize_text(text)
            steps.append(("1. Detect & Policy", True, "Checked via GovShield core sanitizer"))
            steps.append(("2. Mask & Validate", True,
                          f"{sum(sanitized.masked_counts.values())} entity(ies) masked"))
            return {"status": "protected", "safe_text": sanitized.sanitized_text,
                    "mapping": {}, "steps": steps, "dets": []}
        except GovShieldError as g_exc:
            steps.append(("Blocked", False, f"[{g_exc.code}] {g_exc.message}"))
            return {"status": "blocked", "reason": g_exc.message, "steps": steps, "dets": []}
    return pipeline.protect_verbose(
        text, session_id=ensure_session(), policy=current_policy(),
        extra_detectors=[file_masker.find_addresses] if with_address else [],
        adjust=file_masker._trim_addresses)


def highlight(text: str, dets: list) -> str:
    out, pos = [], 0
    for d in sorted(dets, key=lambda d: d.start):
        if d.start < pos:
            continue
        out.append(html.escape(text[pos : d.start]))
        c = COLORS.get(d.type, "#eee")
        out.append(
            f'<mark style="background:{c};color:#000;padding:0 4px;border-radius:4px">'
            f"{html.escape(text[d.start : d.end])} <sub>{d.type}</sub></mark>"
        )
        pos = d.end
    out.append(html.escape(text[pos:]))
    return (
        '<div dir="auto" style="line-height:2;white-space:pre-wrap;font-size:1.05rem">'
        + "".join(out)
        + "</div>"
    )


def plain_box(text: str) -> str:
    return (
        '<div dir="auto" style="line-height:2;white-space:pre-wrap;font-size:1.05rem">'
        + html.escape(text)
        + "</div>"
    )


# ================================================================== file helpers
def read_preview(data: bytes, ext: str, header_row: int = 1) -> dict:
    """Return {sheet_name: DataFrame(str)} for a CSV / XLSX given as bytes."""
    h = header_row - 1
    if ext == ".xlsx":
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=str, header=h)
        return {k: v.fillna("") for k, v in sheets.items()}
    for enc in ("utf-8-sig", "cp1256"):
        try:
            df = pd.read_csv(
                io.BytesIO(data),
                dtype=str,
                keep_default_na=False,
                sep=None,
                engine="python",
                encoding=enc,
                header=h,
            )
            return {"data": df}
        except UnicodeDecodeError:
            continue
    raise ValueError("Cannot decode the CSV file (tried utf-8 and cp1256)")


def same_content(a: dict, b: dict) -> bool:
    if list(a) != list(b):
        return False
    return all(
        a[k].astype(str).reset_index(drop=True).equals(b[k].astype(str).reset_index(drop=True))
        for k in a
    )


def mask_bytes(data: bytes, ext: str, header_row: int, overrides: dict, policy=None) -> dict:
    with tempfile.TemporaryDirectory(prefix="govshield_rev_", ignore_cleanup_errors=True) as tmp:
        src, dst = os.path.join(tmp, "input" + ext), os.path.join(tmp, "masked" + ext)
        with open(src, "wb") as f:
            f.write(data)
        r = file_masker.mask_file(src, dst, header_row=header_row, overrides=overrides, policy=policy)
        read = lambda p: open(p, "rb").read()  # noqa: E731
        return {"masked": read(dst), "map": read(r["map_file"]), "key": read(r["key_file"]),
                "stats": r["stats"], "tokens": r["unique_tokens"]}


def unmask_bytes(masked: bytes, map_b: bytes, key_b: bytes, ext: str, header_row: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="govshield_rev_", ignore_cleanup_errors=True) as tmp:
        src, dst = os.path.join(tmp, "masked" + ext), os.path.join(tmp, "restored" + ext)
        mp, kp = os.path.join(tmp, "m.map.enc"), os.path.join(tmp, "m.key")
        for path, content in ((src, masked), (mp, map_b), (kp, key_b)):
            with open(path, "wb") as f:
                f.write(content)
        r = file_masker.unmask_file(src, dst, map_file=mp, key_file=kp, header_row=header_row)
        with open(dst, "rb") as f:
            return {"restored": f.read(), "stats": r["stats"]}


def stats_table(stats) -> pd.DataFrame:
    rows = [
        {
            t("col.sheet"): k[0],
            t("col.column"): k[1] if k[1] is not None else t("col.above_header"),
            t("col.type"): k[2],
            t("col.cells"): n,
        }
        for k, n in stats.items()
        if len(k) == 3
    ]
    return pd.DataFrame(rows)


def show_sheets(sheets: dict, max_rows: int = 50) -> None:
    def one(df: pd.DataFrame) -> None:
        st.dataframe(df.head(max_rows))
        if len(df) > max_rows:
            st.caption(t("preview.rows", shown=max_rows, total=len(df)))

    if len(sheets) == 1:
        one(next(iter(sheets.values())))
    else:
        for tab, (name, df) in zip(st.tabs(list(sheets)), sheets.items()):
            with tab:
                one(df)


def sample_csv_bytes() -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows([SAMPLE_HEADER] + SAMPLE_ROWS)
    return buf.getvalue().encode("utf-8-sig")


def sample_xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Employees"
    ws.append(SAMPLE_HEADER)
    for r in SAMPLE_ROWS:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ================================================================== callbacks
def _load_sample() -> None:
    if st.session_state.sample is not None:
        st.session_state.input_text = st.session_state.sample


def _load_txt() -> None:
    f = st.session_state.get("txt_upload")
    if f is None:
        return
    raw = f.getvalue()
    try:
        validate_file_before_read(f.name, raw)
    except GovShieldError as g_exc:
        st.session_state.txt_upload_error = t("guard.rejected", code=g_exc.code, msg=g_exc.message)
        return

    st.session_state.pop("txt_upload_error", None)
    for enc in ("utf-8-sig", "cp1256"):
        try:
            st.session_state.input_text = raw.decode(enc)
            return
        except UnicodeDecodeError:
            continue
    st.session_state.txt_upload_error = t("text.decode_error")


def _mask_text() -> None:
    text = st.session_state.input_text
    if not text.strip():
        st.session_state.text_result = None
        return
    res = run_pipeline(text, st.session_state.get("with_address", True))
    res["original"] = text
    st.session_state.text_result = res
    if res["status"] == "protected":
        # Simulated AI reply that still contains the tokens
        st.session_state.ai_reply = t("text.ai_summary") + res["safe_text"]


def _clear_session() -> None:
    sid = st.session_state.pop("session_id", None)
    if sid and pipeline:
        pipeline.close_session(sid)
    for k in ("mapping", "text_result", "text_restored", "ai_reply", "file_result", "file_restored",
              "txt_upload_error", "image_vault", "ocr_result"):
        st.session_state.pop(k, None)
    video_tab.clear_state(st.session_state)


# ================================================================== UI: Tab 1 (Text)
def tab_text() -> None:
    st.subheader(t("text.subheader"))
    c1, c2 = st.columns(2)
    c1.selectbox(t("text.example"), SAMPLES, index=None, placeholder=t("text.placeholder"),
                 key="sample", on_change=_load_sample)
    c2.file_uploader(t("text.upload_txt"), type=["txt"], key="txt_upload", on_change=_load_txt)

    if st.session_state.get("txt_upload_error"):
        st.error(st.session_state["txt_upload_error"])

    st.text_area(t("text.input"), key="input_text", height=130)
    st.button(t("text.mask_btn"), type="primary", on_click=_mask_text)

    res = st.session_state.get("text_result")
    if res:
        st.markdown(t("text.steps"))
        for name, ok, note in res["steps"]:
            (st.success if ok else st.error)(f"**{name}** - {note}")

        left, right = st.columns(2)
        with left:
            st.markdown(t("text.original"))
            st.markdown(highlight(res["original"], res["dets"]), unsafe_allow_html=True)
        with right:
            if res["status"] == "protected":
                st.markdown(t("text.safe"))
                st.markdown(plain_box(res["safe_text"]), unsafe_allow_html=True)
                with st.expander(t("text.copy")):
                    st.code(res["safe_text"], language=None)
            else:
                st.error(t("text.blocked", reason=res["reason"]))

        if res["dets"]:
            show_vals = st.checkbox(t("text.show_values"), value=True)
            actions = {(d["start"], d["end"]): d["action"] for d in res.get("decisions", [])}
            st.dataframe(pd.DataFrame([{
                t("col.type"): d.type, **({t("col.value"): d.value} if show_vals else {}),
                t("col.action"): actions.get((d.start, d.end), "-"),
                t("col.confidence"): round(d.confidence, 2), t("col.source"): d.source,
                t("col.start"): d.start, t("col.end"): d.end} for d in res["dets"]]))

    st.divider()
    st.markdown(t("text.demask_title"))
    n_img = len(st.session_state.get("mapping", {}))
    st.caption(t("text.vault_info",
                 n=pipeline.session_size(st.session_state.get("session_id")) if pipeline else 0,
                 img=t("text.vault_img", n=n_img) if n_img else ""))
    st.text_area(t("text.ai_reply"), key="ai_reply", height=130)
    if st.button(t("text.demask_btn")):
        reply = st.session_state.ai_reply
        found = sorted(set(TOKEN_RE.findall(reply)))
        text, known = reply, []
        if pipeline is not None:
            try:
                text, known, _unknown = pipeline.restore_report(reply, ensure_session())
            except KeyError:
                st.error(t("text.session_closed"))
        extra = st.session_state.get("mapping", {})   # tokens issued by the Images tab (OCR vault)
        known = list(known)
        for tok in found:
            if tok not in known and tok in extra:
                text = text.replace(tok, extra[tok])
                known.append(tok)
        st.session_state.text_restored = {"text": text, "known": sorted(known),
                                          "unknown": [tok for tok in found if tok not in known]}
    r = st.session_state.get("text_restored")
    if r:
        st.markdown(t("text.restored"))
        st.markdown(plain_box(r["text"]), unsafe_allow_html=True)
        st.caption(t("text.restored_n", n=len(r["known"])))
        if r["unknown"]:
            st.warning(t("text.unknown_tokens", n=len(r["unknown"]), tokens=", ".join(r["unknown"])))


# ================================================================== UI: Tab 2 (File Guard)
def tab_omnia_guard() -> None:
    st.subheader(t("guard.subheader"))
    st.caption(t("guard.limits", mb=MAX_UPLOAD_MB, pages=MAX_PDF_PAGES, rows=f"{MAX_XLSX_ROWS:,}"))

    uploaded_file = st.file_uploader(
        t("guard.upload"),
        type=["txt", "pdf", "xlsx", "csv", "docx"],
        accept_multiple_files=False,
        key="omnia_file_upload",
    )

    if uploaded_file is not None:
        if st.button(t("guard.start"), type="primary", key="omnia_protect_btn"):
            with tempfile.TemporaryDirectory(prefix="govshield_omnia_") as tmp_dir:
                safe_temp_input = os.path.join(tmp_dir, "input_payload.bin")
                try:
                    raw_bytes = uploaded_file.getvalue()
                    with open(safe_temp_input, "wb") as f:
                        f.write(raw_bytes)

                    with open(safe_temp_input, "rb") as f:
                        disk_bytes = f.read()

                    ext = validate_file_before_read(uploaded_file.name, disk_bytes)
                    stem = Path(uploaded_file.name).stem

                    if ext in {".txt", ".csv"}:
                        res = protect_txt_bytes(disk_bytes)
                        out_ext = ".csv" if ext == ".csv" else ".txt"
                        st.success(t("guard.text_ok", kind=out_ext[1:].upper(),
                                     src=res.detected_encoding, dst=res.output_encoding))
                        st.json({"masked_entities": res.masked_counts})
                        st.download_button(
                            label=t("guard.download", kind=out_ext[1:].upper()),
                            data=res.protected_bytes,
                            file_name=f"{stem}.protected{out_ext}",
                            mime=MIME[out_ext],
                        )

                    elif ext == ".pdf":
                        res = protect_pdf_bytes(disk_bytes)
                        st.success(t("guard.pdf_ok", pages=res.total_pages, lang=res.language_profile))
                        st.json({"masked_entities": res.masked_counts})
                        st.download_button(
                            label=t("guard.download", kind="PDF"),
                            data=res.protected_bytes,
                            file_name=f"{stem}.protected.pdf",
                            mime=MIME[".pdf"],
                        )

                    elif ext == ".xlsx":
                        res = protect_xlsx_bytes(disk_bytes)
                        st.success(t("guard.xlsx_ok", sheets=len(res.sheet_mapping),
                                     images=res.removed_images_count))
                        st.json(
                            {
                                "sheet_mapping": res.sheet_mapping,
                                "masked_entities": res.masked_counts,
                            }
                        )
                        st.download_button(
                            label=t("guard.download", kind="XLSX"),
                            data=res.protected_bytes,
                            file_name=f"{stem}.protected.xlsx",
                            mime=MIME[".xlsx"],
                        )

                    elif ext == ".docx":
                        if not ENGINE_AVAILABLE:
                            st.error(t("guard.docx_no_engine"))
                        else:
                            import docx_masker
                            try:
                                res = docx_masker.protect_docx_bytes(
                                    disk_bytes, session_id=ensure_session(), policy=current_policy())
                            except docx_masker.DocxBlocked as d_exc:
                                st.error(t("guard.docx_blocked", reason=d_exc))
                            else:
                                st.success(t("guard.docx_ok", paragraphs=res.paragraphs_changed,
                                             images=res.images_blanked, links=res.links_cleared,
                                             deletions=res.deletions_removed))
                                st.json({"masked_entities": dict(res.counts),
                                         "metadata_scrubbed": res.metadata_scrubbed})
                                st.caption(t("guard.docx_restore"))
                                st.download_button(
                                    label=t("guard.download", kind="DOCX"),
                                    data=res.data,
                                    file_name=f"{stem}.protected.docx",
                                    mime=MIME[".docx"],
                                )

                except ScannedPDFDetectedError as scan_exc:
                    st.warning(t("guard.scanned", msg=scan_exc.message,
                                 kind=scan_exc.details.get("pdf_kind"),
                                 lang=scan_exc.details.get("language_profile"),
                                 pages=scan_exc.details.get("scanned_pages")))
                except GovShieldError as g_exc:
                    st.error(t("guard.rejected", code=g_exc.code, msg=g_exc.message))
                finally:
                    if os.path.exists(safe_temp_input):
                        os.remove(safe_temp_input)


# ================================================================== UI: Tab 3 (Reversible CSV/Excel)
def tab_reversible_file() -> None:
    st.subheader(t("rev.subheader"))
    if not ENGINE_AVAILABLE:
        st.warning(t("rev.no_engine"))
        return

    with st.expander(t("rev.sample_title")):
        a, b = st.columns(2)
        a.download_button(t("rev.sample_csv"), sample_csv_bytes(), "people.csv", "text/csv")
        b.download_button(t("rev.sample_xlsx"), sample_xlsx_bytes(), "people.xlsx", MIME[".xlsx"])
        st.caption(t("rev.sample_note"))

    up = st.file_uploader(t("rev.upload"), type=["csv", "xlsx"], key="file_upload")
    if up is None:
        st.info(t("rev.upload_first"))
        return

    data = up.getvalue()
    try:
        validate_file_before_read(up.name, data)
    except GovShieldError as g_exc:
        st.error(t("rev.guard_rejected", code=g_exc.code, msg=g_exc.message))
        return

    file_id = f"{up.name}-{up.size}"
    if st.session_state.get("file_id") != file_id:
        st.session_state.file_id = file_id
        st.session_state.pop("file_result", None)
        st.session_state.pop("file_restored", None)

    ext = Path(up.name).suffix.lower()
    stem = Path(up.name).stem
    header_row = st.number_input(
        t("rev.header_row"), min_value=1, value=1, step=1
    )
    try:
        orig = read_preview(data, ext, header_row)
    except Exception as e:
        st.error(t("rev.read_error", err=type(e).__name__))
        return

    st.markdown(t("rev.original"))
    show_sheets(orig)

    headers = []
    for df in orig.values():
        for h in df.columns:
            if str(h) not in headers:
                headers.append(str(h))
    st.markdown(t("rev.columns"))
    st.caption(t("rev.columns_note"))
    cols_df = pd.DataFrame(
        {
            "Column": headers,
            "Auto-detected": [file_masker.classify_header(h) or t("col.content_scan") for h in headers],
            "Override": ["AUTO"] * len(headers),
        }
    )
    edited = st.data_editor(
        cols_df,
        hide_index=True,
        disabled=["Column", "Auto-detected"],
        key=f"cols_{file_id}_{header_row}",
        column_config={
            "Column": st.column_config.TextColumn(t("col.column")),
            "Auto-detected": st.column_config.TextColumn(t("col.auto")),
            "Override": st.column_config.SelectboxColumn(t("col.override"), options=OVERRIDE_OPTIONS,
                                                         required=True),
        },
    )
    overrides = {r["Column"]: r["Override"] for _, r in edited.iterrows() if r["Override"] != "AUTO"}

    if st.button(t("rev.mask_btn"), type="primary"):
        with st.spinner(t("rev.masking")):
            try:
                res = mask_bytes(data, ext, header_row, overrides, current_policy())
                res.update(ext=ext, stem=stem, original=orig, header_row=header_row)
                st.session_state.file_result = res
                st.session_state.pop("file_restored", None)
            except file_masker.SecretBlocked as e:
                st.session_state.pop("file_result", None)
                st.error(t("rev.secret_blocked", err=e))
            except Exception as e:
                st.session_state.pop("file_result", None)
                st.error(t("rev.mask_failed", err=type(e).__name__))

    res = st.session_state.get("file_result")
    if res:
        st.success(t("rev.done", n=res["tokens"]))
        st.markdown(t("rev.what"))
        tbl = stats_table(res["stats"])
        st.dataframe(tbl) if len(tbl) else st.info(t("rev.nothing"))
        for k, n in res["stats"].items():
            if len(k) == 1:
                st.warning(f"{k[0].replace('_', ' ')}: {n}")

        st.markdown(t("rev.masked"))
        show_sheets(read_preview(res["masked"], ext, header_row))

        st.markdown(t("rev.downloads"))
        base = f"{stem}.masked{ext}"
        d1, d2, d3 = st.columns(3)
        d1.download_button(t("rev.dl_masked"), res["masked"], base, MIME[ext])
        d2.download_button(
            t("rev.dl_map"), res["map"], base + ".map.enc", "application/octet-stream"
        )
        d3.download_button(t("rev.dl_key"), res["key"], base + ".key", "application/octet-stream")
        st.warning(t("rev.keep_private"))

    st.divider()
    st.markdown(t("rev.demask_title"))
    modes = ["upload"]
    if res:
        modes.insert(0, "last")
    mode = coded_choice(st.radio, t("rev.source"), modes, "rev_source",
                        lambda m: "rev.src_last" if m == "last" else "rev.src_upload", horizontal=True)

    if mode == "last":
        masked_b, map_b, key_b = res["masked"], res["map"], res["key"]
        de_ext, de_hr = res["ext"], res["header_row"]
    else:
        u1, u2, u3 = st.columns(3)
        mf = u1.file_uploader(t("rev.up_masked"), type=["csv", "xlsx"], key="up_masked")
        mp = u2.file_uploader(t("rev.up_map"), type=["enc"], key="up_map")
        kf = u3.file_uploader(t("rev.up_key"), type=["key"], key="up_key")
        if not (mf and mp and kf):
            st.info(t("rev.upload_three"))
            return
        masked_b, map_b, key_b = mf.getvalue(), mp.getvalue(), kf.getvalue()
        de_ext, de_hr = Path(mf.name).suffix.lower(), header_row

    if st.button(t("rev.demask_btn")):
        with st.spinner(t("rev.restoring")):
            try:
                out = unmask_bytes(masked_b, map_b, key_b, de_ext, de_hr)
                out["sheets"] = read_preview(out["restored"], de_ext, de_hr)
                out["ext"] = de_ext
                out["from_last"] = mode == "last"
                st.session_state.file_restored = out
            except Exception as e:
                st.session_state.pop("file_restored", None)
                st.error(t("rev.demask_failed", err=type(e).__name__))

    out = st.session_state.get("file_restored")
    if out:
        restored = out["stats"].get(("restored",), 0)
        st.success(t("rev.restored_n", n=restored))
        if out["stats"].get(("unknown_token",), 0):
            st.warning(t("rev.unknown_n", n=out["stats"][("unknown_token",)]))
        show_sheets(out["sheets"])
        if out["from_last"] and res:
            if same_content(res["original"], out["sheets"]):
                st.success(t("rev.roundtrip_ok"))
            else:
                st.info(t("rev.roundtrip_diff"))
        st.download_button(
            t("rev.dl_restored"), out["restored"], f"{stem}.restored{out['ext']}", MIME[out["ext"]]
        )


# ================================================================== UI: images / scanned PDF tab
def tab_image():
    st.subheader(t("img.subheader"))
    try:
        import ocr_engine
    except Exception as e:  # Tesseract / PyMuPDF / privacy-engine not importable
        st.error(t("img.no_engine", err=type(e).__name__))
        return
    mode = coded_choice(st.radio, t("img.how"), ["redact", "token"], "ocr_mode",
                        lambda m: f"img.mode_{m}", horizontal=True)
    if mode == "redact":
        st.caption(t("img.redact_note"))
    else:
        st.caption(t("img.token_note"))
    ok, reason = ocr_engine.ocr_ready()
    if not ok:
        st.error(t("img.not_ready", reason=reason))
        return
    up = st.file_uploader(t("img.upload"), type=["png", "jpg", "jpeg", "bmp", "tif", "tiff", "pdf"],
                          key="ocr_upload")
    if up is None:
        st.info(t("rev.upload_first"))
        return
    ext = Path(up.name).suffix.lower()
    data = up.getvalue()
    if ext != ".pdf":
        st.markdown(t("img.original"))
        st.image(data)
    if st.button(t("img.protect_btn"), type="primary", key="ocr_go"):
        with st.spinner(t("img.running")):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                src, dst = os.path.join(tmp, "input" + ext), os.path.join(tmp, "protected" + ext)
                with open(src, "wb") as f:
                    f.write(data)
                try:
                    vault = st.session_state.setdefault("image_vault", ocr_engine.ImageVault())
                    r = ocr_engine.protect_file(src, dst, mode, vault if mode == "token" else None, review=True)
                    if mode == "token":
                        st.session_state.mapping.update(r["mapping"])
                    with open(dst, "rb") as f:
                        st.session_state.ocr_result = {"bytes": f.read(), "stats": r["stats"],
                                                       "ext": ext, "stem": Path(up.name).stem, "mode": mode,
                                                       "tokens": len(r.get("mapping") or {}),
                                                       "fallbacks": r.get("fallbacks", 0),
                                                       "review": r.get("review", [])}
                except ocr_engine.OcrBlocked as e:
                    st.session_state.pop("ocr_result", None)
                    st.error(t("img.blocked", err=e))
                except Exception:
                    st.session_state.pop("ocr_result", None)
                    st.error(t("img.failed"))
    res = st.session_state.get("ocr_result")
    if res and res["ext"] == ext and res.get("mode") == mode:
        n = sum(res["stats"].values())
        st.success(t("img.done", n=n))
        if mode == "token":
            st.caption(t("img.tokens_info", n=res["tokens"],
                         fallback=t("img.fallbacks", n=res["fallbacks"]) if res["fallbacks"] else ""))
        rows = {}
        for (page, _, kind), c in res["stats"].items():
            rows[(page, kind)] = rows.get((page, kind), 0) + c
        if rows:
            st.dataframe(pd.DataFrame([{t("col.page"): k[0], t("col.type"): k[1], t("col.count"): v}
                                        for k, v in rows.items()]))
        if ext != ".pdf":
            st.markdown(t("img.protected"))
            st.image(res["bytes"])
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff"}[ext]
        st.download_button(t("img.download"), res["bytes"], f"{res['stem']}.masked{ext}", mime)
        if mode == "token" and res.get("review"):
            st.markdown(t("img.review_title"))
            st.caption(t("img.review_note"))
            groups = {}
            for item in res["review"]:
                groups.setdefault(item["token"], []).append(item)
            for tok, items in groups.items():
                c1, c2 = st.columns([2, 3])
                c1.image(items[0]["crop"])
                c2.text_input(tok, value=st.session_state.mapping.get(tok, ""), key=f"rv_{tok}")
            if st.button(t("img.save"), key="rv_save"):
                vault = st.session_state.image_vault
                changed = 0
                for tok in groups:
                    new = st.session_state.get(f"rv_{tok}", "").strip()
                    if new and new != vault.mapping.get(tok):
                        vault.correct(tok, new)
                        st.session_state.mapping[tok] = new
                        changed += 1
                st.success(t("img.corrected", n=changed) if changed else t("img.no_changes"))


# ================================================================== UI: Tab 4 (About)
def tab_about() -> None:
    st.markdown(t("about.body", mb=MAX_UPLOAD_MB, unzip_mb=MAX_UNCOMPRESSED_MB, pages=MAX_PDF_PAGES,
                  rows=f"{MAX_XLSX_ROWS:,}", sheets=MAX_XLSX_SHEETS))


# ================================================================== main
def main() -> None:
    st.session_state.setdefault("lang", "ar")
    st.set_page_config(page_title=t("app.page_title"), page_icon="🛡️", layout="wide")
    st.session_state.setdefault("mapping", {})
    st.session_state.setdefault("input_text", SAMPLES[0])
    st.session_state.setdefault("ai_reply", "")

    with st.sidebar:
        st.radio(t("sidebar.language"), LANGS, key="lang", horizontal=True,
                 format_func=LANG_NAMES.get)
        st.title("🛡️ GOVSHIELD")
        st.caption(t("sidebar.caption"))

        if ENGINE_AVAILABLE:
            st.markdown(t("sidebar.engine"))
            use_ner = st.checkbox(t("sidebar.ner"), value=False, help=t("sidebar.ner_help"))
            strict = st.checkbox(t("sidebar.strict"), value=True, help=t("sidebar.strict_help"))
            packs = st.multiselect(t("sidebar.packs"), ALL_PACKS, default=ALL_PACKS)
            st.checkbox(t("sidebar.address"), value=True, key="with_address")
            coded_choice(st.selectbox, t("sidebar.secrets"), SECRET_MODES, "secret_mode",
                         lambda m: f"secret.{m}", help=t("sidebar.secrets_help"))
            apply_engine_settings(use_ner, strict, packs)
        else:
            st.info(t("sidebar.core_only"))

        st.divider()
        st.markdown(t("sidebar.limits_title"))
        st.caption(t("sidebar.limits", mb=MAX_UPLOAD_MB, pages=MAX_PDF_PAGES, rows=f"{MAX_XLSX_ROWS:,}"))
        st.divider()
        st.button(t("sidebar.clear"), on_click=_clear_session)

    css = rtl_css()
    if css:
        st.markdown(css, unsafe_allow_html=True)
    st.title(t("app.title"))
    t1, t2, t3, t7, t4, t6, t5 = st.tabs([t("tabs.text"), t("tabs.guard"), t("tabs.image"), t("tabs.video"),
                                          t("tabs.reversible"), t("tabs.qa"), t("tabs.about")])
    with t1:
        tab_text()
    with t2:
        tab_omnia_guard()
    with t3:
        tab_image()
    with t7:
        video_tab.render(st, t, run_pipeline if ENGINE_AVAILABLE else None,
                         lambda reply: pipeline.restore_text(reply, ensure_session()))
    with t4:
        tab_reversible_file()
    with t6:
        import table_qa
        table_qa.render(st, t, detect if ENGINE_AVAILABLE else None, get_lang())
    with t5:
        tab_about()


if __name__ == "__main__":
    main()