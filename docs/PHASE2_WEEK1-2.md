# Phase 2: شغل الشخص 1 (Hend) على تحليل الجداول

## اللي بيتبعت للـ LLM (قرار)
**alias + نوع + label آمن + سؤال المستخدم بعد detect().** مش alias ونوع بس.
- الـ label هو اسم العمود الحقيقي، وبيتبعت بس لو `detect()` ملقاش فيه حاجة حساسة، والعمود مش `ID` ولا `SECRET`، وطوله 60 حرف أو أقل (`TableSchema.with_safe_labels`).
- أعمدة الهوية والأسرار مبتتبعتش أصلاً ومبتتحسبش.
- من غير الـ labels الـ LLM مش هيعرف يفرّق بين عمودين من نفس النوع ("الراتب" و"الحافز").
- وضع صارم (alias ونوع بس) قرار الفريق/الشاشة، ومش متعمل لسه.

## الملفات (`engine-data/`)
- `column_classifier.py`: تصنيف الأعمدة (رقم، عملة، نسبة، تاريخ، كود، معرّف، نص) من الاسم والقيم وكاشفات detect(). الثقة أقل من 0.6 = بيطلب تأكيد.
- `classifier_adapter.py`: `hend_classify(name, values)` بتوقيع `classify_column` بتاع Heba. الأحوط يكسب (SECRET ثم ID)، والثقة المنخفضة = TEXT. وفيه `check_table(df)`.
- `secrets_check.py`: `scan_for_secrets` / `SecretInTable`. سر في أي خلية أو عنوان = الملف كله يتمنع.
- `differencing.py`: `DifferencingGuard` (واحد لكل جلسة).
- `_detect.py`, `_paths.py`: مساعدات.

اتشالوا: `guard.py` و`aliases.py` (مكرّرين شغل Heba: `validator.py` هو الـ Guard الفعلي، و`col_N` هو الـ alias الفعلي).

## Differencing: بيعمل إيه وحدوده
بيحتفظ في الجلسة بمجموعات الصفوف اللي اتعرضت (حجمها >= الحد الأدنى). سؤال جديد مجموعته جوه مجموعة قديمة (أو العكس) والفرق بينهم أقل من الحد = `DifferencingBlocked("DIFFERENCING")`. لو الجلسة عدّت 500 مجموعة = `TOO_MANY_QUERIES` (Fail-Closed).
- **مش بيمسك:** تقاطع تقسيمات مختلفة (قسم × مدينة)، ولا جمع أكتر من نتيجتين.
- الحالة في الذاكرة (bitmasks) ومبتتكتبش في لوج ولا ملف، وبتتمسح بـ `reset()` عند إغلاق الجلسة.
- لازم يتنادى قبل `run_protected`. `run_protected` نفسها stateless.

## التوصيل (لسه محتاج قرار Heba/Omnia)
`docs/patches/table_qa_wiring.patch`: بيغيّر `table_qa.py` بتاع Heba/Omnia: `guess_kinds` يستخدم `hend_classify` + `check_table`، و`run(..., guard=)` يستخدم الـ Differencing. جزء الـ UI (الـ guard في `st.session_state`، ورسالة خطأ لـ `SecretInTable` و`DifferencingBlocked`) لسه محتاج يتكتب وفيه مفاتيح ترجمة جديدة.

## حدود
- المصنّف اتجرّب على جداول مولّدة صغيرة، مش جداول حقيقية.
- الـ LLM الحقيقي لسه مش متجرّب مع الـ planner.
- URL فيه اسم شخص في المسار بيفضل KEEP.
- التقييم بالموديلات: `docs/EVALUATION.md`.
