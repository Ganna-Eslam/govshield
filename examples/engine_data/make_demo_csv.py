"""Writes employees_demo_ar.csv: 45 made-up employees. No real person, phone or ID. Deterministic."""
import csv
from pathlib import Path

DEPARTMENTS = [("المبيعات", 14, 8500), ("المحاسبة", 11, 11000), ("تكنولوجيا المعلومات", 10, 14000),
               ("الموارد البشرية", 7, 9500), ("الشؤون القانونية", 3, 13000)]      # 3: hidden on purpose
CITIES = ["القاهرة", "القاهرة", "الجيزة", "الإسكندرية", "القاهرة", "الجيزة", "الإسكندرية"]


def rows():
    n = 0
    for dep, size, base in DEPARTMENTS:
        for i in range(size):
            n += 1
            yield [f"موظف تجريبي {n}", dep, CITIES[n % len(CITIES)], base + (n * 370) % 2900,
                   f"{2018 + n % 7}-{1 + n % 12:02d}-{1 + (n * 3) % 27:02d}", f"{60 + (n * 7) % 39}%",
                   f"2900101{9900000 + n}"]


def main():
    path = Path(__file__).with_name("employees_demo_ar.csv")
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["الاسم", "القسم", "المدينة", "الراتب", "تاريخ التعيين", "نسبة الأداء", "الرقم القومي"])
        w.writerows(rows())


if __name__ == "__main__":
    main()
