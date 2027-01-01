"""
File masking / de-masking for CSV and XLSX.
"""
import csv
import io
import json
import os
import functools
import re
import secrets
import sys
from collections import Counter

_base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # privacy-engine/
for _sub in ("detection", "masking", "validation", "policy"):
    sys.path.insert(0, os.path.join(_base, _sub))

from base import Detection          # noqa: E402
from detect import detect, norm_ar, rules_only  # noqa: E402
from egypt_detectors import find_address_spans  # noqa: E402
from validate import validate       # noqa: E402
from canonical import canonical     # noqa: E402
from policy_engine import Action, default_policy  # noqa: E402

# بيدعم أنواع فيها underscore (TAX_ID, CAR_PLATE...) وتوكنز قديمة (4-8 hex) وجديدة (12 hex)
TOKEN_RE = re.compile(r"\[\[[A-Z][A-Z_]*_[0-9A-F]{1,64}\]\]")
NULLISH = {"", "-", "--", "n/a", "na", "null", "none", "nan", "لا يوجد", "لايوجد"}
_OCR_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".pdf"}
VALID_TYPES = {"PERSON", "NID", "PHONE", "EMAIL", "CARD", "IBAN",
               "ADDRESS", "PASSWORD", "CARD_CVV", "CARD_EXPIRY", "DOB", "SALARY", "BUDGET", "SKIP"}


# ---------------------------------------------------------------- headers
def _hnorm(s):
    """Normalize a header/keyword: lowercase, unify Arabic letters, drop 'ال' prefix."""
    s = norm_ar(str(s).lower()).replace("\u0649", "\u064a")
    s = re.sub(r"[^\w\u0600-\u06FF]+", " ", s.replace("_", " "))
    words = [w[2:] if w.startswith("\u0627\u0644") and len(w) > 4 else w for w in s.split()]
    return " ".join(words)


_RULES_RAW = [
    ("PASSWORD", ["password", "passwd", "pwd", "passcode", "pin", "secret", "token",
                  "apikey", "api key", "باسورد", "باسوورد", "كلمة المرور", "كلمة السر",
                  "كلمة سر", "رقم سري"]),
    ("EMAIL", ["email", "e mail", "mail", "ايميل", "بريد"]),
    ("NID", ["nid", "ssn", "national id", "nationalid", "national number", "id number",
             "id card", "رقم قومي", "قومي", "بطاقة", "هوية"]),
    # card CVV, card expiry and date of birth come BEFORE "card": a header like "card expiry"
    # or "card cvv" must not fall into the plain card rule.
    ("CARD_CVV", ["cvv", "cvv2", "cvc", "cvc2", "security code", "card code",
                  "\u0643\u0648\u062f \u0627\u0644\u0627\u0645\u0627\u0646", "\u0631\u0645\u0632 \u0627\u0644\u0627\u0645\u0627\u0646",
                  "\u0631\u0645\u0632 \u0627\u0644\u062a\u062d\u0642\u0642"]),
    ("CARD_EXPIRY", ["expiry", "expiration", "expires", "exp date", "valid thru", "valid through",
                     "\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0627\u0646\u062a\u0647\u0627\u0621",
                     "\u062a\u0627\u0631\u064a\u062e \u0627\u0646\u062a\u0647\u0627\u0621", "\u0627\u0646\u062a\u0647\u0627\u0621"]),
    ("DOB", ["dob", "date of birth", "birth date", "birthdate", "birthday",
             "\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0645\u064a\u0644\u0627\u062f", "\u0645\u064a\u0644\u0627\u062f", "\u0645\u0648\u0627\u0644\u064a\u062f"]),
    ("CARD", ["card", "credit", "visa", "mastercard", "كارت", "فيزا", "ائتمان"]),
    ("IBAN", ["iban", "bank account", "account number", "acct", "حساب بنكي", "رقم حساب"]),
    ("PHONE", ["phone", "mobile", "tel", "telephone", "cell", "whatsapp", "تليفون",
               "هاتف", "موبايل", "موبيل", "جوال", "محمول", "واتساب"]),
    # a city or governorate column is an address too: a bare "Tanta" in a cell is not caught by the free-text detector
    ("ADDRESS", ["address", "addr", "city", "town", "governorate", "district", "عنوان", "محل اقامة", "محل سكن", "اقامة",
                 "مدينة", "المدينة", "محافظة", "المحافظة", "منطقة", "المنطقة"]),
    # money columns: the header says what the numbers are, so they are masked as that (not guessed as an address).
    # They come before PERSON so "راتب الموظف" is a salary column, not a person column.
    ("SALARY", ["salary", "salaries", "wage", "wages", "payroll", "income", "compensation",
                "راتب", "رواتب", "مرتب", "مرتبات", "اجر", "اجور", "دخل"]),
    ("BUDGET", ["budget", "budgets", "revenue", "revenues", "expense", "expenses", "expenditure", "cost", "costs",
                "spending", "profit", "amount", "amounts", "ميزانيه", "ميزانيات", "مصروفات", "مصاريف", "ايرادات",
                "تكلفه", "تكاليف", "ارباح", "مبلغ", "مبالغ"]),
    ("PERSON", ["name", "fullname", "full name", "first name", "last name", "firstname",
                "lastname", "surname", "username", "user name", "اسم", "عميل", "موظف",
                "مواطن", "مريض"]),
    ("EMPLOYEE_ID", ["employee id", "employee no", "employee number", "employee code", "emp id", "emp no", "staff id", "staff no", "badge no", "رقم الموظف", "كود الموظف"]),
    ("ACCOUNT_NO", ["account no", "account num", "acct no", "acct num", "bank account no", "رقم الحساب"]),
    ("INVOICE_NO", ["invoice no", "invoice number", "invoice id", "invoice code", "رقم الفاتورة", "كود الفاتورة"])
]
RULES = [(t, [_hnorm(k) for k in kws]) for t, kws in _RULES_RAW]


