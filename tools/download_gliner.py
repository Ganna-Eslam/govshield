"""بينزّل GLiNER والـ encoder بتاعه بالـ commit المثبّت في models.lock.json (محتاج إنترنت مرة واحدة)."""
import os
import sys

os.environ["HF_HUB_OFFLINE"] = "0"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "detection"))

from huggingface_hub import constants, snapshot_download  # noqa: E402
from ner import pinned_revision  # noqa: E402

GLINER, ENCODER = "GannaEslam38/govshield-gliner-pii", "microsoft/mdeberta-v3-base"
snapshot_download(GLINER, revision=pinned_revision(GLINER))   # the whole repo (4 small files + the weights): a partial snapshot is refused as incomplete
rev = pinned_revision(ENCODER)
snapshot_download(ENCODER, revision=rev, allow_patterns=["*.json", "*.txt", "*.model"])
# الفحص offline بيقرا refs/main، والتنزيل بـ SHA مبيكتبوش
ref = os.path.join(constants.HF_HUB_CACHE, "models--" + ENCODER.replace("/", "--"), "refs", "main")
os.makedirs(os.path.dirname(ref), exist_ok=True)
with open(ref, "w", encoding="utf-8") as f:
    f.write(rev)
print("done")
