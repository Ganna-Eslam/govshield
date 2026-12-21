"""XLSX places the cell pass does not reach: data validation, conditional formatting, tables,
charts, pictures and pivot tables.

Called from file_masker._process_xlsx after the cells, with the same fn (mask or unmask), so every
text that is masked here comes back on unmask like a cell does.

| Place                     | What happens                                                         |
| ------------------------- | -------------------------------------------------------------------- |
| data validation           | list values, input message and error message go through fn          |
| conditional formatting    | string literals in rule formulas and "text contains" values         |
| table (ListObject)        | a name that holds a value becomes Table_N, formulas follow the name; |
|                           | calculated-column formulas and totals labels go through fn          |
| chart                     | title / axis / series text through fn; cached copies of cell text    |
|                           | are dropped (Excel rebuilds them from the masked cells); sheet       |
|                           | references follow renamed sheets                                     |
| picture                   | replaced by a blank picture of the same size (masking only)          |
| pivot table               | removed: its cache is a full copy of the source rows (masking only)  |

Everything left behind is still checked by file_masker._verify_output (fail-closed).
"""
from __future__ import annotations

import io
import re

_DV_TEXT = ("prompt", "promptTitle", "error", "errorTitle")
_CHART_TEXT = {"t", "v"}            # RegularTextRun.t, StrVal.v / SeriesLabel.v
_MAX_DEPTH = 40


def process_workbook(wb, fn, stats, sheet_map, masking: bool, mask_text, mask_formula) -> None:
    """mask_text(label, text) and mask_formula(label, formula) are file_masker's _m / _mask_formula
    already bound to fn and sheet_map."""
    renamed_tables = _tables(wb, stats, mask_text, mask_formula)
    if renamed_tables:
        _follow_table_names(wb, renamed_tables)
    for ws in wb.worksheets:
        _data_validation(ws, stats, mask_text)
        _conditional_formatting(ws, stats, mask_text, mask_formula)
        for chart in getattr(ws, "_charts", []):
            _chart(chart, ws.title, stats, mask_text, sheet_map)
        if masking:
            _pictures(ws, stats)
            _pivots(ws, stats)


# ------------------------------------------------------------------ data validation

def _data_validation(ws, stats, mask_text):
    dvs = getattr(ws, "data_validations", None)
    for dv in (dvs.dataValidation if dvs else []):
        changed = False
        for attr in ("formula1", "formula2"):
            f = getattr(dv, attr, None)
            if isinstance(f, str) and f.startswith('"') and f.endswith('"'):
                # an inline list: "أحمد محمد,منى سيد" -> every item on its own
                items = f[1:-1].split(",")
                new = ",".join(mask_text(ws.title, i) for i in items)
                if new != f[1:-1]:
                    setattr(dv, attr, f'"{new}"')
                    changed = True
            elif isinstance(f, str):
                new = mask_text(ws.title, f) if not f.startswith("=") else f
                if new != f:
                    setattr(dv, attr, new)
                    changed = True
        for attr in _DV_TEXT:
            v = getattr(dv, attr, None)
            if isinstance(v, str) and v:
                new = mask_text(ws.title, v)
                if new != v:
                    setattr(dv, attr, new)
                    changed = True
        if changed:
            stats[("data_validations_masked",)] += 1


# ------------------------------------------------------------------ conditional formatting

def _conditional_formatting(ws, stats, mask_text, mask_formula):
    for cf in ws.conditional_formatting:
        for rule in cf.rules:
            changed = False
            if rule.formula:
                new = [mask_formula(ws.title, f) if isinstance(f, str) else f for f in rule.formula]
                if new != list(rule.formula):
                    rule.formula = new
                    changed = True
            if isinstance(getattr(rule, "text", None), str) and rule.text:
                new = mask_text(ws.title, rule.text)
                if new != rule.text:
                    rule.text = new
                    changed = True
            if changed:
                stats[("conditional_rules_masked",)] += 1


# ------------------------------------------------------------------ tables

