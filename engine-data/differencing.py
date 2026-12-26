"""حماية من الـ Differencing (أسئلة متتالية): سؤالين نتيجتهم بتتطرح = مجموعة أصغر من الحد الأدنى.

مثال: متوسط الراتب لكل الموظفين (50 صف) ثم متوسط الراتب لكل الموظفين ما عدا القسم الفلاني (47 صف).
الفرق بين الاتنين = 3 أشخاص بس، فمتوسط/مجموع الـ3 دول يتحسب بالطرح.

القاعدة: كل مجموعة صفوف اتعرضت (مجموعة، أو نتيجة من غير group_by) بنحتفظ بيها في الجلسة.
سؤال جديد مجموعته N وسؤال قديم مجموعته O: لو واحدة جوه التانية والفرق بينهم أقل من min_group = ممنوع.
المجموعات الأصغر من min_group أصلاً مبتتعرضش (output_guard بيخفيها)، فمبنسجلهاش.

حدود (بنقولها بصراحة): بيمسك الطرح بين مجموعتين واحدة جوه التانية بس. مش بيمسك تقاطع تقسيمات مختلفة
(قسم × مدينة) ولا جمع أكتر من نتيجتين. الجلسة ليها سقف عدد مجموعات؛ لو عدّاه الأسئلة بتتمنع (Fail-Closed).
الحالة في الذاكرة بس (bitmasks) ومبتتكتبش في أي ملف ولا لوج.
"""
from __future__ import annotations

import _paths  # noqa: F401
from govshield_data.executor import _filter_rows, _Table

DEFAULT_MIN_GROUP = 5
DEFAULT_MAX_TRACKED = 500


class DifferencingBlocked(Exception):
    """الرسالة فيها كود بس، مفيهاش قيم."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _mask(rows) -> int:
    m = 0
    for i in rows:
        m |= 1 << i
    return m


def disclosed_masks(plan, schema, df, min_group: int = DEFAULT_MIN_GROUP) -> list[int]:
    """مجموعات الصفوف اللي نتيجة الخطة دي هتعرض حاجة عنها (اللي حجمها >= min_group)."""
    used = set(plan.group_by) | {f.column for f in plan.filters} | {m.column for m in plan.metrics if m.column}
    t = _Table(df, schema, used)
    rows = _filter_rows(t, plan.filters)
    if not plan.group_by:
        groups = [rows]
    else:
        keys = [t.keys(a) for a in plan.group_by]
        by: dict[tuple, list[int]] = {}
        for i in rows:
            by.setdefault(tuple(k[i] for k in keys), []).append(i)
        groups = list(by.values())
    return [_mask(g) for g in groups if len(g) >= min_group]


class DifferencingGuard:
    """واحد لكل جلسة. استخدمه قبل run_protected: check_and_record(plan, schema, df)."""

    def __init__(self, min_group: int = DEFAULT_MIN_GROUP, max_tracked: int = DEFAULT_MAX_TRACKED):
        if min_group < 2:
            raise ValueError("min_group must be at least 2")
        self.min_group = min_group
        self.max_tracked = max_tracked
        self._seen: list[int] = []

    def reset(self) -> None:
        self._seen.clear()

    def check_and_record(self, plan, schema, df) -> None:
        new = disclosed_masks(plan, schema, df, self.min_group)
        fresh = [m for m in dict.fromkeys(new) if m not in self._seen]
        for n in fresh:
            for o in self._seen:
                if n & o == n:                            # الجديدة جوه القديمة
                    gap = (o & ~n).bit_count()
                elif n & o == o:                          # القديمة جوه الجديدة
                    gap = (n & ~o).bit_count()
                else:
                    continue
                if 0 < gap < self.min_group:
                    raise DifferencingBlocked("DIFFERENCING")
        if len(self._seen) + len(fresh) > self.max_tracked:
            raise DifferencingBlocked("TOO_MANY_QUERIES")
        self._seen.extend(fresh)                          # بنسجّل بس لما السؤال يعدّي
