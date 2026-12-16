"""Over-masking fixes in ocr_engine: (1) low-confidence words that the other OCR pass read
confidently are not painted; (2) a tilted page is straightened before OCR."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("", "files", "detection", "masking", "validation", "vault", "policy"):
    sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine", sub))
from PIL import Image, ImageDraw
import ocr_engine as oe


def W(text, l, t, conf):
    return oe.Word(text, l, t, 40, 12, conf)


def test_low_conf_word_read_by_other_pass_is_not_painted(monkeypatch):
    monkeypatch.delenv("GOVSHIELD_OCR_LOWCONF_DEDUP", raising=False)
    a_low = W("ab", 10, 10, 20.0)                  # pass A unsure
    b_good = W("ab", 8, 8, 90.0)                   # pass B sure, same place
    c_low = W("zz", 300, 300, 10.0)                # nobody read this one
    passes = [([[a_low, c_low]], [], [a_low, c_low]), ([[b_good]], [], [])]
    low = oe._confirmed_low(passes)
    assert low[0] == [c_low]


def test_dedup_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("GOVSHIELD_OCR_LOWCONF_DEDUP", "0")
    a_low = W("ab", 10, 10, 20.0)
    passes = [([[a_low]], [], [a_low]), ([[W("ab", 8, 8, 90.0)]], [], [])]
    assert oe._confirmed_low(passes)[0] == [a_low]


def test_deskew_straightens_tilted_lines(monkeypatch):
    monkeypatch.delenv("GOVSHIELD_OCR_DESKEW", raising=False)
    img = Image.new("RGB", (900, 600), "white")
    d = ImageDraw.Draw(img)
    for y in range(60, 540, 40):
        d.rectangle([60, y, 840, y + 10], fill="black")
    tilted = img.rotate(3.0, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    fixed = oe._deskew(tilted)
    assert fixed is not tilted
    import numpy as np
    def sharp(i):
        g = np.asarray(i.convert("L"), dtype=float)
        return float(np.var((g < 128).sum(axis=1)))
    assert sharp(fixed) > sharp(tilted) * 1.5


def test_deskew_leaves_straight_and_blank_pages(monkeypatch):
    monkeypatch.delenv("GOVSHIELD_OCR_DESKEW", raising=False)
    blank = Image.new("RGB", (400, 300), "white")
    assert oe._deskew(blank) is blank


def test_wide_junk_box_is_released_when_good_words_sit_inside(monkeypatch):
    monkeypatch.delenv("GOVSHIELD_OCR_LOWCONF_DEDUP", raising=False)
    junk = oe.Word("a)", 26, 160, 497, 21, 3.0)     # a whole table row read as one low word
    g1 = oe.Word("1500", 40, 162, 60, 14, 92.0)
    g2 = oe.Word("300", 300, 162, 40, 14, 90.0)
    passes = [([[g1, g2]], [], []), ([[junk]], [], [junk])]
    assert oe._confirmed_low(passes)[1] == []


def test_wide_junk_box_with_nothing_read_stays_covered(monkeypatch):
    monkeypatch.delenv("GOVSHIELD_OCR_LOWCONF_DEDUP", raising=False)
    junk = oe.Word("a)", 26, 160, 497, 21, 3.0)
    passes = [([[]], [], []), ([[junk]], [], [junk])]
    assert oe._confirmed_low(passes)[1] == [junk]


def test_name_with_one_weak_word_still_gets_a_token_but_nid_does_not():
    ws = [oe.Word("a", 0, 0, 10, 10, 90.0), oe.Word("b", 20, 0, 10, 10, 80.0), oe.Word("c", 40, 0, 10, 10, 40.0)]
    assert oe._conf_ok(oe.Entity("PERSON", "a b c", ws))          # mean 70, none below 30
    assert not oe._conf_ok(oe.Entity("NID", "x", ws))             # self-checking types: every word >= 60
    bad = ws[:2] + [oe.Word("c", 40, 0, 10, 10, 10.0)]
    assert not oe._conf_ok(oe.Entity("PERSON", "a b c", bad))     # a word below 30: stays black
    low = [oe.Word("a", 0, 0, 10, 10, 35.0), oe.Word("b", 20, 0, 10, 10, 40.0)]
    assert not oe._conf_ok(oe.Entity("ADDRESS", "a b", low))      # mean below 60: stays black