def classify_header(header, overrides=None):
    if header is None or not str(header).strip():
        return None
    h = _hnorm(header)
    if overrides and h in overrides:
        return overrides[h]
    words = set(h.split())
    for etype, kws in RULES:
        for kw in kws:
            if (" " in kw and kw in h) or kw in words:
                return etype
    return None


# ---------------------------------------------------------------- address recognizer
# نفس كاشف العنوان اللي في محرك الكشف (privacy-engine/detection/egypt_detectors.py)،
# عشان النص والملفات يستخدموا نفس القواعد بالظبط.
def find_addresses(text):
    return [Detection("ADDRESS", s, e, text[s:e], 0.8, "context")
            for s, e in find_address_spans(text)]


STRUCTURED = {"NID", "PHONE", "EMAIL", "CARD", "IBAN", "SECRET"}


def _trim_addresses(dets, text):
    """An address span must never swallow a structured value (e.g. the phone after it)."""
    structured = [d for d in dets if d.type in STRUCTURED]
    keep = []
    for d in dets:
        if d.type == "ADDRESS":
            for s in structured:
                if s.start < d.end and s.end > d.start:
                    if s.start > d.start:
                        d.end = s.start
                    else:
                        d.start = s.end
            while d.end > d.start and text[d.end - 1].isspace():
                d.end -= 1
            d.value = text[d.start:d.end]
            if not d.value.strip():
                continue
        keep.append(d)
    return keep


def _resolve(dets, text):
    """Merge overlapping detections into non-overlapping spans (union, fail-closed)."""
    dets = _trim_addresses(dets, text)
    dets = sorted(dets, key=lambda d: (d.start, -(d.end - d.start), -d.confidence))
    out = []
    for d in dets:
        if out and d.start < out[-1].end:
            if d.end > out[-1].end:
                out[-1].end = d.end
                out[-1].value = text[out[-1].start:out[-1].end]
            continue
        out.append(d)
    return out


# ---------------------------------------------------------------- tokens
class SecretBlocked(RuntimeError):
    """الـPolicy قالت BLOCK (غالباً سر): الملف بيترفض. الرسالة فيها مكان بس، مفيهاش القيمة."""


# أنواع الأعمدة -> نوع الـPolicy
_COL_TO_POLICY = {"PASSWORD": "SECRET"}


