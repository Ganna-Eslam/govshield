# -*- coding: utf-8 -*-
"""GovShield NER bake-off: which model should find names and addresses (Egyptian Arabic + English)?

Run on your own computer (it downloads the models from Hugging Face):
    pip install gliner transformers torch        (only what is missing)
    python eval\\ner_bakeoff\\run_bakeoff.py
All data is synthetic (made-up combinations of common names). Nothing here is real personal data.

What it measures, per label (PERSON, ADDRESS), by character:
  recall     share of the sensitive characters that were found   <- the one that matters: a miss is a leak
  precision  share of what was found that was really sensitive
  leak       share of sensitive spans NOT covered at least 80 percent (those would reach the AI)
and each model ALONE and UNIONED with the current GovShield rules (the real pipeline is a union).
"""
import json, os, random, statistics, sys, time

# The bake-off must download models, so switch off the offline mode the pinned-model tests may have set in this shell.
for _v in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
    os.environ.pop(_v, None)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ENGINE = os.path.join(ROOT, "privacy-engine", "detection")

# ----------------------------------------------------------------------------- synthetic data
M = ["أحمد", "محمد", "محمود", "مصطفى", "عمر", "يوسف", "كريم", "خالد", "طارق", "هشام", "إبراهيم", "عبد الرحمن", "حسام", "وائل", "ياسر"]
F = ["فاطمة", "منى", "سارة", "نور", "هبة", "آية", "دعاء", "ريم", "نهى", "ياسمين", "أمنية", "هند", "غادة", "شيماء", "مروة"]
FAM = ["السيد", "عبد الله", "الشناوي", "حسن", "الجمل", "عثمان", "البنا", "الدسوقي", "فرج", "صالح", "المصري", "زكي", "نصار", "الطحان"]
LM = ["Ahmed", "Mohamed", "Mostafa", "Omar", "Youssef", "Karim", "Khaled", "Tarek", "Hesham", "Ibrahim"]
LF = ["Fatma", "Mona", "Sara", "Nour", "Heba", "Aya", "Doaa", "Reem", "Noha", "Yasmin", "Omnia", "Hend"]
LFAM = ["Hassan", "El-Sayed", "Abdallah", "Shenawy", "Othman", "Fouda", "Saleh", "Nassar", "Magdy", "Zaki"]
ST = ["شارع التحرير", "شارع مصطفى النحاس", "شارع الهرم", "شارع فيصل", "شارع الجمهورية", "شارع 9", "كورنيش النيل", "شارع الثورة"]
DIST = ["الدقي", "مدينة نصر", "المعادي", "الزمالك", "حدائق الأهرام", "سموحة", "الهرم", "التجمع الخامس", "6 أكتوبر", "شبرا"]
GOV = ["القاهرة", "الجيزة", "الإسكندرية", "الشرقية", "الدقهلية", "المنوفية"]
LST = ["El-Tahrir St", "Mostafa El-Nahas St", "Faisal St", "Nile Corniche", "Road 9", "El-Haram St"]
LDIST = ["Dokki", "Nasr City", "Maadi", "Zamalek", "Smouha", "New Cairo", "6th of October"]
LGOV = ["Cairo", "Giza", "Alexandria"]
BENIGN = ["الاجتماع هيكون يوم الأحد الساعة 10 الصبح", "ممكن تلخصلي الفقرة دي في 3 نقاط", "ما هي أفضل طرق مراجعة الكود؟",
          "Please summarise the attached quarterly report in five bullet points.", "How do I reset a forgotten router password?",
          "مصر من أكبر الدول في أفريقيا من حيث عدد السكان", "The Nile flows north through Egypt to the Mediterranean.",
          "عايز شرح لفكرة الـ recursion بمثال بسيط", "جامعة القاهرة من أقدم الجامعات في مصر", "Cairo is the capital of Egypt.",
          "الأهلي والزمالك من أشهر الأندية في الدوري", "Write a SQL query that groups sales by month.", "نور الشمس بتدخل الأوضة الصبح",
          "ورد وياسمين وفل من أحلى الريحة", "amal means hope in Arabic"]

