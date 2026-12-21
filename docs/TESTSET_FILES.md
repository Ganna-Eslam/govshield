# Test Set الملفات (Omnia، 25 حالة)

الحالات في `tests/testset_files.py`، والاختبار في `tests/test_testset_files.py`.

```
python tests/testset_files.py              # تقرير بالنتايج
python -m pytest tests/test_testset_files.py -q
```

**القواعد:**
- كل البيانات متألفة، بأسلوب ملفات حقيقية: شيت موظفين، خطاب رسمي، طلبات، وشكاوى.
- الحالة اللي نتيجتها "masked" لازم الملف يطلع، ومفيش ولا قيمة من `secrets` تفضل في أي حتة فيه. الفحص بيدوّر في الـ XML زي ما هو، وبعد فك الـ `&#1575;`، وبعد شيل الـ tags، عشان يلقط القيمة حتى لو مقسومة بين runs.
- الحالة اللي نتيجتها "blocked" لازم الملف يترفض **بالسبب المتوقع بالظبط**. رفض بسبب تاني بيتحسب فشل.
- فيه اختبار بيتأكد إن كل قيمة في `secrets` موجودة فعلًا في الملف قبل الإخفاء. من غيره الحالة ممكن تنجح من غير ما تثبت حاجة.
- لو حالة فشلت، بنصلح الكاشف بطريقة عامة، **مش** بنفصّله على الحالة دي.

## النتيجة: 25/25

| # | الحالة | الطريق | المتوقع | اللي بتختبره |
| --- | --- | --- | --- | --- |
| 1 | csv-hr-sheet | mask_file | masked | شيت موظفين: اسم ورقم قومي وموبايل |
| 2 | csv-windows-1256 | mask_file | masked | ملف عربي متحفظ بـ Windows-1256 |
| 3 | csv-semicolon-english | mask_file | masked | فاصل `;` وبيانات إنجليزي |
| 4 | csv-arabic-digits | mask_file | masked | رقم قومي بأرقام عربية (٢٩٨...) |
| 5 | csv-free-text-notes | mask_file | masked | إيميل وموبايل جوه ملاحظات |
| 6 | csv-password-column | mask_file | blocked | عمود باسوردات (السياسة الافتراضية بترفض) |
| 7 | csv-unknown-header | mask_file | masked | headers مش معروفة، والقيم بتتلقط من شكلها |
| 8 | xlsx-basic | mask_file | masked | شيت موظفين Excel |
| 9 | xlsx-sheet-name | mask_file | masked | اسم الورقة اسم شخص |
| 10 | xlsx-comment-link | mask_file | masked | تعليق فيه موبايل ورابط mailto |
| 11 | xlsx-validation-list | mask_file | masked | قايمة اختيارات فيها أسماء |
| 12 | xlsx-conditional-rule | mask_file | masked | تنسيق شرطي فيه رقم قومي |
| 13 | xlsx-table-name | mask_file | masked | اسم جدول فيه رقم قومي |
| 14 | xlsx-chart-picture | mask_file | masked | رسم بياني عنوانه اسم، وصورة |
| 15 | docx-letter | docx | masked | خطاب رسمي |
| 16 | docx-table-header | docx | masked | جدول وهيدر |
| 17 | docx-split-runs | docx | masked | رقم قومي مقسوم على 3 runs |
| 18 | docx-comment | docx | masked | تعليق فيه موبايل واسم كاتبه |
| 19 | docx-tracked-deletion | docx | masked | رقم قومي في تعديل محذوف |
| 20 | docx-private-key | docx | blocked | private key |
| 21 | docx-macro | docx | blocked | ماكرو (`vbaProject.bin`) |
| 22 | guard-renamed-exe | validator | blocked | ملف EXE اسمه `.csv` |
| 23 | guard-encrypted-office | validator | blocked | Excel محمي بباسورد (OLE2) |
| 24 | guard-zip-bomb | validator | blocked | ‏110 MB مضغوطين لحجم صغير |
| 25 | table-duplicate-headers | table_load | blocked | عمودين بنفس الاسم |

## اللي الـ Test Set ده مبيقولوش

- الحالات دي أنا اللي كتبتها، وأنا عارفة المحرك بيعمل إيه. فالنتيجة 25/25 معناها إن الحالات دي شغالة، **مش** إن المحرك دقيق على أي ملف حقيقي.
- مفيش هنا Precision وRecall. دول بيتحسبوا على الـ 500 جملة بتاعة الفريق (شغل Hend، أسبوع 4).
- كل الحالات اشتغلت من غير موديلات NER. الأسماء اللي مش في القوايم أو مش في عمود اسمه "الاسم" ممكن تفلت من غير NER.
