"""بيوصّل مصنّف الأعمدة بتاع Hend (column_classifier.py) بمحرك Heba (govshield_data).

الاستخدام:   TableSchema.from_dataframe(df, hend_classify)      # نفس توقيع classify_fallback
قبل كده:     check_table(df)   # أي سر تقني في أي خلية/عنوان يرمي SecretInTable والملف يتمنع كله

القاعدة: لو الاتنين (مصنّفي والـfallback بتاع Heba) مختلفين، الأكثر أماناً يكسب (SECRET > ID > الباقي).
لو الثقة منخفضة: TEXT (الـLLM بيشوف النوع بس، ومفيش فلترة ولا تجميع عليه). المستخدم يصحّح من الشاشة.
"""
from __future__ import annotations

import _paths  # noqa: F401
from secrets_check import SecretInTable, scan_for_secrets  # noqa: F401  (re-export)
from column_classifier import CODE, CURRENCY, DATE, IDENTIFIER, MEASURE, PERCENT, TEXT
from column_classifier import classify_column as _classify
from govshield_data.classify_fallback import classify_column as _fallback
from govshield_data.schema_map import ColumnKind

_MAP = {MEASURE: ColumnKind.NUMBER, CURRENCY: ColumnKind.CURRENCY, PERCENT: ColumnKind.PERCENT,
        DATE: ColumnKind.DATE, IDENTIFIER: ColumnKind.ID}
_SAFER_FIRST = (ColumnKind.SECRET, ColumnKind.ID)


def hend_classify(name, values) -> ColumnKind:
    fb = _fallback(str(name), list(values))
    if fb in _SAFER_FIRST:                       # اسم سر/هوية أو قيم زي رقم قومي/إيميل: بنصدّق الأحوط
        return fb
    info = _classify(name, values)
    if info.needs_confirmation:
        return ColumnKind.TEXT
    if info.kind in _MAP:
        return _MAP[info.kind]
    if info.kind == CODE:                        # كود فريد = بيشاور على سجل واحد: ID. كود فئوي: CATEGORY
        return ColumnKind.CATEGORY if info.categorical else ColumnKind.ID
    if info.sensitive_types:                     # نص فيه قيم حساسة جزئياً: مفيش تجميع ولا فلترة عليه
        return ColumnKind.TEXT
    return ColumnKind.CATEGORY if info.categorical else ColumnKind.TEXT


def unsure_columns(df) -> list[str]:
    """أعمدة ثقة المصنّف فيها منخفضة: الشاشة بتطلب من المستخدم يأكدها."""
    out = []
    for c in df.columns:
        values = df[c].tolist()
        if _fallback(str(c), values) not in _SAFER_FIRST and _classify(c, values).needs_confirmation:
            out.append(str(c))
    return out


def check_table(df) -> None:
    """يرمي SecretInTable (رسالته فيها رقم العمود بس) لو فيه سر تقني في أي خلية أو عنوان."""
    scan_for_secrets(df)