def _tables(wb, stats, mask_text, mask_formula):
    renamed, used, n = {}, set(), 0
    for ws in wb.worksheets:
        used |= set(ws.tables.keys())
    for ws in wb.worksheets:
        tables = ws.tables
        for old_key in list(tables.keys()):
            tab = tables[old_key]
            n += 1
            for col in tab.tableColumns or []:
                if isinstance(col.calculatedColumnFormula, str):
                    col.calculatedColumnFormula = mask_formula(ws.title, col.calculatedColumnFormula)
                elif col.calculatedColumnFormula is not None and getattr(col.calculatedColumnFormula,
                                                                         "attr_text", None):
                    col.calculatedColumnFormula.attr_text = mask_formula(
                        ws.title, col.calculatedColumnFormula.attr_text)
                if isinstance(col.totalsRowLabel, str):
                    col.totalsRowLabel = mask_text(ws.title, col.totalsRowLabel)
            name = tab.displayName or tab.name or old_key
            # names can hold a value (Clients_29801011234567) and must stay valid identifiers
            if mask_text("(table name)", name.replace("_", " ")) != name.replace("_", " ") \
                    or mask_text("(table name)", name) != name:
                new = f"Table_{n}"
                while new in used:
                    new += "_"
                used.add(new)
                renamed[name] = new
                tab.displayName = tab.name = new
                del tables[old_key]
                tables[new] = tab
                stats[("table_names_replaced",)] += 1
    return renamed


def _follow_table_names(wb, renamed):
    """Structured references (Clients_x[Salary]) must point at the new table name."""
    def fix(f):
        for old, new in renamed.items():
            f = re.sub(rf"(?<![A-Za-z0-9_.]){re.escape(old)}(?=\[)", new, f)
        return f
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f" and isinstance(cell.value, str):
                    cell.value = fix(cell.value)
    scopes = [wb.defined_names] + [getattr(w, "defined_names", None) for w in wb.worksheets]
    for names in scopes:
        for _, dn in list((names or {}).items()):
            if isinstance(dn.attr_text, str):
                dn.attr_text = fix(dn.attr_text)


# ------------------------------------------------------------------ charts

def _chart(chart, label, stats, mask_text, sheet_map):
    counts = {"text": 0, "cache": 0}
    seen = set()

    def walk(obj, depth):
        if obj is None or depth > _MAX_DEPTH or id(obj) in seen:
            return
        if isinstance(obj, (str, bytes, int, float, bool)):
            return
        seen.add(id(obj))
        if isinstance(obj, (list, tuple)):
            for item in obj:
                walk(item, depth + 1)
            return
        attrs = getattr(obj, "__dict__", None)
        if not attrs:
            return
        for key, value in list(attrs.items()):
            if key.startswith("_") and key not in ("_charts",):
                continue
            if key == "strCache" and value is not None:
                setattr(obj, key, None)          # cached copy of cell text: Excel rebuilds it
                counts["cache"] += 1
            elif key in _CHART_TEXT and isinstance(value, str) and value:
                new = mask_text(label, value)
                if new != value:
                    setattr(obj, key, new)
                    counts["text"] += 1
            elif key == "f" and isinstance(value, str) and sheet_map:
                for old, new in sheet_map.items():
                    value = value.replace(f"'{old}'!", f"'{new}'!").replace(f"{old}!", f"{new}!")
                setattr(obj, key, value)
            else:
                walk(value, depth + 1)

    walk(chart, 0)
    if counts["text"]:
        stats[("chart_texts_masked",)] += counts["text"]
    if counts["cache"]:
        stats[("chart_caches_dropped",)] += counts["cache"]


# ------------------------------------------------------------------ pictures and pivots

def _blank_png(src_image) -> io.BytesIO:
    from PIL import Image as PILImage
    try:
        with PILImage.open(io.BytesIO(src_image._data())) as im:
            size = im.size
    except Exception:
        size = (max(int(getattr(src_image, "width", 1) or 1), 1), max(int(getattr(src_image, "height", 1) or 1), 1))
    if size[0] * size[1] > 40_000_000:
        size = (1, 1)
    out = io.BytesIO()
    PILImage.new("RGB", size, "white").save(out, "PNG")
    out.seek(0)
    return out


def _pictures(ws, stats):
    for img in getattr(ws, "_images", []):
        width, height = img.width, img.height       # size on the sheet stays the same
        img.ref = _blank_png(img)
        img.format = "png"
        img.width, img.height = width, height
        stats[("pictures_blanked",)] += 1


def _pivots(ws, stats):
    pivots = getattr(ws, "_pivots", None)
    if pivots:
        stats[("pivot_tables_removed",)] += len(pivots)
        del pivots[:]