class TokenVault:
    """Same (type, value) -> same token inside one file, بقرار الـPolicy.

    TOKEN  : بيتخزن في mapping (بيتحفظ مشفّر) وبيرجع في unmask
    REDACT : إزالة نهائية، مبتتخزنش ومبترجعش
    KEEP   : القيمة زي ما هي (قيم ثابتة مسموحة بس)
    BLOCK  : SecretBlocked والملف بيترفض
    """

    def __init__(self, policy=None):
        self.policy = policy or default_policy()
        self.mapping = {}
        self._by_value = {}
        self.external = None   # fn(type, value) -> token: the session's token, so one value keeps one token
        self.removed = []      # [(type, original)] في الذاكرة بس، لفحص التسريب. مبتتحفظش أبداً.

    def replace(self, etype, value, where="cell"):
        ptype = _COL_TO_POLICY.get(etype, etype)
        action, _ = self.policy.action_for(ptype, value)
        if action is Action.BLOCK:
            raise SecretBlocked(f"{ptype} found in {where}: file rejected")
        if action is Action.KEEP:
            return value
        if action is Action.REDACT:
            self.removed.append((ptype, value))
            return "[[SECRET_REMOVED]]" if ptype == "SECRET" else f"[[REDACTED_{ptype}]]"
        return self._token(ptype, value)

    def token_for(self, etype, value):          # توافق مع الكود القديم
        return self.replace(etype, value)

    def _token(self, etype, value):
        # بالحرف (مش canonical): الملف المسترجع لازم يطابق الأصل بالظبط (أرقام عربي / مسافات / إلخ)
        key = (etype, value)
        if key not in self._by_value and self.external is not None:
            try:
                tok = self.external(etype, value)
            except Exception:
                tok = None
            if tok:
                self._by_value[key] = tok
                self.mapping.setdefault(tok, value)
        if key not in self._by_value:
            while True:
                tok = f"[[{etype}_{secrets.token_hex(6).upper()}]]"
                if tok not in self.mapping:
                    break
            self._by_value[key] = tok
            self.mapping[tok] = value
        return self._by_value[key]

    def check_map(self):
        """كل القيم الأصلية (المتخزنة والمتشالة) لفحص التسريب في الملف الناتج."""
        m = dict(self.mapping)
        for i, (t, v) in enumerate(self.removed):
            m[f"[[{t}_{i:08X}]]"] = v
        return m


