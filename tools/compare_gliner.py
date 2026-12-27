"""Compare GLiNER models on independent test files, with the SAME labels and threshold the product uses.

    python tools/compare_gliner.py --models urchade/gliner_multi_pii-v1 D:\\models\\gliner_ft ^
        --data eval/ner_bakeoff/dataset_holdout.json tests/dataset/hard.jsonl

Data formats: bakeoff json  [{"text":..., "spans":[["PERSON", start, end], ...]}]
              jsonl         {"text":..., "entities":[{"type":"PERSON","start":..,"end":..}]}
Only PERSON and ADDRESS gold are used. Adopt a fine-tuned model only if PERSON recall does not drop.
"""
import argparse
import json
from pathlib import Path

LABELS = ["person", "full name", "address", "street address"]
TYPE = {"person": "PERSON", "full name": "PERSON", "address": "ADDRESS", "street address": "ADDRESS"}


def load(path):
    p = Path(path)
    if p.suffix == ".jsonl":
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        return [(r["text"], {(e["type"], e["start"], e["end"]) for e in r.get("entities", [])
                             if e["type"] in ("PERSON", "ADDRESS")}) for r in rows]
    rows = json.loads(p.read_text(encoding="utf-8"))
    return [(r["text"], {(t, s, e) for t, s, e in r.get("spans", []) if t in ("PERSON", "ADDRESS")}) for r in rows]


def predict(model, text, thr):
    out = set()
    for e in model.predict_entities(text, LABELS, threshold=thr):
        out.add((TYPE[e["label"]], e["start"], e["end"]))
    return out


def score(model, rows, thr):
    res = {}
    for typ in ("PERSON", "ADDRESS"):
        tp = fp = gold_n = any_ov = 0
        fa = empty = 0
        for text, gold in rows:
            g = {x for x in gold if x[0] == typ}
            pr = {x for x in predict(model, text, thr) if x[0] == typ}
            tp += len(g & pr); fp += len(pr - g); gold_n += len(g)
            any_ov += sum(any(a < y and x < b for _, x, y in pr) for _, a, b in g)
            if not g:
                empty += 1; fa += bool(pr)
        p = tp / max(1, tp + fp); r = tp / max(1, gold_n)
        res[typ] = dict(P=round(p, 3), R=round(r, 3), F1=round(2 * p * r / max(1e-9, p + r), 3),
                        R_any_overlap=round(any_ov / max(1, gold_n), 3), gold=gold_n, false_alarm_sentences=f"{fa}/{empty}")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--threshold", type=float, default=0.3)
    a = ap.parse_args()
    from gliner import GLiNER
    datasets = {Path(d).name: load(d) for d in a.data}
    for m in a.models:
        model = GLiNER.from_pretrained(m, local_files_only=Path(m).exists())
        for name, rows in datasets.items():
            print(f"\n=== {m} | {name} ({len(rows)} rows) ===")
            for typ, v in score(model, rows, a.threshold).items():
                print(f"  {typ}: {v}")


if __name__ == "__main__":
    main()
