"""Large-file performance benchmark for the file paths (synthetic data only).

Run from the repo root:   python tests/bench_files.py            (full sizes, prints a Markdown table)
                          python tests/bench_files.py --quick    (small sizes, a few seconds)
Results on one machine are in docs/PERFORMANCE.md. tests/test_file_performance.py runs the quick
sizes with generous time budgets so a big slowdown fails the suite.
"""
from __future__ import annotations

import io
import os
import random
import sys
import tempfile
import time
import tracemalloc

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "none")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "privacy-engine", "files")):
    if p not in sys.path:
        sys.path.insert(0, p)

FIRST = ["أحمد", "محمد", "منى", "سارة", "كريم", "يوسف", "هبة", "عمر", "نور", "مريم"]
LAST = ["محمود", "علي", "حسن", "سيد", "إبراهيم", "عبدالله", "فتحي", "شوقي"]
DEPTS = ["المبيعات", "المحاسبة", "الموارد البشرية", "تكنولوجيا المعلومات", "الشؤون القانونية"]
CITIES = ["القاهرة", "الجيزة", "الإسكندرية", "المنصورة", "أسيوط"]
FULL = {"csv_rows": 100_000, "xlsx_rows": 20_000, "mask_rows": 2_000, "docx_paragraphs": 300,
        "qa_rows": 100_000}
QUICK = {"csv_rows": 5_000, "xlsx_rows": 1_000, "mask_rows": 200, "docx_paragraphs": 40, "qa_rows": 5_000}


def fake_nid(rng):
    return f"2{rng.randint(70, 99):02d}{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}" \
           f"{rng.choice(['01', '02', '21', '88'])}{rng.randint(10000, 99999)}"


def rows(n, seed=7):
    rng = random.Random(seed)
    for i in range(n):
        yield [f"{rng.choice(FIRST)} {rng.choice(LAST)}", fake_nid(rng), f"010{rng.randint(10_000_000, 99_999_999)}",
               rng.choice(DEPTS), rng.choice(CITIES), str(rng.randint(5_000, 40_000)),
               f"20{rng.randint(10, 24)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"]


HEADER = ["الاسم", "الرقم القومي", "الموبايل", "القسم", "المدينة", "الراتب", "تاريخ التعيين"]


def make_csv(n) -> bytes:
    out = io.StringIO()
    out.write(",".join(HEADER) + "\n")
    for r in rows(n):
        out.write(",".join(r) + "\n")
    return out.getvalue().encode("utf-8-sig")


def make_xlsx(n) -> bytes:
    from openpyxl import Workbook
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Data")
    ws.append(HEADER)
    for r in rows(n):
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_docx(n) -> bytes:
    import docx
    rng = random.Random(3)
    d = docx.Document()
    for i in range(n):
        if i % 3 == 0:
            d.add_paragraph(f"المواطن {rng.choice(FIRST)} {rng.choice(LAST)} رقمه القومي {fake_nid(rng)} "
                            f"وموبايله 010{rng.randint(10_000_000, 99_999_999)}.")
        else:
            d.add_paragraph("تمت مراجعة الطلب وإحالته للإدارة المختصة لاستكمال الإجراءات خلال المدة القانونية.")
    t = d.add_table(rows=20, cols=3)
    for r in range(20):
        t.cell(r, 0).text, t.cell(r, 1).text, t.cell(r, 2).text = rng.choice(FIRST), fake_nid(rng), "ملاحظة"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def measure(fn):
    """Time without the memory tracer (it slows Python code a lot), then peak memory in a second run."""
    t0 = time.perf_counter()
    fn()
    elapsed = time.perf_counter() - t0
    tracemalloc.start()
    fn()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return None, elapsed, peak / 2**20


def run(sizes) -> list[dict]:
    from govshield_data.table_load import table_load_bytes
    results = []

    def add(name, size_desc, data, fn):
        _, sec, mb = measure(fn)
        results.append({"case": name, "size": size_desc, "input_kb": len(data) / 1024, "seconds": sec,
                        "peak_mb": mb})

    csv_b = make_csv(sizes["csv_rows"])
    add("table_load CSV", f"{sizes['csv_rows']:,} rows x 7", csv_b, lambda: table_load_bytes("a.csv", csv_b))
    xlsx_b = make_xlsx(sizes["xlsx_rows"])
    add("table_load XLSX", f"{sizes['xlsx_rows']:,} rows x 7", xlsx_b, lambda: table_load_bytes("a.xlsx", xlsx_b))

    from file_masker import mask_file
    small = make_xlsx(sizes["mask_rows"])
    small_csv = make_csv(sizes["mask_rows"])
    with tempfile.TemporaryDirectory() as tmp:
        for ext, data in ((".xlsx", small), (".csv", small_csv)):
            src, dst = os.path.join(tmp, "in" + ext), os.path.join(tmp, "out" + ext)
            with open(src, "wb") as f:
                f.write(data)
            add(f"mask_file {ext[1:].upper()} (reversible)", f"{sizes['mask_rows']:,} rows x 7", data,
                lambda s=src, d=dst: mask_file(s, d))

    from docx_masker import protect_docx_bytes      # adds privacy-engine to sys.path
    import pipeline
    docx_b = make_docx(sizes["docx_paragraphs"])
    add("DOCX masking", f"{sizes['docx_paragraphs']} paragraphs + 20-row table", docx_b,
        lambda: protect_docx_bytes(docx_b, session_id=pipeline.new_session()))

    import table_qa
    from govshield_data import parse_and_validate
    qa_b = make_csv(sizes["qa_rows"])
    t = table_load_bytes("q.csv", qa_b)
    kinds = table_qa.guess_kinds(t.df)
    schema = table_qa.build_schema(t.df, kinds, lambda s: [])
    alias = {c["name"]: c["alias"] for c in table_qa.columns_view(schema)}
    plan = parse_and_validate({"version": 1, "group_by": [alias["القسم"]],
                               "metrics": [{"op": "count", "as": "n"},
                                           {"op": "avg", "column": alias["الراتب"], "as": "avg", "round": 2}]},
                              schema, n_rows=len(t.df))
    add("table question (group + avg)", f"{sizes['qa_rows']:,} rows", qa_b,
        lambda: table_qa.run(plan, schema, t.df, "en"))
    return results


def markdown(results) -> str:
    lines = ["| Case | Size | Input | Time | Peak memory (Python) |", "| --- | --- | ---: | ---: | ---: |"]
    for r in results:
        lines.append(f"| {r['case']} | {r['size']} | {r['input_kb']:,.0f} KB | {r['seconds']:.2f} s | "
                     f"{r['peak_mb']:,.0f} MB |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(markdown(run(QUICK if "--quick" in sys.argv else FULL)))
