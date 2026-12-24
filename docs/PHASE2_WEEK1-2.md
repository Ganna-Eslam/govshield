# Phase 2، أسبوع 1-2 (الشخص 1: Hend)

## اللي اتعمل
- `engine-data/column_classifier.py`: تصنيف الأعمدة (MEASURE/CURRENCY/PERCENT/DATE/CODE/IDENTIFIER/TEXT) من الاسم والقيم وكاشفات detect(). ثقة أقل من 0.6 = `needs_confirmation`.
- `engine-data/aliases.py`: Aliases للأعمدة (c1, c2...) وللقيم الفئوية (c2_v1...)، وأي سر تقني في أي خلية أو عنوان = `SecretInTable` والملف بيتمنع.
- `engine-data/guard.py`: Policy Guard للـ Agent. مصفوفة ثابتة، الافتراضي ممنوع، وطلب صفوف أصلية (SELECT_RAW) ممنوع دايماً.
- `privacy-engine/policy/policy_engine.py`: URL وIP العامة = KEEP (URL بدون يوزر/query/fragment/host خاص)، الجواز = REDACT.

## حدود
- اللي بيتبعت للـ LLM لازم يكون `AliasMap.schema()` بس.
- URL العام بيفضل زي ما هو: لو الرابط فيه اسم شخص في المسار (linkedin.com/in/ahmed-hassan) هيتبعت. القرار قرار الخطة، ولو الفريق عايز تشديد نخليه TOKEN.
- ربط `protect()` بالـ endpoints ووصله بالـ Extension = شغل Ganna (service-local). ملفات Ganna ما اتلمستش.
- Vault بـ AES-GCM وTTL موجود من المرحلة الأولى.
- التصنيف على قواعد وعينة 200 قيمة، ومقاسش على جداول حقيقية.
