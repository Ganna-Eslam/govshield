"""Fine-tune urchade/gliner_multi_pii-v1 on tools/gliner_data (labels: person, address) and compare before/after.

Kaggle: Notebook -> Settings: Accelerator = GPU (T4/P100), Internet = ON, add the Dataset that holds
train.json / val.json / test.json. Then, in the first cell:   !pip install -q gliner
and in the second cell paste this whole file and run it.
Result: /kaggle/working/gliner_ft/ (the model), /kaggle/working/gliner_ft.zip, /kaggle/working/report.json
"""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = "0"   # ONE gpu: with two, DataParallel breaks the LSTM (cuDNN error)
import glob
import json
import random
import shutil

import torch
torch.backends.cudnn.enabled = False        # the cuDNN LSTM kernel failed on Kaggle (CUDNN_STATUS_INTERNAL_ERROR); slower but works
from gliner import GLiNER

BASE = "urchade/gliner_multi_pii-v1"
LABELS = ["person", "address"]
THRESHOLD = 0.3                       # the same threshold the product uses
STEPS = int(os.environ.get("STEPS", "2000"))   # gliner ignores num_train_epochs: max_steps (default 10000 = 16 epochs) rules; more steps only memorises
OUT = "/kaggle/working/gliner_ft" if os.path.isdir("/kaggle/working") else "gliner_ft"

def find(name):
    hits = glob.glob(f"/kaggle/input/**/{name}", recursive=True) + glob.glob(f"**/{name}", recursive=True)
    if not hits:
        raise SystemExit(f"{name} not found: add the dataset to the notebook")
    return hits[0]

train = json.load(open(find("train.json"), encoding="utf-8"))
val = json.load(open(find("val.json"), encoding="utf-8"))
test = json.load(open(find("test.json"), encoding="utf-8"))
random.seed(1)
random.shuffle(train)
print("SCRIPT v4 | gpus visible:", torch.cuda.device_count(), "|", len(train), len(val), len(test))

# sentences that must NOT contain a person (the words the model took for names)
BUGS = ["اكتبلي رسالة رسمية باسمي ورقمي القومي وتليفوني", "عنواني Tanta", "my address is City: Tanta",
        "اسمي أحمد علي وعنواني طنطا", "المنصورة", "العنوان: شارع التحرير القاهرة",
        "ابعتلي عقدي بسرعة", "الوظيفة: مهندس", "اسمي سلمى رأفت", "Please contact Mona Hassan about the invoice"]

def spans(item):
    toks, pos, off = item["tokenized_text"], 0, []
    text = " ".join(toks)
    for t in toks:
        off.append((pos, pos + len(t)))
        pos += len(t) + 1
    gold = {(off[s][0], off[e][1], l) for s, e, l in item["ner"]}
    return text, gold

def evaluate(model, data, tag):
    model.eval() if hasattr(model, "eval") else None
    tp = {l: 0 for l in LABELS}; fp = dict(tp); fn = dict(tp); lenient = dict(tp)
    gold_n = dict(tp); fp_on_empty = 0; empty = 0
    for item in data:
        text, gold = spans(item)
        pred = {(p["start"], p["end"], p["label"]) for p in model.predict_entities(text, LABELS, threshold=THRESHOLD)}
        if not gold:
            empty += 1
            fp_on_empty += any(l == "person" for _, _, l in pred)
        for l in LABELS:
            g = {x for x in gold if x[2] == l}; p = {x for x in pred if x[2] == l}
            tp[l] += len(g & p); fp[l] += len(p - g); fn[l] += len(g - p); gold_n[l] += len(g)
            lenient[l] += sum(any(a < y and x < b for x, y, _ in p) for a, b, _ in g)
    res = {}
    for l in LABELS:
        pr = tp[l] / max(1, tp[l] + fp[l]); rc = tp[l] / max(1, gold_n[l])
        res[l] = {"precision": round(pr, 3), "recall": round(rc, 3),
                  "f1": round(2 * pr * rc / max(1e-9, pr + rc), 3), "recall_any_overlap": round(lenient[l] / max(1, gold_n[l]), 3)}
    res["person_false_alarms_on_sentences_without_entities"] = f"{fp_on_empty}/{empty}"
    res["bug_sentences"] = {b: [(p["text"], p["label"]) for p in model.predict_entities(b, LABELS, threshold=THRESHOLD)] for b in BUGS}
    print(f"\n===== {tag} =====")
    print(json.dumps({k: v for k, v in res.items() if k != "bug_sentences"}, ensure_ascii=False, indent=1))
    for b, p in res["bug_sentences"].items():
        print("  ", b, "->", p)
    return res

model = GLiNER.from_pretrained(BASE)
if torch.cuda.is_available():
    model = model.to("cuda")
report = {"before": evaluate(model, test, "BEFORE (base model) on held-out test")}

args = dict(
    output_dir="/tmp/gliner_run", learning_rate=5e-6, weight_decay=0.01, others_lr=1e-5, others_weight_decay=0.01,
    lr_scheduler_type="linear", warmup_ratio=0.1, per_device_train_batch_size=8, per_device_eval_batch_size=8,
    max_steps=STEPS, save_steps=250, save_total_limit=2, dataloader_num_workers=0, logging_steps=50,
    load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
)
try:
    model.train_model(train, val, evaluation_strategy="steps", eval_steps=250, **args)
except TypeError:                       # newer transformers renamed it
    model.train_model(train, val, eval_strategy="steps", eval_steps=250, **args)

report["after"] = evaluate(model, test, "AFTER fine-tuning on held-out test")
shutil.rmtree(OUT, ignore_errors=True)
model.save_pretrained(OUT)
shutil.make_archive(OUT, "zip", OUT)
json.dump(report, open(os.path.join(os.path.dirname(OUT), "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\nsaved:", OUT, "and", OUT + ".zip")
