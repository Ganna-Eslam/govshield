"""الاختبارات بتشتغل من غير موديلات NER (سريعة وثابتة وoffline).
اختبار الـNER الحقيقي بيتعمل في evaluate.py بعد ما تثبّتي الـSHAs."""
import os

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
