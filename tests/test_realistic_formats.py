"""صيغ واقعية طلعت من جمل حقيقية (tests/testset_realistic.txt): نقط وأقواس وصيغ كلام."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
sys.path.insert(0, str(ROOT / "detection"))

import pytest
from detect import detect


def found(text):
    return [(d.type, d.value) for d in detect(text)]


@pytest.mark.parametrize("phone", ["010.1234.5678", "010-1234-5678", "010 1234 5678", "01012345678",
                                   "+20 100 123 4567", "+201001234567", "٠١٠١٢٣٤٥٦٧٨"])
def test_mobile_formats(phone):
    assert ("PHONE", phone) in found(f"كلمني على {phone} بعد الضهر")


@pytest.mark.parametrize("line", ["(02) 2345-6789", "02 2345 6789", "02-23456789", "0233334444",
                                  "(03) 3456789", "050 1234567", "02.2345.6789", "+20 2 2345 6789"])
def test_landline_formats(line):
    assert ("LANDLINE", line) in found(f"المقر الرئيسي تليفون: {line} داخلي 12")


@pytest.mark.parametrize("text", ["رقمها الوظيفي 45821", "رقمه الوظيفي 45821", "الرقم الوظيفي 45821",
                                  "رقم وظيفي 45821", "كود الموظف 45821", "employee id: 45821"])
def test_employee_id_phrasings(text):
    assert ("EMPLOYEE_ID", "45821") in found(text)


@pytest.mark.parametrize("text", [
    "الاجتماع الساعة 10:30 في الدور 3 غرفة 214",
    "رقم الطلب 2024-0035 تم استلامه",
    "الإصدار 3.14.159 من البرنامج",
    "المسافة 150.5 كم والوقت ساعتين",
    "نسبة النجاح 98.76.54 في الاختبارات",
    "رقم القرار 123 لسنة 2021 صادر امبارح",
    "إجمالي الفاتورة 12,450 جنيه شامل الضريبة",
])
def test_lookalikes_stay_clean(text):
    assert found(text) == []
