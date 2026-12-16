"""Pin the GLiNER model (and the encoder it needs) in privacy-engine/models.lock.json.

Run after the models are in your local Hugging Face cache (the bake-off downloads them):
    py tools\\pin_gliner.py
It records the commit each cached model is at. Review the change in git before committing it."""
import json
import os
import re
import sys

REPOS = sys.argv[1:] or ["urchade/gliner_multi_pii-v1", "microsoft/mdeberta-v3-base"]
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(BASE, "privacy-engine", "models.lock.json")
HUB = os.environ.get("HF_HUB_CACHE") or os.path.join(os.environ.get("HF_HOME", os.path.join(os.path.expanduser("~"), ".cache", "huggingface")), "hub")

with open(LOCK, encoding="utf-8") as f:
    data = json.load(f)
models = data.setdefault("models", {})
for repo in REPOS:
    ref = os.path.join(HUB, "models--" + repo.replace("/", "--"), "refs", "main")
    try:
        sha = open(ref, encoding="utf-8").read().strip()
    except OSError:
        sys.exit(f"{repo}: not in the cache at {HUB}. Run the bake-off (or download it) first.")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        sys.exit(f"{repo}: unexpected revision {sha!r}")
    print(f"{repo} -> {sha}" + ("  (unchanged)" if models.get(repo) == sha else ""))
    models[repo] = sha
with open(LOCK, "w", encoding="utf-8", newline="\n") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
print("written", LOCK)
