import csv, sys, pathlib, zipfile
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
for sub in ("files", "detection", "policy", "masking", "validation"):
    sys.path.insert(0, str(ROOT / sub))

import file_masker as fm
from policy_engine import Policy

NID = "29801011234567"
PW = "hunter2secret"
CARD = "4111111111111111"


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_csv_roundtrip_and_same_value_same_token(tmp_path):
    src, dst, back = tmp_path / "a.csv", tmp_path / "m.csv", tmp_path / "b.csv"
    write_csv(src, [["name", "nid", "notes"],
                    ["احمد", NID, "تمام"],
                    ["محمد", NID, f"رقمه {NID}"],
                    ["علي", "\u200b".join(NID), "x"]])
    fm.mask_file(str(src), str(dst))
    out = read_csv(dst)
    assert NID not in dst.read_text(encoding="utf-8-sig")
    assert out[1][1] == out[2][1]                       # نفس القيمة بالحرف = نفس التوكن
    assert out[2][2].startswith("رقمه [[NID_")
    assert out[3][1] != out[1][1]                       # كتابة مختلفة = توكن مختلف (عشان الرجوع يطابق الأصل)
    fm.unmask_file(str(dst), str(back))
    assert read_csv(back) == read_csv(src)              # الرجوع مطابق بالحرف حتى مع الحروف الخفية


def test_password_column_blocks_file_by_default(tmp_path):
    src, dst = tmp_path / "a.csv", tmp_path / "m.csv"
    write_csv(src, [["name", "password"], ["احمد", PW]])
    with pytest.raises(fm.SecretBlocked) as e:
        fm.mask_file(str(src), str(dst))
    assert PW not in str(e.value)
    assert not dst.exists()
    assert not (tmp_path / "m.csv.map.enc").exists() and not (tmp_path / "m.csv.key").exists()


def test_secret_inside_free_text_blocks_file(tmp_path):
    src, dst = tmp_path / "a.csv", tmp_path / "m.csv"
    write_csv(src, [["name", "notes"], ["احمد", f"password: {PW}"]])
    with pytest.raises(fm.SecretBlocked):
        fm.mask_file(str(src), str(dst))
    assert not dst.exists()


def test_secret_redact_policy_removes_permanently(tmp_path):
    pol = Policy.from_json({"types": {"SECRET": "REDACT"}})
    src, dst, back = tmp_path / "a.csv", tmp_path / "m.csv", tmp_path / "b.csv"
    write_csv(src, [["name", "password", "notes"], ["احمد", PW, f"pwd={PW}2 و {NID}"]])
    res = fm.mask_file(str(src), str(dst), policy=pol)
    text = dst.read_text(encoding="utf-8-sig")
    assert PW not in text and "[[SECRET_REMOVED]]" in text
    mapping = fm.load_mapping(res["map_file"], res["key_file"])
    assert PW not in " ".join(mapping.values())          # مفيش سر في ملف الـmap
    assert NID in mapping.values()
    fm.unmask_file(str(dst), str(back))
    restored = back.read_text(encoding="utf-8-sig")
    assert PW not in restored and NID in restored        # السر مبيرجعش


def test_card_column_redacted_not_stored(tmp_path):
    src, dst = tmp_path / "a.csv", tmp_path / "m.csv"
    write_csv(src, [["name", "card"], ["احمد", CARD]])
    res = fm.mask_file(str(src), str(dst))
    assert "[[REDACTED_CARD]]" in dst.read_text(encoding="utf-8-sig")
    assert CARD not in " ".join(fm.load_mapping(res["map_file"], res["key_file"]).values())


def test_underscore_types_are_restored(tmp_path):
    src, dst, back = tmp_path / "a.csv", tmp_path / "m.csv", tmp_path / "b.csv"
    write_csv(src, [["name", "notes"], ["احمد", "البطاقة الضريبية 123-456-789 تمام"]])
    fm.mask_file(str(src), str(dst))
    assert "[[TAX_ID_" in dst.read_text(encoding="utf-8-sig")
    fm.unmask_file(str(dst), str(back))
    assert "123-456-789" in back.read_text(encoding="utf-8-sig")


def test_old_8hex_tokens_still_restore():
    assert fm.TOKEN_RE.fullmatch("[[NID_AB12CD34]]")
    assert fm.TOKEN_RE.fullmatch("[[COMMERCIAL_REG_AB12CD34EF56]]")


def test_keep_fixed_public_value_in_column(tmp_path):
    pol = Policy.from_json({"allow_values": {"LANDLINE": ["02 2795 1234"]}})
    v = fm.TokenVault(pol)
    assert v.replace("LANDLINE", "0227951234") == "0227951234"
    assert v.replace("LANDLINE", "0227951235").startswith("[[LANDLINE_")


def test_xlsx_comment_secret_blocks_and_nid_masked(tmp_path):
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    wb = Workbook(); ws = wb.active
    ws.append(["name", "notes"]); ws.append(["احمد", "ok"])
    ws["B2"].comment = Comment(f"password: {PW}", "me")
    src, dst = tmp_path / "a.xlsx", tmp_path / "m.xlsx"
    wb.save(src)
    with pytest.raises(fm.SecretBlocked):
        fm.mask_file(str(src), str(dst))
    assert not dst.exists()

    wb = Workbook(); ws = wb.active
    ws.append(["name", "notes"]); ws.append(["احمد", "ok"])
    ws["B2"].comment = Comment(f"الرقم {NID}", "me")
    wb.save(src)
    res = fm.mask_file(str(src), str(dst))
    with zipfile.ZipFile(dst) as z:
        assert all(NID not in z.read(n).decode("utf-8", "ignore") for n in z.namelist())
    assert res["unique_tokens"] >= 1


def test_leak_check_covers_redacted_values(tmp_path):
    v = fm.TokenVault()
    v.replace("CARD", CARD)                                   # REDACT: مش في الـmapping
    leaky = tmp_path / "leaky.csv"
    leaky.write_text(f"a,b\nx,{CARD}\n", encoding="utf-8")
    with pytest.raises(fm.LeakDetected) as e:
        fm._verify_output(str(leaky), v.check_map())
    assert CARD not in str(e.value) and "CARD" in str(e.value)
