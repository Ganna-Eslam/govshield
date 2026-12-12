"""أدوات تثبيت الموديلات (بتحتاج إنترنت مرة واحدة بس، بعدها كل حاجة offline).

  python scripts/model_tools.py latest            # بيطبع آخر commit SHA لكل موديل (راجعيه بنفسك قبل ما تثبّتيه)
  python scripts/model_tools.py download          # بينزّل الموديلات بالـSHA المثبّت في models.lock.json
  python scripts/model_tools.py check             # بيتأكد إن الموديلات موجودة محلياً بالـSHA ده (من غير إنترنت)
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "detection"))

from ner import SHA40, load_lock  # noqa: E402


def _models():
    return load_lock()


def cmd_latest():
    from huggingface_hub import HfApi
    for repo in _models():
        print(f'"{repo}": "{HfApi().model_info(repo).sha}"')


def cmd_download():
    from huggingface_hub import snapshot_download
    for repo, sha in _models().items():
        if not SHA40.fullmatch(sha):
            sys.exit(f"{repo}: not a 40-char commit SHA")
        path = snapshot_download(repo_id=repo, revision=sha)
        if os.path.basename(path) != sha:
            sys.exit(f"{repo}: downloaded revision does not match the pinned SHA")
        print(f"ok  {repo} @ {sha}")


def cmd_check():
    os.environ["HF_HUB_OFFLINE"] = "1"
    from huggingface_hub import snapshot_download
    bad = 0
    for repo, sha in _models().items():
        try:
            path = snapshot_download(repo_id=repo, revision=sha, local_files_only=True)
            print(("ok  " if os.path.basename(path) == sha else "BAD ") + f"{repo} @ {sha}")
            bad += os.path.basename(path) != sha
        except Exception as e:  # noqa: BLE001
            print(f"MISSING {repo} @ {sha} ({type(e).__name__})")
            bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    cmds = {"latest": cmd_latest, "download": cmd_download, "check": cmd_check}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    cmds[sys.argv[1]]()
