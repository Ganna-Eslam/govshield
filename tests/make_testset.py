import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.abspath(__file__))
# الصيغة: {TYPE|القيمة}. النوع حروف كبيرة وunderscore (PERSON, NID, TAX_ID...)
TAG = re.compile(r"\{([A-Z][A-Z_]*)\|([^}]*)\}")


def parse_source(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            text, ents, pos = "", [], 0
            for m in TAG.finditer(line):
                text += line[pos:m.start()]
                val = m.group(2)
                ents.append({"type": m.group(1), "start": len(text), "end": len(text) + len(val)})
                text += val
                pos = m.end()
            text += line[pos:]
            if re.search(r"\{[A-Z_]+\|", text):
                print(f"WARNING line {ln}: unparsed tag, check the format -> {line}")
            rows.append({"text": text, "entities": ents})
    return rows


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "testset_source.txt")
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(BASE, "dataset", "testset.jsonl")
    rows = parse_source(src)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} examples to {out}")
