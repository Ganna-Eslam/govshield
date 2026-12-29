"""Build the files the person asked for from an answer, on this computer, without any extra library.

The model only picks a format name (`output`), a title and an optional short text (`report`).
The files are built here from the already computed result, never from model-written code:
  csv, json, xlsx (openpyxl, already shipped), docx (plain XML), html (self-contained, inline SVG
  charts, no script), md/txt. PDF is the same html report printed by the browser, which shapes Arabic
  correctly; the extension page does the printing.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import math
import re
import zipfile
from html import escape

FORMATS = ("csv", "xlsx", "json", "html", "docx", "md", "txt")
REQUESTABLE = FORMATS + ("pdf", "png", "svg")
_AR = re.compile(r"[\u0600-\u06FF]")
_NUM = re.compile(r"^[+-]?\d+(\.\d+)?$")
PALETTE = ["#2563eb", "#0ea5a4", "#f59e0b", "#e11d48", "#7c3aed", "#16a34a", "#0891b2", "#9333ea"]


ICON_EMOJI = {"money": "\U0001F4B0", "people": "\U0001F465", "chart": "\U0001F4CA", "cart": "\U0001F6D2", "calendar": "\U0001F4C5",
              "place": "\U0001F4CD", "star": "\u2B50", "warning": "\u26A0\uFE0F", "time": "\u23F1\uFE0F", "building": "\U0001F3E2",
              "percent": "\uFF05", "trophy": "\U0001F3C6", "health": "\U0001F3E5", "school": "\U0001F393", "box": "\U0001F4E6",
              "up": "\U0001F4C8", "down": "\U0001F4C9", "target": "\U0001F3AF", "phone": "\U0001F4DE", "mail": "\u2709\uFE0F"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _theme(style=None, chart=None) -> dict:
    """Colours for one look. `style` is the validated dict from the sandbox; anything else falls back to the light default."""
    style = style if isinstance(style, dict) else {}
    dark = style.get("theme") == "dark"
    colors = [c for c in (style.get("colors") or []) if isinstance(c, str) and _HEX.match(c)] or list(PALETTE)
    for pick in ((chart or {}).get("color"), style.get("accent")):
        if isinstance(pick, str) and _HEX.match(pick):
            colors = [pick] + [c for c in colors if c != pick]
            break
    bg = style.get("background") if isinstance(style.get("background"), str) and _HEX.match(style.get("background")) else None
    if dark:
        th = {"text": "#e6edf7", "muted": "#9fb0c8", "kpi": "#7db4ff", "bg": bg or "#0b1424", "card": "#0f1b2d",
              "border": "#26364f", "head": "#1d3557", "headtext": "#e6edf7", "axis": "#3a4b66", "title": "#9cc2ff"}
    else:
        th = {"text": "#0f172a", "muted": "#64748b", "kpi": "#1e3a8a", "bg": bg or "#f1f5f9", "card": "#ffffff",
              "border": "#e2e8f0", "head": "#1e3a8a", "headtext": "#ffffff", "axis": "#cbd5e1", "title": "#1e3a8a"}
    th["colors"] = colors
    th["dark"] = dark
    return th


def icon_of(chart: dict) -> str:
    return ICON_EMOJI.get(str((chart or {}).get("icon") or ""), "")


def _is_rtl(*texts) -> bool:
    return any(_AR.search(str(t or "")) for t in texts)


def _cell(v):
    """Numbers stay numbers in xlsx/json; everything else is text."""
    if v is None:
        return None
    s = str(v)
    if _NUM.match(s) and len(s.lstrip("+-").split(".")[0]) <= 15:
        return float(s) if "." in s else int(s)
    return s


def _num(v):
    try:
        x = float(str(v).replace(",", ""))
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 1000 or x == int(x) else f"{x:,.2f}"


# ------------------------------------------------------------------ svg charts
def svg_chart(chart: dict, width: int = 560, style=None) -> str:
    th = _theme(style, chart)
    pal = th["colors"]
    kind = chart.get("chart")
    rows = [r for r in (chart.get("rows") or []) if r]
    cols = chart.get("columns") or []
    title = escape(str(chart.get("title") or ""))
    if kind == "kpi":
        v = _num(rows[0][0]) if rows else None
        label = escape(str(cols[0])) if cols else ""
        shown = escape(_fmt(v)) if v is not None else escape(str(rows[0][0]) if rows else "")
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 110" width="100%" direction="ltr">'
                f'<text x="{width/2}" y="62" text-anchor="middle" font-size="44" font-weight="700" fill="{th["kpi"]}">{shown}</text>'
                f'<text x="{width/2}" y="94" text-anchor="middle" font-size="14" fill="{th["muted"]}">{label}</text></svg>')
    pts = [(str(r[0]) if r[0] is not None else "", _num(r[1]) if len(r) > 1 else None) for r in rows]
    pts = [(a, b) for a, b in pts if b is not None][:24]
    if not pts:
        return ""
    if kind == "pie":
        tot = sum(abs(b) for _, b in pts) or 1
        cx, cy, rad, ang, parts = 110, 110, 100, -math.pi / 2, []
        for i, (a, b) in enumerate(pts):
            sweep = abs(b) / tot * 2 * math.pi
            x1, y1 = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
            ang += sweep
            x2, y2 = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
            big = 1 if sweep > math.pi else 0
            col = pal[i % len(pal)]
            if len(pts) == 1:
                parts.append(f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="{col}"/>')
            else:
                parts.append(f'<path d="M{cx},{cy} L{x1:.1f},{y1:.1f} A{rad},{rad} 0 {big} 1 {x2:.1f},{y2:.1f} Z" fill="{col}"/>')
            parts.append(f'<rect x="240" y="{14 + i*20}" width="12" height="12" fill="{col}"/>'
                         f'<text x="258" y="{25 + i*20}" font-size="13" fill="{th["text"]}">\u2068{escape(a[:26])}\u2069  {abs(b)/tot*100:.0f}%</text>')
        h = max(220, 30 + 20 * len(pts))
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h}" width="100%" direction="ltr">{"".join(parts)}</svg>'
    lo, hi = min(0, min(b for _, b in pts)), max(0, max(b for _, b in pts))
    span = (hi - lo) or 1
    if kind == "line":
        w, h, pad = width, 240, 36
        xs = [pad + i * (w - 2 * pad) / max(1, len(pts) - 1) for i in range(len(pts))]
        ys = [h - pad - (b - lo) / span * (h - 2 * pad) for _, b in pts]
        line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
        dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{pal[0]}"/>' for x, y in zip(xs, ys))
        step = max(1, len(pts) // 8)
        labs = "".join(f'<text x="{xs[i]:.1f}" y="{h-12}" text-anchor="middle" font-size="11" fill="{th["muted"]}">{escape(pts[i][0][:12])}</text>'
                       for i in range(0, len(pts), step))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" direction="ltr">'
                f'<polyline points="{line}" fill="none" stroke="{pal[0]}" stroke-width="2.5"/>{dots}{labs}'
                f'<text x="6" y="14" font-size="11" fill="{th["muted"]}">{escape(_fmt(hi))}</text></svg>')
    # bar: horizontal, label left, value right
    lab_w, bar_h, gap = 150, 20, 8
    h = 10 + len(pts) * (bar_h + gap)
    inner = width - lab_w - 90
    out = []
    for i, (a, b) in enumerate(pts):
        y = 6 + i * (bar_h + gap)
        wd = max(2.0, abs(b) / (max(abs(lo), abs(hi)) or 1) * inner)
        out.append(f'<text x="{lab_w-8}" y="{y+14}" text-anchor="end" font-size="12" fill="{th["text"]}">{escape(a[:22])}</text>'
                   f'<rect x="{lab_w}" y="{y}" width="{wd:.1f}" height="{bar_h}" rx="3" fill="{pal[0]}"/>'
                   f'<text x="{lab_w+wd+6:.1f}" y="{y+14}" font-size="12" fill="{th["text"]}">{escape(_fmt(b))}</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h}" width="100%" direction="ltr">{"".join(out)}</svg>'


# ------------------------------------------------------------------ builders
def _csv(columns, rows) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue().encode("utf-8-sig")


def _json(title, columns, rows, charts, report) -> bytes:
    recs = [{c: _cell(v) for c, v in zip(columns, r)} for r in rows]
    doc = {"title": title, "report": report, "rows": recs,
           "charts": [{"title": c.get("title"), "chart": c.get("chart"), "columns": c.get("columns"),
                       "rows": [[_cell(v) for v in r] for r in c.get("rows", [])]} for c in charts]}
    return json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")


def _xlsx(title, columns, rows, charts, report) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = Workbook()
    ws = wb.active
    rtl = _is_rtl(title, *columns)
    ws.title = (re.sub(r"[\[\]:*?/\\]", " ", title or "Result")[:28] or "Result")

    def fill(sheet, cols, data):
        sheet.append(list(cols))
        for c in sheet[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1E3A8A")
            c.alignment = Alignment(horizontal="center")
        for r in data:
            sheet.append([_cell(v) for v in r])
        for i, c in enumerate(cols, 1):
            width = max([len(str(c))] + [len(str(r[i - 1])) for r in data[:200] if len(r) >= i and r[i - 1] is not None])
            sheet.column_dimensions[sheet.cell(1, i).column_letter].width = min(48, max(10, width + 3))
        sheet.sheet_view.rightToLeft = rtl
        sheet.freeze_panes = "A2"

    if columns:
        fill(ws, columns, rows)
    elif report:
        ws.append([report])
    used = {ws.title}
    for i, ch in enumerate(charts, 1):
        name = (re.sub(r"[\[\]:*?/\\]", " ", str(ch.get("title") or f"Chart {i}"))[:28] or f"Chart {i}")
        while name in used:
            name = f"{name[:25]} {i}"
        used.add(name)
        fill(wb.create_sheet(name), ch.get("columns") or [], ch.get("rows") or [])
    if report and columns:
        wr = wb.create_sheet("Report"[:28])
        wr.append([report])
        wr.sheet_view.rightToLeft = rtl
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _md(title, columns, rows, charts, report) -> bytes:
    def table(cols, data):
        esc = lambda v: ("" if v is None else str(v)).replace("|", "\\|").replace("\n", " ")
        return "\n".join(["| " + " | ".join(esc(c) for c in cols) + " |", "|" + " --- |" * len(cols)] +
                         ["| " + " | ".join(esc(v) for v in r) + " |" for r in data])
    parts = [f"# {title}" if title else ""]
    if report:
        parts.append(report)
    if columns:
        parts.append(table(columns, rows))
    for ch in charts:
        parts.append(f"## {ch.get('title') or ch.get('chart')}\n\n" + table(ch.get("columns") or [], ch.get("rows") or []))
    return ("\n\n".join(p for p in parts if p) + "\n").encode("utf-8")


def _txt(title, columns, rows, charts, report) -> bytes:
    def block(cols, data):
        return "\n".join(["\t".join(map(str, cols))] + ["\t".join("" if v is None else str(v) for v in r) for r in data])
    parts = [title or "", report or ""]
    if columns:
        parts.append(block(columns, rows))
    for ch in charts:
        parts.append(str(ch.get("title") or ch.get("chart")) + "\n" + block(ch.get("columns") or [], ch.get("rows") or []))
    return ("\n\n".join(p for p in parts if p) + "\n").encode("utf-8")


def html_report(title, columns, rows, charts, report, rtl=None, style=None) -> str:
    th = _theme(style)
    ncol = (style or {}).get("columns") if isinstance((style or {}).get("columns"), int) else 0
    rtl = _is_rtl(title, report, *columns) if rtl is None else rtl
    d = "rtl" if rtl else "ltr"

    def table(cols, data, cap=200):
        head = "".join(f"<th>{escape(str(c))}</th>" for c in cols)
        body = "".join("<tr>" + "".join(f"<td>{escape('' if v is None else str(v))}</td>" for v in r) + "</tr>"
                       for r in data[:cap])
        more = f'<p class="muted">{len(data)-cap} …</p>' if len(data) > cap else ""
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{more}"

    def heading(c):
        ic = icon_of(c)
        return (ic + " " if ic else "") + str(c.get("title") or "")

    cards = "".join(f'<section class="card"><h2>{escape(heading(c))}</h2>{svg_chart(c, 560, style)}</section>' for c in charts)
    rep = "".join(f"<p>{escape(p)}</p>" for p in (report or "").split("\n") if p.strip())
    tbl = f'<section class="card">{table(columns, rows)}</section>' if columns else ""
    return (f'<!doctype html><html lang="{"ar" if rtl else "en"}" dir="{d}"><head><meta charset="utf-8">'
            f'<title>{escape(title or "GovShield")}</title><style>'
            f'body{{font-family:"Segoe UI",Tahoma,Arial,sans-serif;background:{th["bg"]};color:{th["text"]};margin:0;padding:24px;'
            '-webkit-print-color-adjust:exact;print-color-adjust:exact}'
            f'h1{{font-size:22px;margin:0 0 14px;color:{th["title"]}}}h2{{font-size:15px;margin:0 0 8px}}'
            f'.card{{background:{th["card"]};border:1px solid {th["border"]};border-radius:12px;padding:16px;margin:0 0 14px;'
            'break-inside:avoid}'
            f'.grid{{display:grid;grid-template-columns:{("repeat(%d,1fr)" % ncol) if 1 <= ncol <= 3 else "repeat(auto-fit,minmax(340px,1fr))"};gap:14px}}'
            f'table{{border-collapse:collapse;width:100%;font-size:13px}}th{{background:{th["head"]};color:{th["headtext"]};padding:6px 10px}}'
            f'td{{padding:5px 10px;border-bottom:1px solid {th["border"]}}}.muted{{color:{th["muted"]}}}'
            + ('' if th["dark"] else '@media print{body{background:#fff;padding:0}.card{border-color:#cbd5e1}}') +
            f'</style></head><body><h1>{escape(title or "")}</h1>{rep}'
            f'<div class="grid">{cards}</div>{tbl}</body></html>')


def _docx(title, columns, rows, charts, report) -> bytes:
    rtl = _is_rtl(title, report, *columns)
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def run(text, bold=False, size=22, color=None):
        rp = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") + f'<w:sz w:val="{size}"/>' + ("<w:rtl/>" if rtl else "")
        return f'<w:r><w:rPr>{rp}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'

    def para(text, bold=False, size=22):
        ppr = "<w:pPr>" + ("<w:bidi/>" if rtl else "") + "</w:pPr>"
        return f"<w:p>{ppr}{run(text, bold, size)}</w:p>"

    def table(cols, data):
        def tc(t, head=False):
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="1E3A8A"/>' if head else ""
            t = ("" if t is None else str(t))
            r = run(t, bold=head, size=20, color="FFFFFF" if head else None)
            return f'<w:tc><w:tcPr>{shade}</w:tcPr><w:p><w:pPr>{"<w:bidi/>" if rtl else ""}</w:pPr>{r}</w:p></w:tc>'
        borders = "".join(f'<w:{s} w:val="single" w:sz="4" w:color="CBD5E1"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        tp = f'<w:tblPr><w:tblW w:w="5000" w:type="pct"/>{"<w:bidiVisual/>" if rtl else ""}<w:tblBorders>{borders}</w:tblBorders></w:tblPr>'
        trs = "<w:tr>" + "".join(tc(c, True) for c in cols) + "</w:tr>"
        trs += "".join("<w:tr>" + "".join(tc(v) for v in r) + "</w:tr>" for r in data[:500])
        return f"<w:tbl>{tp}{trs}</w:tbl><w:p/>"

    body = []
    if title:
        body.append(para(title, True, 36))
    for line in (report or "").split("\n"):
        if line.strip():
            body.append(para(line))
    if columns:
        body.append(table(columns, rows))
    for ch in charts:
        body.append(para(str(ch.get("title") or ch.get("chart") or ""), True, 26))
        body.append(table(ch.get("columns") or [], ch.get("rows") or []))
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{"".join(body)}'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
           '</w:body></w:document>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


_MIME = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "json": "application/json", "html": "text/html", "md": "text/markdown", "txt": "text/plain",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def build_files(title: str, columns: list, rows: list, charts: list, report: str = "", style=None) -> list[dict]:
    """Every format that makes sense for this answer: [{format, name, mime, b64}] (best-effort: a failing builder is skipped)."""
    title, report = (title or "")[:120], (report or "")[:6000]
    charts = charts or []
    makers = {
        "html": lambda: html_report(title, columns, rows, charts, report, None, style).encode("utf-8"),
        "xlsx": lambda: _xlsx(title, columns, rows, charts, report),
        "docx": lambda: _docx(title, columns, rows, charts, report),
        "md": lambda: _md(title, columns, rows, charts, report),
        "json": lambda: _json(title, columns, rows, charts, report),
        "txt": lambda: _txt(title, columns, rows, charts, report),
    }
    if columns:
        makers["csv"] = lambda: _csv(columns, rows)
    elif charts:
        makers["csv"] = lambda: _csv(charts[0].get("columns") or [], charts[0].get("rows") or [])
    base = re.sub(r"[^\w\u0600-\u06FF -]+", "", title).strip().replace(" ", "_")[:40] or "govshield_result"
    out = []
    for fmt in FORMATS:
        make = makers.get(fmt)
        if not make:
            continue
        try:
            data = make()
        except Exception:
            continue
        out.append({"format": fmt, "name": f"{base}.{fmt}", "mime": _MIME[fmt], "b64": base64.b64encode(data).decode("ascii")})
    return out