# ---------------------------------------------------------------- cell logic
def _to_text(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    if isinstance(v, str):
        return v
    return None  # dates etc. are left untouched


# A cell that is only a number ("7013", "12,500.50", "15%"): the model recognizers (GLiNER) guess "address" on such
# a bare value. The rule-based recognizers (phone, national ID, card, IBAN, ...) still look at it.
_NUMERIC_CELL = re.compile(r"[+\-]?\s*\d[\d\s.,\u066c\u066b'%]*")


@functools.lru_cache(maxsize=8192)
def _free_text_dets(text):
    """Detections for one piece of text. They depend only on the text, so a value that repeats in a
    table (a department, a job title) is analysed once: the NER models are slow on a CPU."""
    if _NUMERIC_CELL.fullmatch(text.strip()):
        with rules_only():
            return tuple(_resolve(detect(text) + find_addresses(text), text))
    return tuple(_resolve(detect(text) + find_addresses(text), text))


def mask_free_text(text, vault, where="cell"):
    """Mask sensitive spans inside free text. Returns (new_text, [types])."""
    dets = list(_free_text_dets(text))
    if not dets:
        return text, []
    local, out, chk = {}, text, text
    for d in sorted(dets, key=lambda d: d.start, reverse=True):
        rep_ = vault.replace(d.type, d.value, where)
        if rep_ in vault.mapping:
            local[rep_] = d.value
            mark = "[[T]]"            # للـvalidate: التوكن محايد (أرقام الـhex جواه ممكن تتقرا كبيانات حساسة)
        elif rep_ == d.value:
            mark = "[[KEPT]]"         # قيمة مسموح بيها (KEEP): مش تسريب
        else:
            mark = rep_               # REDACT
        out = out[:d.start] + rep_ + out[d.end:]
        chk = chk[:d.start] + mark + chk[d.end:]
    ok, _ = validate(chk, local)
    if not ok:  # fail-closed: redact the entire cell (constant marker, nothing stored)
        vault.removed.append(("CELL", text))
        return "[[REDACTED_CELL]]", ["REDACTED"]
    return out, [d.type for d in dets]


def _make_mask_fn(vault, stats):
    def fn(sheet, header, col_type, value):
        import datetime as _dt
        if col_type in ("DOB", "CARD_EXPIRY") and isinstance(value, _dt.date):
            text = value.strftime("%d/%m/%Y")      # a real date cell is masked too, not skipped
        else:
            text = _to_text(value)
        if text is None or text.strip().lower() in NULLISH or col_type == "SKIP":
            return value
        where = f"{sheet}/{header}" if header else f"{sheet}"
        if col_type:
            stats[(sheet, header, col_type)] += 1
            return vault.replace(col_type, text, where)
        new, types = mask_free_text(text, vault, where)
        for t in types:
            stats[(sheet, header, t)] += 1
        return new if types else value
    fn.masking = True          # xlsx_extras: pictures and pivot tables are only touched when masking
    return fn


def _make_unmask_fn(mapping, stats):
    def fn(sheet, header, col_type, value):
        if not isinstance(value, str) or "[[" not in value:
            return value

        def sub(m):
            tok = m.group(0)
            if tok in mapping:
                stats[("restored",)] += 1
                return mapping[tok]
            stats[("unknown_token",)] += 1
            return tok
        return TOKEN_RE.sub(sub, value)
    return fn


# ---------------------------------------------------------------- file I/O
def _process_csv(src, dst, fn, header_row, overrides):
    raw = open(src, "rb").read()
    for enc in ("utf-8-sig", "cp1256"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("Cannot decode CSV (tried utf-8 and cp1256)")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text, newline=""), dialect))
    if not rows:
        raise ValueError("Empty file")

    types = []
    out = []
    for i, row in enumerate(rows, start=1):
        if i < header_row:
            out.append([fn("csv", None, None, c) for c in row])
        elif i == header_row:
            types = [classify_header(h, overrides) for h in row]
            out.append(row)
        else:
            new = []
            for j, c in enumerate(row):
                t = types[j] if j < len(types) else None
                h = rows[header_row - 1][j] if j < len(types) else None
                new.append(fn("csv", h, t, c))
            out.append(new)

    with open(dst, "w", encoding="utf-8-sig", newline="") as f:  # BOM so Excel shows Arabic
        csv.writer(f, delimiter=dialect.delimiter).writerows(out)


_STR_LITERAL = re.compile(r'"((?:[^"]|"")*)"')
_HF_NAMES = ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter")


def _m(fn, label, text):
    """يمرّر نص عادي على نفس منطق الخلايا (بيتحمي وبيرجع في unmask)."""
    if not isinstance(text, str) or not text:
        return text
    out = fn(label, None, None, text)
    return out if isinstance(out, str) else text


def _mask_formula(fn, label, formula, sheet_map):
    def repl(m):
        inner = m.group(1).replace('""', '"')
        out = _m(fn, label, inner)
        return '"' + out.replace('"', '""') + '"'
    f = _STR_LITERAL.sub(repl, formula)
    for old, new in sheet_map.items():
        f = f.replace(f"'{old}'!", f"'{new}'!").replace(f"{old}!", f"{new}!")
    return f


def _rename_sensitive_sheets(wb, fn, stats):
    mapping, used = {}, {w.title for w in wb.worksheets}
    for i, ws in enumerate(wb.worksheets, start=1):
        old = ws.title
        if _m(fn, "(sheet name)", old) != old:
            new = f"Sheet_{i}"
            while new in used:
                new += "_"
            used.add(new)
            mapping[old] = new
    for old, new in mapping.items():
        wb[old].title = new
        stats[("sheet_names_replaced",)] += 1
    return mapping


def _mask_header_footer(ws, fn):
    for name in _HF_NAMES:
        hf = getattr(ws, name, None)
        if hf is None:
            continue
        for side in ("left", "center", "right"):
            part = getattr(hf, side, None)
            if part is not None and part.text:
                part.text = _m(fn, ws.title, part.text)


def _scrub_workbook_properties(wb):
    p = wb.properties
    for attr in ("creator", "lastModifiedBy", "title", "subject", "description",
                 "keywords", "category", "contentStatus"):
        setattr(p, attr, None)
    cdp = getattr(wb, "custom_doc_props", None)
    if cdp is not None and getattr(cdp, "props", None):
        del cdp.props[:]


