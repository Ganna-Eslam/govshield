r"""Measure how much of each image the OCR firewall paints black, and how long it takes.

  python eval\ocr_bakeoff\ocr_measure.py  <folder-with-FAKE-images>  [--out eval\ocr_bakeoff\out]

Runs each image under several settings (set through the engine's own env knobs) and prints one
table. Use ONLY fake / test images. Painted images are written to --out so you can look at them
(they hold no readable PII; do not commit the folder).
Columns: painted% = share of the page turned black; BLOCKED = the engine refused the page.
Goal: lower painted% with the same PII hidden (check the images by eye: names, numbers, IBAN, email
must be black; ordinary words like 'Thank you for your business' should stay readable).
"""
import os, sys, time, subprocess, json, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

CONFIGS = {
    "old (no deskew, no dedup)": {"GOVSHIELD_OCR_DESKEW": "0", "GOVSHIELD_OCR_LOWCONF_DEDUP": "0"},
    "new default":               {},
    "new + min_conf 40":         {"GOVSHIELD_OCR_MIN_CONF": "40"},
    "new + unread contrast 8":   {"GOVSHIELD_OCR_UNREAD_CONTRAST": "8"},
    "new + unread off (UNSAFE, only to see the cause)": {"GOVSHIELD_OCR_UNREAD": "off"},
}

WORKER = r'''
import sys, os, time, json
root = sys.argv[1]
for sub in ("privacy-engine", "privacy-engine/files", "privacy-engine/detection", "privacy-engine/masking",
            "privacy-engine/validation", "privacy-engine/vault", "privacy-engine/policy"):
    sys.path.insert(0, os.path.join(root, sub))
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "none")
import numpy as np
import ocr_engine as oe
res = []
for p in sys.argv[3:]:
    t = time.time()
    try:
        img = oe._load_image(p)
        out, types = oe._protect_image_core(img, "redact")
        a = np.array(img.convert("L")).astype(int); b = np.array(out.convert("L")).astype(int)
        if a.shape != b.shape:
            b = np.array(out.convert("L").resize(img.size)).astype(int)
        painted = float(((b < 12) & (a >= 12)).mean())
        out.save(os.path.join(sys.argv[2], os.path.basename(p).rsplit(".", 1)[0] + ".png"))
        res.append({"f": os.path.basename(p), "painted": painted, "types": dict(types), "s": time.time() - t})
    except Exception as e:
        res.append({"f": os.path.basename(p), "blocked": str(e)[:60], "s": time.time() - t})
print("@@" + json.dumps(res))
'''

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder"); ap.add_argument("--root", default=ROOT); ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args()
    files = sorted(os.path.join(a.folder, f) for f in os.listdir(a.folder)
                   if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")))
    if not files:
        sys.exit("no images in folder")
    for i, (name, env) in enumerate(CONFIGS.items()):
        od = os.path.join(a.out, "cfg%d" % (i + 1))
        os.makedirs(od, exist_ok=True)
        e = dict(os.environ); e.update(env)
        r = subprocess.run([sys.executable, "-c", WORKER, a.root, od] + files, env=e,
                           capture_output=True, text=True)
        line = [l for l in r.stdout.splitlines() if l.startswith("@@")]
        print("\n== " + name + "   -> " + od)
        if not line:
            print(r.stderr[-500:]); continue
        rows = json.loads(line[-1][2:])
        tot = 0; n = 0
        for x in rows:
            if "blocked" in x:
                print("  %-28s BLOCKED: %s" % (x["f"], x["blocked"]))
            else:
                print("  %-28s painted %5.1f%%   %.1fs   %s" % (x["f"], x["painted"] * 100, x["s"], x["types"]))
                tot += x["painted"]; n += 1
        if n:
            print("  average painted: %.1f%% over %d page(s), blocked: %d" % (tot / n * 100, n, len(rows) - n))

if __name__ == "__main__":
    main()