def ar_name(r):
    first = r.choice(M + F)
    parts = [first, r.choice(M), r.choice(FAM)] if r.random() < .6 else [first, r.choice(FAM)]
    return " ".join(parts)

def en_name(r):
    return " ".join([r.choice(LM + LF), r.choice(LFAM)]) if r.random() < .8 else " ".join([r.choice(LM + LF), r.choice(LM), r.choice(LFAM)])

def ar_addr(r):
    s = f"{r.randint(1, 120)} {r.choice(ST)}، {r.choice(DIST)}"
    return s + (f"، {r.choice(GOV)}" if r.random() < .6 else "")

def en_addr(r):
    return f"{r.randint(1, 120)} {r.choice(LST)}, {r.choice(LDIST)}" + (f", {r.choice(LGOV)}" if r.random() < .6 else "")

def noisy(t, r):
    """Typical real-world damage: hamza/ta-marbuta variants, a missing space, swapped letters, odd casing."""
    c = r.random()
    if c < .25: return t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    if c < .45 and " " in t: i = r.choice([k for k, ch in enumerate(t) if ch == " "]); return t[:i] + t[i + 1:]
    if c < .65 and len(t) > 4: i = r.randint(1, len(t) - 3); return t[:i] + t[i + 1] + t[i] + t[i + 2:]
    if c < .8: return t.upper() if t.isascii() else t
    return t


def build(seed=7, n=400, noise=False):
    r = random.Random(seed)
    rows = []
    AR_T = [("اسمي {P} وبشتغل في شركة", "P"), ("العميل: {P}", "P"), ("تواصل مع المهندس {P} بكرة", "P"), ("اسم الموظف: {P}، القسم: المحاسبة", "P"),
            ("العنوان: {A}", "A"), ("ساكن في {A} من سنة", "A"), ("الشحنة هتتسلم في {A}", "A"),
            ("{P} ساكن في {A}", "PA"), ("بعتلي {P} رسالة من {A}", "PA"), ("الاسم: {P}\nالعنوان: {A}", "PA")]
    EN_T = [("My name is {P} and I work in finance", "P"), ("Customer: {P}", "P"), ("Please contact Eng. {P} tomorrow", "P"),
            ("Ship it to {A}", "A"), ("Address: {A}", "A"), ("{P} lives at {A}", "PA"), ("Name: {P}\nAddress: {A}", "PA")]
    for i in range(n):
        if r.random() < .12:
            rows.append({"text": r.choice(BENIGN), "spans": []}); continue
        en = r.random() < .3
        tpl, kind = r.choice(EN_T if en else AR_T)
        P = en_name(r) if en else ar_name(r)
        A = en_addr(r) if en else ar_addr(r)
        if noise:
            P, A = noisy(P, r), noisy(A, r)
        text, spans, i0 = "", [], 0
        for chunk in _split(tpl):
            if chunk == "{P}":
                spans.append(["PERSON", len(text), len(text) + len(P)]); text += P
            elif chunk == "{A}":
                spans.append(["ADDRESS", len(text), len(text) + len(A)]); text += A
            else:
                text += chunk
        rows.append({"text": text, "spans": spans})
    return rows

def _split(t):
    out, i = [], 0
    while i < len(t):
        j = min([k for k in (t.find("{P}", i), t.find("{A}", i)) if k >= 0], default=-1)
        if j < 0: out.append(t[i:]); break
        if j > i: out.append(t[i:j])
        out.append(t[j:j + 3]); i = j + 3
    return out

# ----------------------------------------------------------------------------- candidates
def baseline_runner():
    sys.path.insert(0, ENGINE)
    os.environ.setdefault("GOVSHIELD_NER_MODEL", "none"); os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
    from detect import detect
    def run(text):
        out = []
        for d in detect(text):
            t = str(d.type).upper()
            lab = "PERSON" if ("NAME" in t or "PERSON" in t) else "ADDRESS" if "ADDRESS" in t else None
            if lab: out.append((lab, d.start, d.end))
        return out
    return run

