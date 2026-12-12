"""تقييم الكشف: Precision / Recall / F1 لكل نوع + زمن الاستجابة + اختبار الجدول + تقرير صادق بالحدود.

  python tests/evaluate.py [data.jsonl]          # الافتراضي: tests/dataset/data.jsonl (500 جملة)
  بيكتب: tests/dataset/report.md و report.json
Recall هنا = تغطية (80% من القيمة الحقيقية مغطاة بأي كشف): ده اللي بيقيس التسريب فعلاً.
"""
import csv
import json
import math
import os
import statistics
import sys
import tempfile
import time
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("detection", "files", "policy"):
    sys.path.insert(0, os.path.join(BASE, "privacy-engine", sub))
from detect import detect  # noqa: E402

DATA = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "tests", "dataset", "data.jsonl")
OUT_DIR = os.path.dirname(DATA)
MIN_N = 20          # أقل من كده الرقم مش موثوق


def overlap(a_s, a_e, b_s, b_e):
    return max(0, min(a_e, b_e) - max(a_s, b_s))


def wilson(k, n, z=1.96):
    """حدود الثقة 95% لنسبة (أصدق من رقم واحد لما العينة صغيرة)."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def pct(x):
    return f"{x:.1%}"


def evaluate_sentences(path):
    gold_total, gold_hit, gold_type_ok = Counter(), Counter(), Counter()
    det_total, det_ok = Counter(), Counter()
    misses, false_pos, times = [], [], []
    leaky = n = neg_total = neg_fp = 0
    detect("warm up 29801011234567")            # أول نداء بيحمّل حاجات: مبنحسبوش في الزمن

    with open(path, encoding="utf-8") as f:
        for line in f:
            ex = json.loads(line)
            text, gold = ex["text"], ex["entities"]
            t0 = time.perf_counter()
            dets = detect(text)
            times.append((time.perf_counter() - t0) * 1000)
            n += 1
            leaked = False
            if not gold:
                neg_total += 1
                neg_fp += bool(dets)

            for g in gold:
                gold_total[g["type"]] += 1
                glen = g["end"] - g["start"]
                covered = sum(overlap(g["start"], g["end"], d.start, d.end) for d in dets)
                if covered >= 0.8 * glen:
                    gold_hit[g["type"]] += 1
                    if any(d.type == g["type"] and overlap(g["start"], g["end"], d.start, d.end) > 0 for d in dets):
                        gold_type_ok[g["type"]] += 1
                else:
                    leaked = True
                    misses.append((g["type"], text[g["start"]:g["end"]], text))

            for d in dets:
                det_total[d.type] += 1
                if any(g["type"] == d.type and overlap(g["start"], g["end"], d.start, d.end) > 0 for g in gold):
                    det_ok[d.type] += 1
                else:
                    false_pos.append((d.type, d.value, text))
            leaky += leaked

    rows = []
    for t in sorted(set(gold_total) | set(det_total)):
        rec = gold_hit[t] / gold_total[t] if gold_total[t] else None
        pre = det_ok[t] / det_total[t] if det_total[t] else None
        f1 = 2 * rec * pre / (rec + pre) if rec and pre else 0.0
        lo, hi = wilson(gold_hit[t], gold_total[t])
        rows.append({"type": t, "gold": gold_total[t], "recall": rec, "recall_ci": [lo, hi],
                     "detected": det_total[t], "precision": pre, "f1": f1,
                     "type_accuracy": (gold_type_ok[t] / gold_hit[t]) if gold_hit[t] else None,
                     "low_n": gold_total[t] < MIN_N})
    micro_hit, micro_gold = sum(gold_hit.values()), sum(gold_total.values())
    micro_ok, micro_det = sum(det_ok.values()), sum(det_total.values())
    times_sorted = sorted(times)
    lat = {"n": len(times), "mean_ms": statistics.mean(times), "median_ms": statistics.median(times),
           "p95_ms": times_sorted[int(0.95 * (len(times) - 1))], "max_ms": max(times)}
    return {"rows": rows, "sentences": n, "leaky": leaky, "negatives": neg_total, "negatives_with_fp": neg_fp,
            "micro_recall": micro_hit / micro_gold if micro_gold else 0,
            "micro_precision": micro_ok / micro_det if micro_det else 0,
            "latency": lat, "misses": misses, "false_pos": false_pos}


def evaluate_table():
    """الجدول: قيم معروفة في أعمدة وملاحظات. لازم صفر قيمة أصلية في الملف الناتج + رجوع مطابق."""
    csv_path = os.path.join(OUT_DIR, "table.csv")
    gold_path = os.path.join(OUT_DIR, "table_gold.json")
    if not (os.path.exists(csv_path) and os.path.exists(gold_path)):
        return None
    import file_masker                                    # noqa: PLC0415
    gold = json.load(open(gold_path, encoding="utf-8"))
    values = []
    for g in gold:
        values += g["cells"]
        import re
        values += re.findall(r"01[0125]\d{8}|[23]\d{13}", g["note"])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        dst, back = os.path.join(tmp, "m.csv"), os.path.join(tmp, "b.csv")
        t0 = time.perf_counter()
        res = file_masker.mask_file(csv_path, dst)
        t_mask = time.perf_counter() - t0
        masked = open(dst, encoding="utf-8-sig").read()
        leaked = sorted({v for v in values if v in masked})
        file_masker.unmask_file(dst, back)
        rows_o = list(csv.reader(open(csv_path, encoding="utf-8-sig", newline="")))
        rows_b = list(csv.reader(open(back, encoding="utf-8-sig", newline="")))
    return {"rows": len(rows_o) - 1, "values_checked": len(values), "leaked_values": len(leaked),
            "roundtrip_identical": rows_o == rows_b, "tokens": res["unique_tokens"], "mask_seconds": t_mask}


def ner_status():
    try:
        import ner                                       # noqa: PLC0415
    except Exception:                                    # noqa: BLE001
        return "unknown"
    off = [m for m in (ner.AR_MODEL, ner.EN_MODEL) if m.lower() == "none"]
    return "disabled" if len(off) == 2 else ("partly disabled" if off else "enabled")


def write_report(r, table):
    ner = ner_status()
    L = ["# GovShield: تقرير التقييم", "",
         f"- الجمل: **{r['sentences']}** (منهم {r['negatives']} جملة سليمة)",
         f"- NER: **{ner}**",
         f"- جمل فيها تسريب واحد على الأقل: **{r['leaky']}/{r['sentences']}**",
         f"- جمل سليمة اتعلّم فيها حاجة غلط: **{r['negatives_with_fp']}/{r['negatives']}**",
         f"- Recall الكلي (تغطية): **{pct(r['micro_recall'])}**، Precision الكلي: **{pct(r['micro_precision'])}**", "",
         "## لكل نوع", "",
         "| النوع | عدد | Recall | حدود 95% | مكتشف | Precision | F1 | نوع صح | ملاحظة |",
         "|---|---:|---:|---|---:|---:|---:|---:|---|"]
    for x in r["rows"]:
        L.append(f"| {x['type']} | {x['gold']} | {pct(x['recall']) if x['recall'] is not None else '-'} | "
                 f"{pct(x['recall_ci'][0])}–{pct(x['recall_ci'][1])} | {x['detected']} | "
                 f"{pct(x['precision']) if x['precision'] is not None else '-'} | {x['f1']:.2f} | "
                 f"{pct(x['type_accuracy']) if x['type_accuracy'] is not None else '-'} | "
                 f"{'عينة صغيرة' if x['low_n'] else ''} |")
    lat = r["latency"]
    L += ["", "## زمن الاستجابة (كشف جملة واحدة، بعد التسخين)", "",
          f"متوسط {lat['mean_ms']:.1f} ms، وسيط {lat['median_ms']:.1f} ms، p95 {lat['p95_ms']:.1f} ms، أقصى {lat['max_ms']:.1f} ms",
          ""]
    if table:
        L += ["## الجدول (ملف CSV)", "",
              f"- {table['rows']} صف، {table['values_checked']} قيمة حساسة اتفحصت",
              f"- قيم أصلية فضلت في الملف الناتج: **{table['leaked_values']}**",
              f"- الرجوع (unmask) مطابق للأصل: **{'نعم' if table['roundtrip_identical'] else 'لا'}**",
              f"- زمن التغطية: {table['mask_seconds']:.2f} ثانية", ""]
    if r["misses"]:
        L += ["## أمثلة تسريب (أول 10)", ""] + [f"- [{t}] `{v}` في: {s}" for t, v, s in r["misses"][:10]] + [""]
    if r["false_pos"]:
        L += ["## أمثلة إنذار كاذب (أول 10)", ""] + [f"- [{t}] `{v}` في: {s}" for t, v, s in r["false_pos"][:10]] + [""]
    L += ["## حدود التقييم (لازم تتقرا قبل الاعتماد على الأرقام)", "",
          "- **بيانات اصطناعية**: الجمل متولّدة من قوالب ثابتة والقيم عشوائية. الأرقام متفائلة ولا تمثل بيانات حقيقية؛ "
          "الصياغات والأخطاء الإملائية وجداول الجهات الفعلية هتبان فيها نقاط ضعف مش ظاهرة هنا.",
          "- **الأنواع السياقية** (ضريبي، سجل تجاري، ملف طبي، رقم وظيفي...) بتتكشف بس بوجود كلمة مفتاحية جنبها؛ "
          "بدونها مش هتتكشف، وده مقصود.",
          "- **الأسماء**: القاموس + قواعد السياق. الأسماء النادرة اللي مش في names_extra.txt بتتفوّت لو الـNER مقفول؛ "
          f"حالة الـNER في التشغيل ده: {ner}. الأسماء الإنجليزية مبتتكشفش من غير الـNER الإنجليزي.",
          "- **الكلمات الملتبسة** (نور، حسن...) بتتحمي بس بسياق؛ جملة زي «كلمت نور» من غير لقب مش هتتحمي إلا بوضع GOVSHIELD_AMBIGUOUS=strict.",
          "- **عينات صغيرة**: الأنواع اللي عددها أقل من 20 مظللة، وحدود الثقة (Wilson 95%) بتوضح قد إيه الرقم مش مؤكد.",
          "- Recall بيقيس التغطية بأي نوع؛ عمود «نوع صح» بيبيّن لو الكشف اتسجّل بنوع مختلف (بيأثر على الـPolicy).",
          "- الصور (OCR) مش داخلة في التقييم ده، وجودتها بتعتمد على محرك الـOCR.",
          "- الزمن اتقاس على جهازك الحالي بنص قصير؛ مع الـNER مفعّل أو نصوص طويلة هيزيد كتير.", ""]
    with open(os.path.join(OUT_DIR, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    slim = {k: v for k, v in r.items() if k not in ("misses", "false_pos")}
    slim["table"] = table
    with open(os.path.join(OUT_DIR, "report.json"), "w", encoding="utf-8") as f:
        json.dump(slim, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    r = evaluate_sentences(DATA)
    table = evaluate_table()
    print(f"{'TYPE':16} {'GOLD':>5} {'RECALL':>8} {'DETECTED':>9} {'PRECISION':>10} {'F1':>6}")
    for x in r["rows"]:
        rec = f"{x['recall']:.2%}" if x["recall"] is not None else "-"
        pre = f"{x['precision']:.2%}" if x["precision"] is not None else "-"
        print(f"{x['type']:16} {x['gold']:5} {rec:>8} {x['detected']:9} {pre:>10} {x['f1']:6.2f}"
              f"{'  (small n)' if x['low_n'] else ''}")
    print(f"\nExamples with at least one leak: {r['leaky']}/{r['sentences']}")
    print(f"Clean sentences wrongly flagged: {r['negatives_with_fp']}/{r['negatives']}")
    lat = r["latency"]
    print(f"Latency ms: mean {lat['mean_ms']:.1f}, median {lat['median_ms']:.1f}, p95 {lat['p95_ms']:.1f}, max {lat['max_ms']:.1f}")
    if table:
        print(f"Table: leaked values {table['leaked_values']}/{table['values_checked']}, "
              f"roundtrip identical: {table['roundtrip_identical']}")
    print("\n--- MISSED (leaks), first 15 ---")
    for t, v, text in r["misses"][:15]:
        print(f"[{t}] {v!r}   in: {text}")
    print("\n--- FALSE POSITIVES, first 10 ---")
    for t, v, text in r["false_pos"][:10]:
        print(f"[{t}] {v!r}   in: {text}")
    write_report(r, table)
    print(f"\nreport: {os.path.join(OUT_DIR, 'report.md')}")