def _process_xlsx(src, dst, fn, header_row, overrides, stats):
    from openpyxl import load_workbook
    from openpyxl.comments import Comment
    wb = load_workbook(src)
    sheet_map = _rename_sensitive_sheets(wb, fn, stats)

    scopes = [("(workbook)", wb.defined_names)]
    scopes += [(w.title, getattr(w, "defined_names", None)) for w in wb.worksheets]
    for label, names in scopes:
        if not names:
            continue
        for _, dn in list(names.items()):
            if isinstance(dn.attr_text, str):
                dn.attr_text = _mask_formula(fn, label, dn.attr_text, sheet_map)

    for ws in wb.worksheets:
        _mask_header_footer(ws, fn)
        headers = [c.value for c in ws[header_row]] if ws.max_row >= header_row else []
        types = [classify_header(h, overrides) for h in headers]
        for row in ws.iter_rows(min_row=1):
            for cell in row:
                if type(cell).__name__ == "MergedCell":
                    continue
                if cell.comment is not None:
                    old = cell.comment
                    cell.comment = Comment(_m(fn, ws.title, old.text) or "", "GOVSHIELD",
                                           height=old.height, width=old.width)
                link = cell.hyperlink
                if link is not None:
                    tip, disp = _m(fn, ws.title, link.tooltip), _m(fn, ws.title, link.display)
                    if link.target:
                        cell.hyperlink = _m(fn, ws.title, link.target)
                        cell.hyperlink.tooltip, cell.hyperlink.display = tip, disp
                    else:
                        link.tooltip, link.display = tip, disp
                if cell.data_type == "f":
                    if isinstance(cell.value, str):
                        new = _mask_formula(fn, ws.title, cell.value, sheet_map)
                        if new != cell.value:
                            cell.value = new
                            stats[("formula_cells_masked",)] += 1
                    else:
                        stats[("formula_cells_skipped",)] += 1
                    continue
                if cell.row == header_row:
                    continue
                idx = cell.column - 1
                t = types[idx] if (cell.row > header_row and idx < len(types)) else None
                h = headers[idx] if (cell.row > header_row and idx < len(headers)) else None
                cell.value = fn(ws.title, h, t, cell.value)
    import xlsx_extras
    xlsx_extras.process_workbook(
        wb, fn, stats, sheet_map, masking=getattr(fn, "masking", False),
        mask_text=lambda label, text: _m(fn, label, text),
        mask_formula=lambda label, f: _mask_formula(fn, label, f, sheet_map))
    _scrub_workbook_properties(wb)
    wb.save(dst)

def process_file(src, dst, fn, stats, header_row=1, overrides=None):
    ext = os.path.splitext(src)[1].lower()
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("Output path must differ from input path")
    if ext in (".csv", ".tsv", ".txt"):
        _process_csv(src, dst, fn, header_row, overrides)
    elif ext == ".xlsx":
        _process_xlsx(src, dst, fn, header_row, overrides, stats)
    else:
        raise ValueError("Unsupported file type. Use .csv or .xlsx (save .xls as .xlsx first)")


# ---------------------------------------------------------------- encrypted mapping
def _fernet(key_file, create):
    from cryptography.fernet import Fernet
    if os.path.exists(key_file):
        key = open(key_file, "rb").read().strip()
    elif create:
        key = Fernet.generate_key()
        with open(key_file, "wb") as f:
            f.write(key)
    else:
        raise FileNotFoundError(f"Key file not found: {key_file}")
    return Fernet(key)


def save_mapping(mapping, map_file, key_file):
    data = json.dumps(mapping, ensure_ascii=False).encode("utf-8")
    with open(map_file, "wb") as f:
        f.write(_fernet(key_file, create=True).encrypt(data))


def load_mapping(map_file, key_file):
    from cryptography.fernet import InvalidToken
    token = open(map_file, "rb").read()
    try:
        return json.loads(_fernet(key_file, create=False).decrypt(token).decode("utf-8"))
    except InvalidToken:
        raise ValueError("Wrong key for this mapping file")

import html
import zipfile

_MIN_NEEDLE = 4
_XML_PARTS = (".xml", ".rels", ".vml")