def hf_runner(model_id):
    from transformers import pipeline
    pipe = pipeline("token-classification", model=model_id, aggregation_strategy="simple", device=-1)
    PER = {"PER", "PERS", "PERSON"}; LOC = {"LOC", "LOCATION", "GPE", "FAC", "ADDRESS"}
    def run(text):
        out = []
        for e in pipe(text):
            g = str(e.get("entity_group", "")).upper().replace("B-", "").replace("I-", "")
            if g in PER: out.append(("PERSON", e["start"], e["end"]))
            elif g in LOC: out.append(("ADDRESS", e["start"], e["end"]))
        return out
    return run

def gliner_runner(model_id, thr, labels=("person", "full name", "address", "street address", "location")):
    from gliner import GLiNER
    m = GLiNER.from_pretrained(model_id)
    labels = list(labels)
    def run(text):
        out = []
        for e in m.predict_entities(text, labels, threshold=thr):
            l = e["label"].lower()
            out.append(("PERSON" if "person" in l or "name" in l else "ADDRESS", e["start"], e["end"]))
        return out
    return run

def combo(a, b):
    return lambda text: a(text) + b(text)

CANDIDATES = [  # (name, factory)
    ("camel-ner (current AR)", lambda: hf_runner("CAMeL-Lab/bert-base-arabic-camelbert-da-ner")),
    ("dslim bert-NER (current EN)", lambda: hf_runner("dslim/bert-base-NER")),
    ("xlm-roberta-ner-hrl (multi)", lambda: hf_runner("Davlan/xlm-roberta-base-ner-hrl")),
    ("wikineural-multi", lambda: hf_runner("Babelscape/wikineural-multilingual-ner")),
] + [(f"gliner_multi_pii-v1 @{t}", (lambda t=t: gliner_runner("urchade/gliner_multi_pii-v1", t))) for t in (0.3, 0.5)] \
  + [(f"gliner PROD labels (no location) @{t}", (lambda t=t: gliner_runner("urchade/gliner_multi_pii-v1", t, ("person", "full name", "address", "street address")))) for t in (0.2, 0.3, 0.4)] \
  + [("gliner PROD @0.3 + xlm-roberta", lambda: combo(gliner_runner("urchade/gliner_multi_pii-v1", 0.3, ("person", "full name", "address", "street address")), hf_runner("Davlan/xlm-roberta-base-ner-hrl")))] \
  + [(f"nvidia gliner-PII @{t}", (lambda t=t: gliner_runner("nvidia/gliner-PII", t))) for t in (0.3, 0.5)]

# ----------------------------------------------------------------------------- scoring
def score(rows, preds):
    res = {}
    for lab in ("PERSON", "ADDRESS"):
        tp = gold_n = pred_n = 0; spans = leaked = 0
        for row, pr in zip(rows, preds):
            g = set(); p = set()
            for l, s, e in row["spans"]:
                if l == lab: g |= set(range(s, e))
            for l, s, e in pr:
                if l == lab: p |= set(range(s, e))
            tp += len(g & p); gold_n += len(g); pred_n += len(p)
            for l, s, e in row["spans"]:
                if l != lab: continue
                spans += 1
                if len(set(range(s, e)) & p) / max(1, e - s) < 0.8: leaked += 1
        rec = tp / gold_n if gold_n else 0; prec = tp / pred_n if pred_n else 0
        res[lab] = {"recall": rec, "precision": prec, "leak": leaked / spans if spans else 0}
    return res

def evaluate(name, run, rows, base_preds):
    try:
        t0 = time.time(); preds, lat = [], []
        for row in rows:
            a = time.time(); preds.append(run(row["text"])); lat.append((time.time() - a) * 1000)
        alone = score(rows, preds)
        union = score(rows, [p + b for p, b in zip(preds, base_preds)]) if base_preds is not None else alone
        fp = sum(1 for row, pr in zip(rows, preds) if not row["spans"] and pr)
        benign = sum(1 for row in rows if not row["spans"])
        return {"name": name, "alone": alone, "union": union, "benign_fp": f"{fp}/{benign}",
                "p50_ms": round(statistics.median(lat), 1), "load_s": round(time.time() - t0, 1)}
    except Exception as ex:
        return {"name": name, "error": f"{type(ex).__name__}: {ex}"[:200]}

