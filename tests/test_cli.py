"""mask_file.py كـCLI حقيقي (subprocess)."""
import csv
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = str(ROOT / "mask_file.py")
NID = "29801011234567"


def run(*args, env=None):
    e = {**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})}
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True,
                          encoding="utf-8", env=e, cwd=str(ROOT))


def write(path, header, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([header] + rows)


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_mask_then_unmask_roundtrip(tmp_path):
    src = tmp_path / "d.csv"
    write(src, ["الاسم", "الرقم القومي", "ملاحظات"], [["احمد محمد", NID, "كلمني على 01012345678"]])
    r = run("mask", str(src), "--no-ner", "--key-dir", str(tmp_path / "keys"))
    assert r.returncode == 0, r.stderr
    masked = tmp_path / "d.masked.csv"
    assert NID not in masked.read_text(encoding="utf-8-sig") and (tmp_path / "d.masked.csv.map.enc").exists()
    assert (tmp_path / "keys" / "d.masked.csv.key").exists()                  # المفتاح بعيد عن الملف
    u = run("unmask", str(masked), "--no-ner", "--key-dir", str(tmp_path / "keys"))
    assert u.returncode == 0, u.stderr
    assert read(tmp_path / "d.restored.csv") == read(src)


def test_secret_file_is_rejected_with_exit_2_and_nothing_written(tmp_path):
    src = tmp_path / "s.csv"
    write(src, ["الاسم", "كلمة المرور"], [["احمد", "Hunter2xyz"]])
    r = run("mask", str(src), "--no-ner")
    assert r.returncode == 2
    assert "REJECTED" in r.stderr and "Hunter2xyz" not in r.stdout + r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["s.csv"]            # مفيش أي ملف ناتج


def test_secrets_remove_masks_and_never_stores_them(tmp_path):
    src = tmp_path / "s.csv"
    write(src, ["الاسم", "كلمة المرور"], [["احمد", "Hunter2xyz"]])
    r = run("mask", str(src), "--no-ner", "--secrets", "remove")
    assert r.returncode == 0, r.stderr
    out = (tmp_path / "s.masked.csv").read_text(encoding="utf-8-sig")
    assert "Hunter2xyz" not in out and "[[SECRET_REMOVED]]" in out
    u = run("unmask", str(tmp_path / "s.masked.csv"), "--no-ner")
    assert u.returncode == 0 and "Hunter2xyz" not in (tmp_path / "s.restored.csv").read_text(encoding="utf-8-sig")


def test_user_errors_exit_1_with_a_clear_message(tmp_path):
    src = tmp_path / "d.csv"
    write(src, ["الاسم"], [["احمد"]])
    assert run("mask", str(src), "--no-ner", "--col", "bad-format").returncode == 1
    assert run("mask", str(src), "--no-ner", "--col", "الاسم=NOPE").returncode == 1
    bad = tmp_path / "d.docx"
    bad.write_bytes(b"PK")
    r = run("mask", str(bad), "--no-ner")
    assert r.returncode == 1 and "Unsupported" in r.stderr
    corrupt = tmp_path / "d.pdf"  # PDF is supported now (OCR): a corrupt one is BLOCKED, fail-closed
    corrupt.write_bytes(b"%PDF")
    r = run("mask", str(corrupt), "--no-ner")
    assert r.returncode == 2 and "BLOCKED" in r.stderr
    assert run("mask", str(tmp_path / "missing.csv"), "--no-ner").returncode == 1


def test_unpinned_models_give_a_clear_error_not_a_traceback(tmp_path):
    src = tmp_path / "d.csv"
    write(src, ["الاسم", "ملاحظات"], [["احمد", "كلمني بكرة"]])
    env = {"GOVSHIELD_NER_MODEL": "CAMeL-Lab/bert-base-arabic-camelbert-da-ner",
           "GOVSHIELD_MODELS_LOCK": str(tmp_path / "missing.lock.json")}
    r = run("mask", str(src), env=env)
    assert r.returncode == 1 and "pinned" in r.stderr and "Traceback" not in r.stderr
    assert not (tmp_path / "d.masked.csv").exists()
