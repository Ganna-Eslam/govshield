"""Time budgets for the file paths. Budgets are ~10x what a 2-core laptop needs, so they only fail
on a real slowdown (for example the old row-by-row empty-row check in table_load: 100k rows 4.9 s -> 0.4 s).
Full numbers: python tests/bench_files.py  (see docs/PERFORMANCE.md)."""
import time

import pytest

import bench_files as B

pytest.importorskip("docx")


def timed(fn):
    t0 = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t0


def test_table_load_100k_csv_rows_under_5s():
    from govshield_data.table_load import table_load_bytes
    data = B.make_csv(100_000)
    t, sec = timed(lambda: table_load_bytes("big.csv", data))
    assert t.n_rows == 100_000
    assert sec < 5, f"table_load took {sec:.1f}s for 100k rows"


@pytest.mark.parametrize("case, budget", [
    ("table_load XLSX", 10), ("mask_file XLSX (reversible)", 10), ("mask_file CSV (reversible)", 5),
    ("DOCX masking", 5), ("table question (group + avg)", 5),
])
def test_quick_sizes_within_budget(case, budget, quick_results):
    r = next(x for x in quick_results if x["case"] == case)
    assert r["seconds"] < budget, f"{case}: {r['seconds']:.1f}s (budget {budget}s)"


@pytest.fixture(scope="module")
def quick_results():
    return B.run(B.QUICK)