def fmt(x): return f"{x*100:5.1f}"

def main():
    try:
        import urllib.request
        urllib.request.urlopen("https://huggingface.co", timeout=10).close()
        print("huggingface.co reachable: yes")
    except Exception as ex:
        print("huggingface.co reachable: NO (%s). Check internet, VPN or proxy before going on." % type(ex).__name__)
        return
    import subprocess
    # dev = where thresholds are chosen. holdout = different seed, noisy spelling; only used to confirm.
    sets = {"dev": build(7, 400, False), "holdout": build(99, 400, True)}
    base = {}
    for k, rows in sets.items():
        path = os.path.join(HERE, "dataset_%s.json" % k)
        json.dump(rows, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print(f"{k}: {len(rows)} texts, {sum(len(r['spans']) for r in rows)} sensitive spans (synthetic)")
        # The GovShield engine forces Hugging Face offline mode when imported, so it runs in a child process.
        out = subprocess.run([sys.executable, os.path.abspath(__file__), "--baseline-worker", path], capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "GOVSHIELD_GLINER_MODEL": "none"})   # the baseline must be the rules ONLY
        if out.returncode != 0:
            print("baseline failed:", out.stderr[-500:]); return
        base[k] = [[tuple(x) for x in p] for p in json.loads(out.stdout.strip().splitlines()[-1])]
    results = []
    row0 = {"name": "GovShield rules only (baseline)"}
    for k, rows in sets.items():
        sc = score(rows, base[k])
        row0[k] = {"alone": sc, "union": sc, "benign_fp": "%d/%d" % (sum(1 for r, p in zip(rows, base[k]) if not r["spans"] and p), sum(1 for r in rows if not r["spans"])), "p50_ms": 0.0}
    results.append(row0)
    only = [a for a in sys.argv[1:]]
    for name, factory in CANDIDATES:
        if only and not any(o.lower() in name.lower() for o in only): continue
        print("running", name, "...", flush=True)
        try: run = factory()
        except Exception as ex:
            results.append({"name": name, "error": f"{type(ex).__name__}: {ex}"[:200]}); print("   skipped:", results[-1]["error"]); continue
        entry = {"name": name}
        for k, rows in sets.items():
            r = evaluate(name, run, rows, base[k])
            if "error" in r: entry = {"name": name, "error": r["error"]}; break
            entry[k] = r
        results.append(entry)
    json.dump(results, open(os.path.join(HERE, "results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k in sets:
        for mode, title in (("union", "UNIONED with the GovShield rules (what the product would do)"), ("alone", "the model ALONE (how good is the model itself)")):
            print("\n=== %s: %s ===" % (k.upper(), title))
            print("%-40s | person rec/leak | address rec/leak | benignFP | ms" % "model")
            for r in results:
                if "error" in r: print("%-40s | ERROR %s" % (r["name"][:40], r["error"][:80])); continue
                e = r[k]; u = e[mode]
                print("%-40s |  %s / %s   |  %s / %s    | %s  | %s" % (r["name"][:40], fmt(u["PERSON"]["recall"]), fmt(u["PERSON"]["leak"]),
                      fmt(u["ADDRESS"]["recall"]), fmt(u["ADDRESS"]["leak"]), e["benign_fp"], e["p50_ms"]))
    print("\nresults saved to", os.path.join(HERE, "results.json"))

if __name__ == "__main__":
    if "--baseline-worker" in sys.argv:
        _rows = json.load(open(sys.argv[sys.argv.index("--baseline-worker") + 1], encoding="utf-8"))
        _run = baseline_runner()
        print(json.dumps([_run(r["text"]) for r in _rows]))
    else:
        main()