class LeakDetected(RuntimeError):
    """الملف الناتج لسه فيه قيمة أصلية: بيترفض ويتمسح (fail-closed)."""


def _needles(mapping):
    """القيمة الأصلية -> الـToken (بنتجاهل القيم القصيرة جدًا)."""
    return {str(v): t for t, v in mapping.items() if len(str(v).strip()) >= _MIN_NEEDLE}


def _leak_in(data, name, needles):
    text = data.decode("utf-8", errors="ignore")
    views = [text]
    if name.lower().endswith(_XML_PARTS):
        views.append(html.unescape(text))          # &amp; و &#1571; وغيره
    elif name == "(csv)":
        views.append(text.replace('""', '"'))      # علامات التنصيص المزدوجة في CSV
    # a token is random hex ([[ADDRESS_401C482005C2]]), so a short numeric original such as
    # 48200 can appear inside one by chance. A token is not a leak: look only at what is
    # left once the tokens are taken out.
    views = [TOKEN_RE.sub("\x00", v) for v in views]
    # purely numeric originals (a salary, a budget) are short and common: match them only as
    # a whole run of digits, never inside a longer one (1500000), and never inside styling parts or
    # drawing coordinates (theme gradients, EMU offsets). Real cell values live in the other
    # parts; text typed inside a drawing sits in <a:t> and is still checked.
    lname = name.lower()
    styling = lname.startswith(("xl/theme/", "xl/styles", "ppt/theme/", "word/theme/", "word/styles"))
    drawing = lname.startswith(("xl/drawings/", "ppt/drawings/", "word/drawings/"))
    num_views = views
    if drawing:
        num_views = [" ".join(re.findall(r"<a:t>(.*?)</a:t>", v, re.S)) for v in views]
    for value, token in needles.items():
        if re.fullmatch(r"[\d.,\s]+", value):
            if styling:
                continue
            pat = re.compile(r"(?<!\d)" + re.escape(value) + r"(?!\d)")
            if any(pat.search(v) for v in num_views):
                return token
            continue
        if any(value in v for v in views):
            return token
    return None


def _is_number(v):
    return re.fullmatch(r"[\d.,\s]+", v) is not None


def _shared_strings(z):
    try:
        x = z.read("xl/sharedStrings.xml").decode("utf-8", errors="ignore")
    except KeyError:
        return []
    return ["".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))
            for si in re.findall(r"<si\b[^>]*/>|<si\b.*?</si>", x, re.S)]


