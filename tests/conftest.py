"""الاختبارات بتشتغل من غير موديلات NER (سريعة وثابتة وoffline).
اختبار الـNER الحقيقي بيتعمل في evaluate.py بعد ما تثبّتي الـSHAs."""
import os

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
# GLiNER is opt-in; tests stay fast and deterministic even if the shell has it switched on.
os.environ["GOVSHIELD_GLINER_MODEL"] = "none"


import pytest  # noqa: E402


class _Path(str):
    """مسار كنص عادي، وبيدعم كمان tmp / "file" للاختبارات اللي بتستخدم الشكلين."""
    def __truediv__(self, other):
        return _Path(os.path.join(self, str(other)))


@pytest.fixture
def tmp(tmp_path):
    """للاختبارات القديمة (test_files.py وغيره) اللي بتاخد tmp كمعامل."""
    return _Path(tmp_path)
