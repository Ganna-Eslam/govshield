"""Independent check: random tables, answers recomputed with exact fractions and plain Python.

The reference below shares no code with the engine (no Decimal rounding helper, no parser, no
grouping code), so a bug in one cannot hide a bug in the other.
"""
import random
from fractions import Fraction

import pandas as pd
import pytest

from govshield_data import TableSchema, execute_plan, parse_and_validate

CITIES = ["Cairo", "Giza", "Alex", "Aswan"]


def make_table(rng, n):
    rows = []
    for _ in range(n):
        rows.append({
            "city": rng.choice(CITIES),
            "amount": None if rng.random() < 0.1 else f"{rng.randint(-5000, 500000) / 100:.2f}",
        })
    return pd.DataFrame(rows)


def half_up(fr: Fraction, places: int) -> Fraction:
    scale = 10 ** places
    x = fr * scale
    n = (abs(x) * 2 + 1) // 2           # round half away from zero
    return Fraction(n if x >= 0 else -n, scale)


def reference(df, threshold):
    out = {}
    total_all = Fraction(0)
    for city, amt in zip(df["city"], df["amount"]):
        if pd.isna(amt):
            continue
        v = Fraction(amt)
        if v <= threshold:
            continue
        out.setdefault(city, []).append(v)
        total_all += v
    res = {}
    for city, vals in out.items():
        s = sum(vals)
        vs = sorted(vals)
        k = len(vs)
        med = vs[k // 2] if k % 2 else (vs[k // 2 - 1] + vs[k // 2]) / 2
        res[city] = dict(n=k, s=s, avg=half_up(s / k, 2), lo=vs[0], hi=vs[-1], med=med,
                         share=half_up(s * 100 / total_all, 2) if total_all else None)
    return res


@pytest.mark.parametrize("seed", range(25))
def test_engine_matches_independent_reference(seed):
    rng = random.Random(seed)
    df = make_table(rng, rng.randint(1, 400))
    threshold = Fraction(rng.randint(-50, 2000))
    schema = TableSchema.from_columns([("city", "category"), ("amount", "currency")])
    plan = parse_and_validate({
        "version": 1, "group_by": ["col_1"],
        "filters": [{"column": "col_2", "op": "gt", "value": int(threshold)}],
        "metrics": [{"op": "count", "column": "col_2", "as": "n"}, {"op": "sum", "column": "col_2", "as": "s"},
                    {"op": "avg", "column": "col_2", "as": "avg"}, {"op": "min", "column": "col_2", "as": "lo"},
                    {"op": "max", "column": "col_2", "as": "hi"}, {"op": "median", "column": "col_2", "as": "med"},
                    {"op": "pct_of_total", "column": "col_2", "as": "share"}]}, schema)
    got = execute_plan(plan, schema, df)
    want = reference(df, threshold)
    assert {r[0] for r in got.rows} == set(want)
    for city, n, s, avg, lo, hi, med, share in got.rows:
        w = want[city]
        assert n == w["n"]
        assert Fraction(s) == w["s"]
        assert Fraction(avg) == w["avg"]
        assert Fraction(lo) == w["lo"] and Fraction(hi) == w["hi"]
        assert Fraction(med) == w["med"]
        assert (share is None and w["share"] is None) or Fraction(share) == w["share"]


@pytest.mark.parametrize("seed", range(5))
def test_totals_agree_with_pandas_within_float_error(seed):
    rng = random.Random(100 + seed)
    df = make_table(rng, 300)
    schema = TableSchema.from_columns([("city", "category"), ("amount", "currency")])
    plan = parse_and_validate({"version": 1, "group_by": ["col_1"],
                               "metrics": [{"op": "sum", "column": "col_2", "as": "s"}]}, schema)
    got = {r[0]: float(r[1]) for r in execute_plan(plan, schema, df).rows if r[1] is not None}
    ref = df.assign(a=pd.to_numeric(df["amount"])).groupby("city")["a"].sum()
    for city, v in got.items():
        assert v == pytest.approx(ref[city], abs=1e-6)