def _sheet_number_leak(xml, shared, numeric_needles):
    """A plain number the policy leaves visible (a price, a quantity) often equals some salary by chance.
    In a worksheet a number is a leak only in a column that holds tokens (a column that was masked, so a bare
    number left in it is a cell the masker missed). A column with no tokens at all is a column left visible
    on purpose. Returns the token of the leaked value, or None."""
    cells = []
    for m in re.finditer(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", xml, re.S):
        attrs, body = m.group(1), m.group(2) or ""
        ref = re.search(r'\br="([A-Z]+)\d+"', attrs)
        if not ref:
            continue
        t = re.search(r'\bt="(\w+)"', attrs)
        t = t.group(1) if t else "n"
        v = re.search(r"<v>(.*?)</v>", body, re.S)
        cells.append((ref.group(1), t, v.group(1).strip() if v else "", body))
    token_cols = set()
    for col, t, v, body in cells:
        if t == "s" and v.isdigit() and int(v) < len(shared):
            txt = shared[int(v)]
        elif t == "inlineStr":
            txt = "".join(re.findall(r"<t[^>]*>(.*?)</t>", body, re.S))
        else:
            continue
        if TOKEN_RE.search(txt):
            token_cols.add(col)
    for col, t, v, _body in cells:
        if t not in ("n", "") or col not in token_cols or not v:
            continue
        for value, token in numeric_needles.items():
            try:
                same = float(v) == float(value.replace(",", "").replace(" ", ""))
            except ValueError:
                same = v == value.strip()
            if same:
                return token
    return None


def _verify_output(dst, mapping):
    """آخر خط دفاع: بيدوّر على أي قيمة أصلية في الملف الناتج. الرسالة مفيهاش القيمة نفسها."""
    needles = _needles(mapping)
    if not needles:
        return

    def fail(token, part):
        m = re.match(r"\[\[([A-Z][A-Z_]*)_[0-9A-F]+\]\]", token)
        kind = m.group(1) if m else "sensitive"
        raise LeakDetected(f"masked output rejected: an original {kind} value was still found in {part}")

    if zipfile.is_zipfile(dst):
        with zipfile.ZipFile(dst) as z:
            shared = None
            text_needles = {k: v for k, v in needles.items() if not _is_number(k)}
            num_needles = {k: v for k, v in needles.items() if _is_number(k)}
            for info in z.infolist():
                token = _leak_in(info.filename.encode("utf-8"), "(name)", needles)
                if token:
                    fail(token, "a file name inside the archive")
                data = z.read(info)
                if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", info.filename):
                    token = _leak_in(data, info.filename, text_needles)     # words: anywhere in the sheet
                    if not token and num_needles:                          # numbers: only in a masked column
                        if shared is None:
                            shared = _shared_strings(z)
                        token = _sheet_number_leak(data.decode("utf-8", errors="ignore"), shared, num_needles)
                else:
                    token = _leak_in(data, info.filename, needles)
                if token:
                    fail(token, info.filename)
    else:
        with open(dst, "rb") as f:
            token = _leak_in(f.read(), "(csv)", needles)
        if token:
            fail(token, "the output file")
# ---------------------------------------------------------------- public API
def mask_file(src, dst, map_file=None, key_file=None, header_row=1, overrides=None,
              image_mode="redact", image_vault=None, policy=None):
    if os.path.splitext(src)[1].lower() in _OCR_EXTS:
        # images / scanned PDFs via OCR.
        #   image_mode="redact": black boxes, irreversible, no mapping or key file
        #   image_mode="token" : tokens on white boxes + encrypted mapping (restores the AI's text reply)
        from ocr_engine import protect_file
        r = protect_file(src, dst, image_mode, image_vault)
        if image_mode == "token":
            r["map_file"] = map_file or dst + ".map.enc"
            r["key_file"] = key_file or dst + ".key"
            save_mapping(r["mapping"], r["map_file"], r["key_file"])
        return r
    map_file = map_file or dst + ".map.enc"
    key_file = key_file or dst + ".key"
    overrides = {_hnorm(k): v.upper() for k, v in (overrides or {}).items()}
    bad = set(overrides.values()) - VALID_TYPES
    if bad:
        raise ValueError(f"Invalid type(s) {bad}. Valid: {sorted(VALID_TYPES)}")

    vault, stats = TokenVault(policy), Counter()
    try:
        process_file(src, dst, _make_mask_fn(vault, stats), stats, header_row, overrides)
        _verify_output(dst, vault.check_map())
    except BaseException:
        # fail-closed: never leave a partial or unverified output; never delete the source
        if os.path.abspath(dst) != os.path.abspath(src) and os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        raise
    save_mapping(vault.mapping, map_file, key_file)
    return {"output": dst, "map_file": map_file, "key_file": key_file,
            "unique_tokens": len(vault.mapping), "stats": stats}


def unmask_file(src, dst, map_file=None, key_file=None, header_row=1):
    if os.path.splitext(src)[1].lower() in _OCR_EXTS:
        raise ValueError("The image itself cannot be restored. To restore the AI's text reply, "
                         "use restore_text_file() with the image's mapping and key")
    map_file = map_file or src + ".map.enc"
    key_file = key_file or src + ".key"
    mapping = load_mapping(map_file, key_file)
    stats = Counter()
    process_file(src, dst, _make_unmask_fn(mapping, stats), stats, header_row)
    return {"output": dst, "stats": stats}


def restore_text_file(src, dst, map_file, key_file):
    """Put the original values back into a plain-text AI reply that contains tokens."""
    mapping = load_mapping(map_file, key_file)
    text = open(src, "r", encoding="utf-8").read()
    stats = Counter()

    def sub(m):
        tok = m.group(0)
        if tok in mapping:
            stats[("restored",)] += 1
            return mapping[tok]
        stats[("unknown_token",)] += 1
        return tok
    with open(dst, "w", encoding="utf-8", newline="") as f:
        f.write(TOKEN_RE.sub(sub, text))
    return {"output": dst, "stats": stats}
