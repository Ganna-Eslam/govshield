"""Every piece of UI text is translated, and app.py shows no hard-coded text."""
import ast
import pathlib
import re

import pytest

from ui_i18n import LANGS, STRINGS, placeholders, rtl_css, t

ROOT = pathlib.Path(__file__).resolve().parents[1]
UI_FILES = [ROOT / "app.py", ROOT / "table_qa.py", ROOT / "video_tab.py"]
SOURCE = "\n".join(p.read_text(encoding="utf-8") for p in UI_FILES if p.exists())

# Streamlit calls whose first argument (or label=) is text the user reads
TEXT_CALLS = {
    "title", "header", "subheader", "markdown", "caption", "write", "text", "info", "success",
    "warning", "error", "button", "download_button", "checkbox", "radio", "selectbox", "multiselect",
    "text_input", "text_area", "number_input", "file_uploader", "expander", "spinner", "tabs",
}
# Literal text allowed on screen: brand name, file names, MIME-free plain labels that are not words
ALLOWED_LITERALS = {"🛡️ GOVSHIELD", "PDF", "XLSX"}


@pytest.mark.parametrize("key", sorted(STRINGS))
def test_every_key_has_both_languages(key):
    for lang in LANGS:
        assert STRINGS[key].get(lang, "").strip(), f"{key} has no {lang} text"
    assert set(STRINGS[key]) == set(LANGS)


@pytest.mark.parametrize("key", sorted(STRINGS))
def test_placeholders_match(key):
    ar, en = (placeholders(STRINGS[key][lang]) for lang in ("ar", "en"))
    assert ar == en, f"{key}: ar uses {ar}, en uses {en}"


def _used_keys():
    keys = set(re.findall(r'\bt\(\s*"([a-z_.A-Z]+)"', SOURCE))
    # keys built at runtime: t(f"secret.{m}"), t(f"img.mode_{m}")
    keys |= {k for k in STRINGS if f'"{k}"' in SOURCE}                 # keys returned, e.g. error_key()
    keys |= {k for k in STRINGS if k.startswith(("secret.", "img.mode_", "rev.src_",
                                                 "qa.op_", "qa.metric_", "qa.dir_"))}
    return keys


def test_every_used_key_exists():
    missing = _used_keys() - set(STRINGS)
    assert not missing, f"keys used in app.py but not translated: {sorted(missing)}"


def test_no_unused_keys():
    unused = set(STRINGS) - _used_keys()
    assert not unused, f"keys never used in app.py: {sorted(unused)}"


def _literal_text(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):                     # f"..." with words in it
        return "".join(v.value for v in node.values if isinstance(v, ast.Constant))
    if isinstance(node, (ast.List, ast.Tuple)):
        return " ".join(_literal_text(e) or "" for e in node.elts)
    if isinstance(node, ast.BinOp):
        return (_literal_text(node.left) or "") + (_literal_text(node.right) or "")
    return None


def test_app_has_no_hard_coded_ui_text():
    bad = []
    for node in (n for p in UI_FILES if p.exists() for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in TEXT_CALLS):
            continue
        args = list(node.args[:1]) + [k.value for k in node.keywords if k.arg in ("label", "help", "placeholder")]
        for a in args:
            text = _literal_text(a)
            if text and re.search(r"[A-Za-z\u0600-\u06FF]{2,}", text) and text.strip() not in ALLOWED_LITERALS:
                bad.append(f"line {node.lineno}: {text[:60]!r}")
    assert not bad, "untranslated text in app.py:\n" + "\n".join(bad)


def test_t_formats_and_fails_on_missing_key():
    assert t("text.restored_n", lang="en", n=3) == "Tokens restored: 3"
    assert "3" in t("text.restored_n", lang="ar", n=3)
    with pytest.raises(KeyError):
        t("no.such.key", lang="en")


def test_rtl_only_for_arabic():
    assert "direction: rtl" in rtl_css("ar")
    assert rtl_css("en") == ""
