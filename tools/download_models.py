"""Download the pinned NER models into the local Hugging Face cache.
Needs internet. Run once per machine: py tools\download_models.py"""
import os
import sys

os.environ["HF_HUB_OFFLINE"] = "0"  # set before huggingface_hub is imported
os.environ["TRANSFORMERS_OFFLINE"] = "0"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "detection"))

from ner import PINNED  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402

for repo, spec in PINNED.items():
    path = snapshot_download(repo_id=repo, revision=spec["revision"],
                             allow_patterns=["*.json", "*.txt", spec["weights"]])
    print(f"{repo} @ {spec['revision'][:8]} -> {path}")
print("done")
