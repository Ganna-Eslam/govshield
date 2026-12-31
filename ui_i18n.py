"""One dictionary for every piece of text the Streamlit app shows (Arabic + English).

Usage in app.py:
    from ui_i18n import t
    st.button(t("text.mask_btn"))
    st.caption(t("sidebar.limits", mb=25, pages=150, rows="100,000"))

Rules (checked by tests/test_i18n.py):
- every key has a non-empty "ar" and "en";
- both languages use exactly the same {placeholders};
- every t("...") key used in app.py exists here, and every key here is used;
- app.py passes no literal text straight to a Streamlit call.
"""
from __future__ import annotations

import string

LANGS = ("ar", "en")
DEFAULT_LANG = "ar"
LANG_NAMES = {"ar": "العربية", "en": "English"}

STRINGS: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------ app / sidebar
    "app.page_title": {"ar": "GovShield — بوابة الخصوصية", "en": "GovShield — Privacy Gateway"},
    "app.title": {"ar": "🛡️ GovShield | بوابة الخصوصية وحماية الملفات",
                  "en": "🛡️ GovShield | Privacy Gateway & File Protection"},
    "sidebar.language": {"ar": "اللغة", "en": "Language"},
    "sidebar.caption": {"ar": "بوابة خصوصية محلية وحماية للملفات",
                        "en": "Local privacy gateway & file protection"},
    "sidebar.engine": {"ar": "**إعدادات المحرك**", "en": "**Engine settings**"},
    "sidebar.ner": {"ar": "استخدام موديلات NER (أبطأ، وأدق في الأسماء)",
                    "en": "Use NER models (slower, better names)"},
    "sidebar.ner_help": {"ar": "بيحمّل موديلات CAMeLBERT وdslim BERT المثبّتة من الكاش المحلي (من غير إنترنت).",
                         "en": "Loads the pinned CAMeLBERT / dslim BERT models from the local cache (offline)."},
    "sidebar.strict": {"ar": "أسماء صارمة", "en": "Strict names"},
    "sidebar.strict_help": {"ar": "يخفي أي اسم أول معروف حتى لو جه لوحده "
                                  "(الكلمات الملتبسة زي نور وحسن لسه محتاجة سياق).",
                            "en": "Mask any known first name even when it appears alone "
                                  "(ambiguous words like نور / حسن still need context)."},
    "sidebar.packs": {"ar": "الحزم", "en": "Packs"},
    "sidebar.address": {"ar": "اكتشاف العناوين (في النص)", "en": "Detect addresses (text mode)"},
    "sidebar.secrets": {"ar": "الأسرار", "en": "Secrets"},
    "sidebar.secrets_help": {"ar": "منع = رفض النص أو الملف. حذف نهائي = شيل السر، من غير تخزين ولا استرجاع.",
                             "en": "Block = refuse the text/file. Remove permanently = delete the secret, "
                                   "never store it, never restore it."},
    "secret.BLOCK": {"ar": "منع (الافتراضي)", "en": "Block (default)"},
    "secret.REDACT": {"ar": "حذف نهائي", "en": "Remove permanently"},
    "sidebar.core_only": {"ar": "شغال بمنظّف GovShield الأساسي وحمايات الملفات.",
                          "en": "Running with GovShield Core Sanitizer & File Guards."},
    "sidebar.limits_title": {"ar": "**حدود سياسة الأمان**", "en": "**Security Policy Limits**"},
    "sidebar.limits": {"ar": "• أقصى حجم رفع: **{mb} MB**\n• أقصى صفحات PDF: **{pages}**\n• أقصى صفوف XLSX: **{rows}**",
                       "en": "• Max upload: **{mb} MB**\n• Max PDF pages: **{pages}**\n• Max XLSX rows: **{rows}**"},
    "sidebar.clear": {"ar": "مسح الجلسة", "en": "Clear session"},

    # ------------------------------------------------------------ tab names
    "tabs.text": {"ar": "📝 النص (إخفاء واسترجاع)", "en": "📝 Text (Mask & De-mask)"},
    "tabs.guard": {"ar": "🛡️ حماية الملفات (TXT/PDF/XLSX/CSV/DOCX)", "en": "🛡️ File Guard (TXT/PDF/XLSX/CSV/DOCX)"},
    "tabs.image": {"ar": "🖼️ الصور / PDF (OCR)", "en": "🖼️ Images / PDF (OCR)"},
    "tabs.reversible": {"ar": "🔐 CSV / Excel قابل للاسترجاع", "en": "🔐 Reversible CSV / Excel"},
    "tabs.about": {"ar": "ℹ️ عن الأداة", "en": "ℹ️ About"},

    # ------------------------------------------------------------ video tab
    "tabs.video": {"ar": "🎙️ صوت وفيديو",
                  "en": "🎙️ Voice and video"},
    "video.subheader": {"ar": "صوت أو فيديو ← نص ← إخفاء البيانات",
                       "en": "Voice or video → text → masked text"},
    "video.privacy_note": {"ar": "الملف والنص الأصلي بيفضلوا على جهازك. ابعت النص المحمي بس، مش الملف نفسه. في الفيديو بنسمع الصوت بس، والكلام المكتوب على الشاشة مش بيتقري.",
                          "en": "The file and the original text stay on your machine. Send only the masked text, not the file itself. In a video only the sound is used: text shown on the screen is not read."},
    "video.no_engine": {"ar": "محرك الخصوصية مش متاح، فالتاب ده مقفول.",
                       "en": "The privacy engine is not available, so this tab is off."},
    "video.upload": {"ar": "ارفع تسجيل صوتي أو فيديو (لحد 100 MB و5 دقايق)",
                    "en": "Upload a voice recording or a video (up to 100 MB and 5 minutes)"},
    "video.upload_first": {"ar": "ارفع الملف الأول. جرّب ببيانات وهمية.",
                          "en": "Upload a file first. Use fake data."},
    "video.kind_voice": {"ar": "🎙️ تسجيل صوتي",
                        "en": "🎙️ Voice recording"},
    "video.kind_video": {"ar": "🎬 فيديو: هنستخدم الصوت بس",
                        "en": "🎬 Video: only the sound is used"},
    "video.language": {"ar": "لغة الكلام",
                      "en": "Spoken language"},
    "video.lang_auto": {"ar": "تلقائي",
                       "en": "Detect"},
    "video.model": {"ar": "موديل Whisper",
                   "en": "Whisper model"},
    "video.model_help": {"ar": "small أدق، وbase أسرع.",
                        "en": "small is more accurate, base is faster."},
    "video.transcribe_btn": {"ar": "1) حوّل الصوت لنص",
                            "en": "1) Turn speech into text"},
    "video.working": {"ar": "بيسمع التسجيل...",
                     "en": "Listening..."},
    "video.no_speech": {"ar": "مفيش كلام اتلقط في الملف.",
                       "en": "No speech was found in the file."},
    "video.step_review": {"ar": "**راجع النص**",
                         "en": "**Review the text**"},
    "video.review_note": {"ar": "لو اسم أو رقم اتسمع غلط، صلّحه هنا: الكلمة الغلط ممكن تعدّي من غير إخفاء. راجع السطور اللي عليها ⚠️ كويس.",
                         "en": "Fix any name or number that was heard wrong: a misheard word can pass without being masked. Check the rows marked ⚠️ carefully."},
    "video.play": {"ar": "شغّل الملف",
                  "en": "Play the file"},
    "video.gaps": {"ar": "فيه كلام ما اتحوّلش لنص عند: {times}",
                  "en": "Some speech was not turned into text at: {times}"},
    "video.col_time": {"ar": "الوقت",
                      "en": "Time"},
    "video.col_text": {"ar": "النص",
                      "en": "Text"},
    "video.col_check": {"ar": "مراجعة",
                       "en": "Check"},
    "video.mask_btn": {"ar": "2) اخفي البيانات",
                      "en": "2) Mask the text"},
    "video.changed": {"ar": "النص اتغيّر. دوس إخفاء تاني.",
                     "en": "The text changed. Mask it again."},
    "video.blocked": {"ar": "اتمنع عند {at}: {reason}",
                     "en": "Blocked at {at}: {reason}"},
    "video.step_safe": {"ar": "**النص المحمي (ده اللي يتبعت)**",
                       "en": "**Masked text (this is what you send)**"},
    "video.masked_n": {"ar": "عدد القيم اللي اتخفت: {n}",
                      "en": "Values masked: {n}"},
    "video.step_reply": {"ar": "**رد الـ AI**",
                        "en": "**AI reply**"},
    "video.reply": {"ar": "الصق رد الـ AI هنا",
                   "en": "Paste the AI reply here"},
    "video.demask_btn": {"ar": "3) رجّع القيم الأصلية",
                        "en": "3) Restore the original values"},
    "video.restored": {"ar": "**الرد بعد الاسترجاع**",
                      "en": "**Restored reply**"},
    "video.session_closed": {"ar": "الجلسة انتهت. اعمل الإخفاء من الأول.",
                            "en": "The session ended. Mask the text again."},
    "video.err_library": {"ar": "مكتبة الصوت مش متثبتة. شغّل: pip install -r requirements-video.txt",
                         "en": "The speech library is not installed. Run: pip install -r requirements-video.txt"},
    "video.err_size": {"ar": "الملف أكبر من 100 MB.",
                      "en": "The file is larger than 100 MB."},
    "video.err_unreadable": {"ar": "الملف ده مش تسجيل صوتي أو فيديو سليم.",
                            "en": "This file is not a readable recording or video."},
    "video.err_no_audio": {"ar": "الملف ده مفيهوش صوت.",
                          "en": "This file has no audio track."},
    "video.err_too_long": {"ar": "التسجيل أطول من 5 دقايق.",
                          "en": "The recording is longer than 5 minutes."},
    "video.err_no_model": {"ar": "الموديل ده مش متحمّل على الجهاز. شغّل try_video_mask.py مرة واحدة بنفس الموديل عشان ينزل.",
                          "en": "This model is not on this machine yet. Run try_video_mask.py once with the same model to download it."},
    "video.err_unknown": {"ar": "حصل خطأ: {kind}",
                         "en": "Something went wrong: {kind}"},

    # ------------------------------------------------------------ text tab
    "text.subheader": {"ar": "النص: إخفاء ← (إرسال للـ AI) ← استرجاع",
                       "en": "Text: mask -> (send to AI) -> de-mask"},
    "text.example": {"ar": "تحميل مثال", "en": "Load an example"},
    "text.placeholder": {"ar": "— اختر مثال —", "en": "— choose an example —"},
    "text.upload_txt": {"ar": "...أو ارفع ملف ‎.txt", "en": "...or upload a .txt file"},
    "text.decode_error": {"ar": "🚫 تعذر فك ترميز الملف (المسموح UTF-8 أو Windows-1256).",
                          "en": "🚫 Could not decode the file (UTF-8 or Windows-1256 only)."},
    "text.input": {"ar": "النص (اكتب أو الصق)", "en": "Input text (type or paste)"},
    "text.mask_btn": {"ar": "1) إخفاء النص", "en": "1) Mask text"},
    "text.steps": {"ar": "#### خطوات المعالجة", "en": "#### Pipeline steps"},
    "text.original": {"ar": "**الأصل (البيانات المكتشفة متلوّنة)**", "en": "**Original (detections highlighted)**"},
    "text.safe": {"ar": "**النص الآمن (المسموح يخرج من جهازك)**",
                  "en": "**Safe text (what is allowed to leave your machine)**"},
    "text.copy": {"ar": "نسخة سهلة النسخ", "en": "Copy-friendly version"},
    "text.blocked": {"ar": "تم المنع - غير مسموح بالإرسال. السبب: {reason}",
                     "en": "BLOCKED - outbound not allowed. Reason: {reason}"},
    "text.show_values": {"ar": "إظهار القيم الأصلية في الجدول (على شاشتك فقط)",
                         "en": "Show original values in the table (local screen only)"},
    "text.demask_title": {"ar": "#### 2) استرجاع رد الـ AI", "en": "#### 2) De-mask the AI response"},
    "text.vault_info": {"ar": "التوكنز المحفوظة في ذاكرة الجلسة المشفّرة: {n}{img} "
                              "(في الرام بس، بتنتهي لوحدها، ومبتتبعتش لأي مكان؛ والأسرار مبتتخزنش أبدًا).",
                        "en": "Tokens kept in this session's encrypted memory: {n}{img} "
                              "(RAM only, expire automatically, never sent anywhere; secrets are never stored)."},
    "text.vault_img": {"ar": " (+ {n} توكن من تبويب الصور)", "en": " (+ {n} image token(s) from the Images tab)"},
    "text.ai_reply": {"ar": "رد الـ AI اللي فيه توكنز (عدّليه براحتك عشان تجربي رد حقيقي)",
                      "en": "AI response that contains tokens (edit freely to simulate a real reply)"},
    "text.demask_btn": {"ar": "استرجاع الرد", "en": "De-mask response"},
    "text.session_closed": {"ar": "الجلسة دي اتقفلت أو انتهت: مفيش حاجة تترجع من الخزنة.",
                            "en": "This session was closed or expired: nothing to restore from the text vault."},
    "text.restored": {"ar": "**النص بعد الاسترجاع**", "en": "**Restored text**"},
    "text.restored_n": {"ar": "التوكنز اللي رجعت: {n}", "en": "Tokens restored: {n}"},
    "text.unknown_tokens": {"ar": "{n} توكن مش موجود في خزنة الجلسة (اتساب زي ما هو): {tokens}",
                            "en": "{n} token(s) not found in this session's vault (left as-is): {tokens}"},
    "text.ai_summary": {"ar": "ملخص من الـ AI:\n", "en": "Summary from the AI:\n"},

    # ------------------------------------------------------------ shared table columns
    "col.type": {"ar": "النوع", "en": "Type"},
    "col.value": {"ar": "القيمة", "en": "Value"},
    "col.action": {"ar": "الإجراء", "en": "Action"},
    "col.confidence": {"ar": "الثقة", "en": "Confidence"},
    "col.source": {"ar": "المصدر", "en": "Source"},
    "col.start": {"ar": "البداية", "en": "Start"},
    "col.end": {"ar": "النهاية", "en": "End"},
    "col.sheet": {"ar": "الورقة", "en": "Sheet"},
    "col.column": {"ar": "العمود", "en": "Column"},
    "col.cells": {"ar": "الخلايا المخفية", "en": "Cells masked"},
    "col.above_header": {"ar": "(فوق الهيدر)", "en": "(above header)"},
    "col.auto": {"ar": "الاكتشاف التلقائي", "en": "Auto-detected"},
    "col.override": {"ar": "تغيير", "en": "Override"},
    "col.content_scan": {"ar": "فحص المحتوى", "en": "content scan"},
    "col.page": {"ar": "الصفحة", "en": "Page"},
    "col.count": {"ar": "العدد", "en": "Count"},
    "preview.rows": {"ar": "معروض أول {shown} من {total} صف", "en": "Showing first {shown} of {total} rows"},

    # ------------------------------------------------------------ file guard tab
    "guard.subheader": {"ar": "🛡️ حماية الملفات (TXT / PDF / XLSX / CSV / DOCX)",
                        "en": "🛡️ File Protection (TXT / PDF / XLSX / CSV / DOCX)"},
    "guard.limits": {"ar": "الحد الأقصى لحجم الرفع: {mb} MB | الحد الأقصى لصفحات PDF: {pages} | "
                           "الحد الأقصى لصفوف XLSX: {rows}",
                     "en": "Max upload size: {mb} MB | Max PDF pages: {pages} | Max XLSX rows: {rows}"},
    "guard.upload": {"ar": "اختر الملف المراد فحصه وحمايته (فحص استباقي + تنظيف Metadata + حجب البيانات الحساسة)",
                     "en": "Choose a file to check and protect (pre-read checks + metadata cleanup + masking)"},
    "guard.start": {"ar": "بدء الفحص والحماية", "en": "Check and protect"},
    "guard.text_ok": {"ar": "تمت حماية ملف {kind} بنجاح (الترميز المكتشف: {src} -> المخرج: {dst}).",
                      "en": "{kind} file protected (detected encoding: {src} -> output: {dst})."},
    "guard.download": {"ar": "تحميل ملف {kind} المحمي", "en": "Download the protected {kind} file"},
    "guard.pdf_ok": {"ar": "تمت حماية ملف PDF النصي بنجاح ({pages} صفحات | اللغة: {lang}).",
                     "en": "Text PDF protected ({pages} pages | language: {lang})."},
    "guard.xlsx_ok": {"ar": "تمت حماية ملف XLSX بنجاح ({sheets} أوراق عمل | الصور المزالة: {images}).",
                      "en": "XLSX protected ({sheets} sheets | images removed: {images})."},
    "guard.scanned": {"ar": "⚠️ {msg}\n\n- النوع: `{kind}`\n- اللغة المكتشفة: `{lang}`\n- الصفحات الممسوحة: `{pages}`",
                      "en": "⚠️ {msg}\n\n- Kind: `{kind}`\n- Detected language: `{lang}`\n- Scanned pages: `{pages}`"},
    "guard.docx_ok": {"ar": "تمت حماية ملف Word ({paragraphs} فقرة اتعدلت | صور اتفضّت: {images} | "
                            "روابط اتشالت: {links} | تعديلات محذوفة اتشالت: {deletions}).",
                      "en": "Word file protected ({paragraphs} paragraph(s) changed | pictures blanked: {images} | "
                            "links cleared: {links} | tracked deletions removed: {deletions})."},
    "guard.docx_blocked": {"ar": "🚫 ملف Word اترفض ومطلعش منه حاجة: {reason}",
                           "en": "🚫 Word file refused, nothing was produced: {reason}"},
    "guard.docx_restore": {"ar": "التوكنز اتحفظت في ذاكرة الجلسة: الصقي رد الـ AI في تبويب النص واستخدمي "
                                 "استرجاع الرد عشان القيم الحقيقية ترجع.",
                           "en": "The tokens are kept in this session's memory: paste the AI's reply in the Text tab "
                                 "and use De-mask response to get the real values back."},
    "guard.docx_no_engine": {"ar": "ملفات Word محتاجة مجلد `privacy-engine`.",
                             "en": "Word files need the `privacy-engine` folder."},
    "guard.rejected": {"ar": "🚫 تم رفض/حظر الملف [{code}]: {msg}", "en": "🚫 File rejected/blocked [{code}]: {msg}"},

    # ------------------------------------------------------------ reversible tab
    "rev.subheader": {"ar": "ملفات قابلة للاسترجاع (CSV / Excel): إخفاء ← خريطة مشفّرة ← استرجاع",
                      "en": "Reversible Files (CSV / Excel): mask -> encrypted map -> de-mask"},
    "rev.no_engine": {"ar": "مجلد `privacy-engine` غير متصل حاليًا. استخدمي تبويب **🛡️ حماية الملفات** "
                            "لحماية ملفات CSV و XLSX.",
                      "en": "The `privacy-engine` folder is not available. Use the **🛡️ File Guard** tab "
                            "to protect CSV and XLSX files."},
    "rev.sample_title": {"ar": "مفيش ملف؟ نزّل عينة", "en": "No file handy? Download a sample"},
    "rev.sample_csv": {"ar": "عينة people.csv", "en": "sample people.csv"},
    "rev.sample_xlsx": {"ar": "عينة people.xlsx", "en": "sample people.xlsx"},
    "rev.sample_note": {"ar": "العينة فيها عمود باسوردات: بالسياسة الافتراضية الملف **بيترفض**. "
                              "غيّري *الأسرار* لـ \"حذف نهائي\" في الشريط الجانبي عشان تشوفيه متخفي.",
                        "en": "The sample has a password column: with the default policy the file is "
                              "**rejected**. Switch *Secrets* to \"Remove permanently\" in the sidebar to see it masked."},
    "rev.upload": {"ar": "ارفع ملف CSV أو Excel", "en": "Upload a CSV or Excel file"},
    "rev.upload_first": {"ar": "ارفع ملف عشان تبدأ.", "en": "Upload a file to start."},
    "rev.guard_rejected": {"ar": "🚫 الملف اترفض من الفحص الأمني [{code}]: {msg}",
                           "en": "🚫 File rejected by security guard [{code}]: {msg}"},
    "rev.header_row": {"ar": "صف الهيدر (الصف اللي فيه أسماء الأعمدة)",
                       "en": "Header row (the row that contains column names)"},
    "rev.read_error": {"ar": "تعذرت قراءة الملف ({err}).", "en": "Could not read the file ({err})."},
    "rev.original": {"ar": "#### الملف الأصلي (معاينة محلية)", "en": "#### Original file (local preview)"},
    "rev.columns": {"ar": "#### إعدادات الأعمدة", "en": "#### Column settings"},
    "rev.columns_note": {"ar": "الأداة بتخمّن نوع كل عمود من اسمه. غيّري **تغيير** لو التخمين غلط: "
                               "`SKIP` = متلمسيش العمود، أو اختاري نوع زي `NID`.",
                         "en": "The tool guesses each column type from its header. Change **Override** if a guess "
                               "is wrong: `SKIP` = do not touch the column, or force a type such as `NID`."},
    "rev.mask_btn": {"ar": "1) إخفاء الملف", "en": "1) Mask file"},
    "rev.masking": {"ar": "جاري الإخفاء... (أول مرة مع NER بتحمّل الموديلات)",
                    "en": "Masking... (the first run with NER loads the models)"},
    "rev.secret_blocked": {"ar": "الملف اترفض بالسياسة: {err}. مفيش حاجة اتكتبت. "
                                 "شيلي السر من الملف، أو خلي الأسرار \"حذف نهائي\".",
                           "en": "FILE REJECTED by policy: {err}. Nothing was written. "
                                 "Remove the secret from the file, or set Secrets to \"Remove permanently\"."},
    "rev.mask_failed": {"ar": "فشل الإخفاء ({err}).", "en": "Masking failed ({err})."},
    "rev.done": {"ar": "تم. اتعمل {n} توكن مختلف.", "en": "Done. {n} unique token(s) created."},
    "rev.what": {"ar": "#### إيه اللي اتخفى", "en": "#### What was masked"},
    "rev.nothing": {"ar": "مفيش بيانات حساسة اتكتشفت.", "en": "Nothing sensitive was detected."},
    "rev.masked": {"ar": "#### الملف بعد الإخفاء (آمن للمشاركة)", "en": "#### Masked file (safe to share)"},
    "rev.downloads": {"ar": "#### التحميلات", "en": "#### Downloads"},
    "rev.dl_masked": {"ar": "الملف المخفي", "en": "Masked file"},
    "rev.dl_map": {"ar": "الخريطة (مشفّرة)", "en": "Mapping (encrypted)"},
    "rev.dl_key": {"ar": "المفتاح", "en": "Key"},
    "rev.keep_private": {"ar": "خلي **الخريطة** و**المفتاح** عندك بس. متبعتيهمش أبدًا مع الملف المخفي.",
                         "en": "Keep the **mapping** and the **key** private. Never share them with the masked file."},
    "rev.demask_title": {"ar": "#### 2) استرجاع ملف", "en": "#### 2) De-mask a file"},
    "rev.source": {"ar": "المصدر", "en": "Source"},
    "rev.src_last": {"ar": "استخدم الملف اللي اتخفى حالًا", "en": "Use the file I just masked"},
    "rev.src_upload": {"ar": "ارفع الملف المخفي + الخريطة + المفتاح", "en": "Upload masked file + mapping + key"},
    "rev.up_masked": {"ar": "الملف المخفي", "en": "Masked file"},
    "rev.up_map": {"ar": "الخريطة (‎.enc)", "en": "Mapping (.enc)"},
    "rev.up_key": {"ar": "المفتاح (‎.key)", "en": "Key (.key)"},
    "rev.upload_three": {"ar": "ارفعي التلات ملفات.", "en": "Upload all three files."},
    "rev.demask_btn": {"ar": "استرجاع الملف", "en": "De-mask file"},
    "rev.restoring": {"ar": "جاري الاسترجاع...", "en": "Restoring..."},
    "rev.demask_failed": {"ar": "فشل الاسترجاع ({err}).", "en": "De-masking failed ({err})."},
    "rev.restored_n": {"ar": "اترجع {n} توكن.", "en": "Restored {n} token(s)."},
    "rev.unknown_n": {"ar": "{n} توكن مش موجود في الخريطة (اتساب زي ما هو).",
                      "en": "{n} token(s) were not in the mapping (left as-is)."},
    "rev.roundtrip_ok": {"ar": "فحص الرحلة الكاملة نجح: الملف المسترجع مطابق للأصلي.",
                         "en": "Round-trip check passed: the restored file is identical to the original."},
    "rev.roundtrip_diff": {"ar": "الملف المسترجع مختلف عن الأصلي. ده متوقع لو السياسة شالت قيم نهائيًا "
                                 "(كروت، أسرار) أو لو نفس القيمة اتكتبت بأشكال مختلفة.",
                           "en": "Restored file differs from the original. Expected when the policy removed values "
                                 "permanently (cards, secrets) or when the same value was written in different formats."},
    "rev.dl_restored": {"ar": "الملف المسترجع", "en": "Restored file"},

    # ------------------------------------------------------------ image tab
    "img.subheader": {"ar": "الصور وPDF الممسوح: OCR وبعدين تغطية النص الحساس",
                      "en": "Images and scanned PDF: OCR, then cover sensitive text"},
    "img.no_engine": {"ar": "محرك الـ OCR مش متاح ({err}).", "en": "OCR engine is not available ({err})."},
    "img.how": {"ar": "طريقة الحماية", "en": "How to protect"},
    "img.mode_redact": {"ar": "مربعات سودا (الافتراضي، لا رجعة فيه)", "en": "Black boxes (default, irreversible)"},
    "img.mode_token": {"ar": "توكنز (رد الـ AI ممكن يترجع)", "en": "Tokens (the AI reply can be restored)"},
    "img.redact_note": {"ar": "الكلمات الحساسة بتتغطى بمربعات سودا. مفيش خريطة ومفيش حاجة تترجع. "
                              "لو الملف مينفعش يتقري أو يتأكد منه، بيتمنع.",
                        "en": "Sensitive words are covered with black boxes. There is no mapping and nothing to restore. "
                              "If the file cannot be read or verified it is blocked."},
    "img.token_note": {"ar": "كل عنصر حساس بيتبدل بتوكن زي [[PERSON_1]]. الخريطة بتفضل في ذاكرة الجلسة "
                             "وبتستخدم لاسترجاع رد الـ AI في تبويب النص. الصورة نفسها مبترجعش أبدًا. "
                             "اللي مينفعش يتعمل له توكن بأمان بيفضل مربع أسود.",
                       "en": "Each sensitive item is replaced by a token such as [[PERSON_1]]. The mapping stays in this "
                             "session's memory and is used to restore the AI's text reply in the Text tab. "
                             "The image itself is never restored. Items that cannot be tokenised safely stay black boxes."},
    "img.not_ready": {"ar": "الـ OCR مش متاح: {reason}", "en": "OCR is not available: {reason}"},
    "img.upload": {"ar": "ارفع صورة أو PDF ممسوح", "en": "Upload an image or a scanned PDF"},
    "img.original": {"ar": "#### الأصل (معاينة محلية)", "en": "#### Original (local preview)"},
    "img.protect_btn": {"ar": "حماية الملف", "en": "Protect file"},
    "img.running": {"ar": "جاري الـ OCR والتأكد من النتيجة...", "en": "Running OCR and verifying the result..."},
    "img.blocked": {"ar": "تم المنع: {err}. مفيش حاجة طلعت.", "en": "Blocked: {err}. Nothing was produced."},
    "img.failed": {"ar": "تم المنع: الحماية فشلت. مفيش حاجة طلعت.",
                   "en": "Blocked: protection failed. Nothing was produced."},
    "img.done": {"ar": "تم. اتغطى {n} عنصر.", "en": "Done. {n} item(s) covered."},
    "img.tokens_info": {"ar": "{n} توكن في خريطة الجلسة لحد دلوقتي. {fallback}"
                              "الصقي رد الـ AI في تبويب النص واستخدمي استرجاع الرد.",
                        "en": "{n} token(s) in this session's mapping so far. {fallback}"
                              "Paste the AI's reply in the Text tab and use De-mask response."},
    "img.fallbacks": {"ar": "{n} عنصر فضل مربع أسود (متعملش له توكن). ",
                      "en": "{n} item(s) stayed as black boxes (not tokenised). "},
    "img.protected": {"ar": "#### بعد الحماية (آمن للمشاركة)", "en": "#### Protected (safe to share)"},
    "img.download": {"ar": "تحميل الملف المحمي", "en": "Download protected file"},
    "img.review_title": {"ar": "#### راجعي اللي الـ OCR قراه", "en": "#### Check what the OCR read"},
    "img.review_note": {"ar": "التوكن بيخزن القيمة اللي الـ OCR قراها. لو غلط في حرف، الرد المسترجع هيبقى فيه "
                              "قيمة غلط. قارني كل قصاصة من الأصل بالقيمة وصححيها لو محتاجة، وبعدين احفظي. "
                              "القصاصات بتفضل في ذاكرة الجلسة بس.",
                        "en": "A token stores the value the OCR read. If it misread a character, the restored reply "
                              "would contain the wrong value. Compare each crop of the original with the value, "
                              "fix it if needed, then save. Crops stay in this session's memory only."},
    "img.save": {"ar": "حفظ التصحيحات", "en": "Save corrections"},
    "img.corrected": {"ar": "اتصحح {n} قيمة.", "en": "{n} value(s) corrected."},
    "img.no_changes": {"ar": "مفيش تغييرات.", "en": "No changes."},

    # ------------------------------------------------------------ table questions tab
    "tabs.qa": {"ar": "📊 أسئلة على جدول", "en": "📊 Ask a table"},
    "qa.subheader": {"ar": "اسأل عن جدول: الـ AI بيكتب خطة حساب، والحساب بيتعمل على جهازك",
                     "en": "Ask about a table: the AI writes a compute plan, the numbers are computed on your machine"},
    "qa.privacy_note": {"ar": "الصفوف عمرها ما بتخرج من جهازك. الـ AI بيشوف أسماء مستعارة للأعمدة (col_1، col_2...) "
                              "ونوع كل عمود، وسؤالك بعد إخفاء أي بيانات حساسة فيه.",
                        "en": "Rows never leave your machine. The AI sees column aliases (col_1, col_2, ...) and kinds, "
                              "and your question after any sensitive value in it is masked."},
    "qa.no_engine": {"ar": "التبويب ده محتاج محرك الاكتشاف (`privacy-engine`).",
                     "en": "This tab needs the detection engine (`privacy-engine`)."},
    "qa.upload": {"ar": "ارفع جدول (CSV أو XLSX أو TXT)", "en": "Upload a table (CSV, XLSX or TXT)"},
    "qa.sheet": {"ar": "رقم الورقة (للـ Excel)", "en": "Sheet number (Excel)"},
    "qa.loaded": {"ar": "اتقرى {rows} صف و{cols} عمود.", "en": "Read {rows} row(s) and {cols} column(s)."},
    "qa.cleaned": {"ar": "اتشالت صفوف أو أعمدة فاضية.", "en": "Empty rows or columns were removed."},
    "qa.step_columns": {"ar": "#### 1) الأعمدة", "en": "#### 1) Columns"},
    "qa.columns_note": {"ar": "النوع متخمّن من اسم العمود وقيمه. صححيه لو غلط. أعمدة `id` و`secret` "
                              "مبيشوفهاش الـ AI خالص ومينفعش تتحسب.",
                        "en": "The kind is guessed from the header and the values. Correct it if it is wrong. "
                              "`id` and `secret` columns are never shown to the AI and cannot be computed on."},
    "qa.kind": {"ar": "النوع", "en": "Kind"},
    "qa.alias": {"ar": "الاسم المستعار", "en": "Alias"},
    "qa.sent": {"ar": "بيتبعت؟", "en": "Sent?"},
    "qa.label_sent": {"ar": "اسمه بيتبعت؟", "en": "Header sent?"},
    "qa.what_llm_sees": {"ar": "اللي الـ AI هيشوفه بالظبط", "en": "Exactly what the AI will see"},
    "qa.hidden_cols": {"ar": "{n} عمود مخفي عن الـ AI (معرّفات أو أسرار).",
                       "en": "{n} column(s) hidden from the AI (identifiers or secrets)."},
    "qa.confirm_kinds": {"ar": "راجعت أنواع الأعمدة", "en": "I checked the column kinds"},
    "qa.confirm_first": {"ar": "أكدي أنواع الأعمدة الأول.", "en": "Confirm the column kinds first."},
    "qa.step_question": {"ar": "#### 2) السؤال", "en": "#### 2) Question"},
    "qa.question": {"ar": "سؤالك (عربي أو إنجليزي)", "en": "Your question (Arabic or English)"},
    "qa.question_placeholder": {"ar": "مثلًا: متوسط المرتب في كل قسم", "en": "e.g. average salary per department"},
    "qa.no_llm": {"ar": "مفيش مفتاح API للـ AI (`GOVSHIELD_LLM_API_KEY` و`GOVSHIELD_LLM_MODEL`). "
                        "تقدري تكتبي الخطة بنفسك بصيغة JSON، وهتعدي على نفس الفحص.",
                  "en": "No AI API key is set (`GOVSHIELD_LLM_API_KEY` and `GOVSHIELD_LLM_MODEL`). "
                        "You can write the plan yourself as JSON; it goes through the same checks."},
    "qa.manual_plan": {"ar": "خطة الحساب (JSON)", "en": "Compute plan (JSON)"},
    "qa.make_plan": {"ar": "اعمل الخطة", "en": "Make the plan"},
    "qa.planning": {"ar": "جاري عمل الخطة...", "en": "Making the plan..."},
    "qa.stale_plan": {"ar": "أنواع الأعمدة اتغيرت بعد الخطة. اعملي الخطة تاني.",
                      "en": "The column kinds changed after the plan was made. Make the plan again."},
    "qa.step_review": {"ar": "#### 3) راجعي الخطة قبل التنفيذ", "en": "#### 3) Review the plan before it runs"},
    "qa.question_sent": {"ar": "السؤال اللي اتبعت: {text}", "en": "Question as sent: {text}"},
    "qa.plan_json": {"ar": "الخطة بصيغة JSON", "en": "Plan as JSON"},
    "qa.plan_filter": {"ar": "فلتر: {cond}", "en": "Filter: {cond}"},
    "qa.plan_group": {"ar": "تجميع حسب: {cols}", "en": "Group by: {cols}"},
    "qa.plan_metric": {"ar": "{op} {col} ← `{name}`", "en": "{op} of {col} -> `{name}`"},
    "qa.plan_order": {"ar": "ترتيب حسب {by} ({dir})", "en": "Sort by {by} ({dir})"},
    "qa.plan_limit": {"ar": "أول {n} صف بس", "en": "First {n} row(s) only"},
    "qa.rows": {"ar": "الصفوف", "en": "rows"},
    "qa.op_in": {"ar": "{col} واحدة من: {values}", "en": "{col} is one of: {values}"},
    "qa.op_not_in": {"ar": "{col} مش واحدة من: {values}", "en": "{col} is not one of: {values}"},
    "qa.op_between": {"ar": "{col} بين {lo} و{hi}", "en": "{col} between {lo} and {hi}"},
    "qa.op_is_null": {"ar": "{col} فاضي", "en": "{col} is empty"},
    "qa.op_not_null": {"ar": "{col} مش فاضي", "en": "{col} is not empty"},
    "qa.metric_count": {"ar": "عدد", "en": "Count"},
    "qa.metric_sum": {"ar": "مجموع", "en": "Sum"},
    "qa.metric_avg": {"ar": "متوسط", "en": "Average"},
    "qa.metric_min": {"ar": "أقل قيمة", "en": "Minimum"},
    "qa.metric_max": {"ar": "أعلى قيمة", "en": "Maximum"},
    "qa.metric_median": {"ar": "الوسيط", "en": "Median"},
    "qa.metric_pct_of_total": {"ar": "النسبة من الإجمالي", "en": "Share of total"},
    "qa.dir_asc": {"ar": "تصاعدي", "en": "ascending"},
    "qa.dir_desc": {"ar": "تنازلي", "en": "descending"},
    "qa.approve": {"ar": "✅ موافقة وتنفيذ على جهازي", "en": "✅ Approve and run on my machine"},
    "qa.step_result": {"ar": "#### 4) النتيجة", "en": "#### 4) Result"},
    "qa.export_csv": {"ar": "تصدير CSV", "en": "Export CSV"},
    "qa.export_xlsx": {"ar": "تصدير Excel", "en": "Export Excel"},
    "qa.err_secret_file": {"ar": "الملف فيه سر تقني (باسورد أو مفتاح أو توكن) فاتمنع كله. شيله وارفع الملف تاني.",
                           "en": "The file contains a technical secret (password, key or token), so all of it is blocked. Remove it and upload again."},
    "qa.err_differencing": {"ar": "السؤال ده مع سؤال قبله ممكن يكشف مجموعة صغيرة من الأشخاص، فاتمنع.",
                            "en": "Together with an earlier question this could reveal a very small group, so it is blocked."},
    "qa.err_too_many": {"ar": "وصلت لحد الأسئلة للجدول ده في الجلسة.",
                        "en": "The question limit for this table in this session has been reached."},
    "qa.needs_confirm": {"ar": "مش متأكدين من نوع الأعمدة دي، راجعيها قبل التأكيد: {cols}",
                         "en": "The type of these columns is uncertain, check them before confirming: {cols}"},
    "qa.err_question": {"ar": "السؤال مينفعش يتبعت ({code}).", "en": "The question cannot be sent ({code})."},
    "qa.err_declined": {"ar": "الـ AI قال إن السؤال ده مينفعش يتجاوب بالعمليات المسموحة.",
                        "en": "The AI said this question cannot be answered with the allowed operations."},
    "qa.err_plan": {"ar": "الخطة اترفضت ومتنفذتش ({code}).", "en": "The plan was rejected and not run ({code})."},
    "qa.err_llm_config": {"ar": "إعداد الـ AI ناقص ({code}).", "en": "The AI is not configured ({code})."},
    "qa.err_llm": {"ar": "الـ AI مردش ({code}). مفيش حاجة اتنفذت.",
                   "en": "The AI did not answer ({code}). Nothing was run."},
    "qa.err_table": {"ar": "الجدول اترفض: {reason}", "en": "The table was refused: {reason}"},
    "qa.err_other": {"ar": "حصل خطأ ({kind}). مفيش حاجة اتنفذت.", "en": "Something failed ({kind}). Nothing was run."},

    # ------------------------------------------------------------ about tab
    "about.body": {
        "ar": (
            "### إزاي الـ Pipeline الموحدة بتشتغل\n"
            "```\n"
            "Input -> 0) Pre-Read Guards -> 1) Detect -> 2) Policy Check -> 3) Mask/Redact -> 4) Validate -> Safe Output\n"
            "```\n"
            "0. **فحص قبل القراءة (`guards/file_validator.py`)**: حد للحجم (`{mb} MB`)، ومطابقة الـ magic bytes "
            "مع الامتداد، ورفض الـ PDF المحمي بباسورد، وحماية من ZIP/XLSX bombs (`{unzip_mb} MB` بعد فك الضغط)، "
            "وحد لصفحات PDF (`{pages}`)، وحدود لصفوف وأوراق XLSX (`{rows}` صف / `{sheets}` ورقة).\n"
            "1. **الاكتشاف**: Regex ومتحققات مصرية ومالية (تاريخ الرقم القومي، Luhn، IBAN mod-97، "
            "الموبايل والأرضي، الرقم الضريبي، الباسبور)، وقاموس أسماء، وموديلات NER اختيارية.\n"
            "2. **السياسة**: أي *سر* (مفتاح خاص، باسورد، API key، توكن) بيمنع المعالجة فورًا (fail-closed).\n"
            "3. **الإخفاء / الحذف**:\n"
            "   * **حماية الملفات**: تنظيف TXT (`UTF-8` / `Windows-1256` ← `UTF-8`)، وحجب نص الـ PDF ومسح الـ metadata، "
            "ورفض الـ PDF الممسوح أو المختلط مع تنبيه (استخدمي تبويب الصور / PDF (OCR) ليهم)، وتنظيف أوراق XLSX "
            "(`Sheet_1..N`) والخلايا والتعليقات، وملفات Word (الفقرات والجداول والهيدر والفوتر والتعليقات "
            "والحواشي والـ metadata، والصور بتتفضّى).\n"
            "   * **الوضع القابل للاسترجاع**: القيم الحساسة بتتبدل بتوكنز (`[[PHONE_A1B2C3D4]]`) "
            "عشان ردود الـ AI أو الجداول تترجع محليًا من غير ما المفاتيح تخرج من جهازك.\n"
            "4. **التحقق**: فحص بعدي (fail-closed) بيتأكد إن مفيش أي نمط حساس فضل في الناتج أو اللوجات.\n"
        ),
        "en": (
            "### How the Unified Pipeline Works\n"
            "```\n"
            "Input -> 0) Pre-Read Guards -> 1) Detect -> 2) Policy Check -> 3) Mask/Redact -> 4) Validate -> Safe Output\n"
            "```\n"
            "0. **Pre-Read Guards (`guards/file_validator.py`)**: size caps (`{mb} MB`), "
            "magic-byte vs. extension verification, password-protected PDF rejection, "
            "ZIP/XLSX bomb protection (`{unzip_mb} MB` uncompressed limit), "
            "PDF page limit (`{pages}`), and XLSX row/sheet limits (`{rows}` rows / `{sheets}` sheets).\n"
            "1. **Detect**: Regex + Egyptian & financial validators (NID date check, Luhn, IBAN mod-97, "
            "Egyptian mobile/landline, Tax ID, Passport), name dictionary, and optional NER models.\n"
            "2. **Policy Check**: any detected *secret* (private key, password, API key, token) blocks processing "
            "immediately (fail-closed).\n"
            "3. **Mask / Redact**:\n"
            "   * **File Guard**: sanitizes TXT (`UTF-8` / `Windows-1256` -> `UTF-8`), redacts text PDFs and scrubs "
            "metadata, rejects scanned/hybrid PDFs with a warning (use the Images / PDF (OCR) tab for those), and "
            "sanitizes XLSX sheets (`Sheet_1..N`), cells and comments, and Word files (paragraphs, tables, headers, "
            "footers, comments, notes and metadata; pictures are blanked).\n"
            "   * **Reversible Mode**: replaces sensitive values with tokens (`[[PHONE_A1B2C3D4]]`) "
            "so AI responses or spreadsheets can be restored locally without keys ever leaving your machine.\n"
            "4. **Validate**: fail-closed post-check ensures no sensitive pattern remains in the output or logs.\n"
        ),
    },
}


def get_lang() -> str:
    try:
        import streamlit as st
        lang = st.session_state.get("lang", DEFAULT_LANG)
    except Exception:
        lang = DEFAULT_LANG
    return lang if lang in LANGS else DEFAULT_LANG


def t(key: str, lang: str | None = None, **kwargs) -> str:
    """Translated text for key. A missing key raises KeyError on purpose (caught by the tests)."""
    text = STRINGS[key][lang or get_lang()]
    return text.format(**kwargs) if kwargs else text


def labels(key_for):
    """format_func for a radio/selectbox whose options are codes: the language is fixed when the
    widget is drawn, so the labels Streamlit stores and the labels it shows always match."""
    lang = get_lang()
    return lambda option: t(key_for(option), lang=lang)


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


RTL_CSS = """
<style>
/* Arabic: whole page right-to-left; code blocks and tables of values stay left-to-right */
.stApp, [data-testid="stSidebar"] { direction: rtl; }
.stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
[data-testid="stSidebar"] p, [data-testid="stSidebar"] label { text-align: right; }
.stApp pre, .stApp code, [data-testid="stDataFrame"], [data-testid="stTable"] { direction: ltr; text-align: left; }
/* typed text (JSON, English, numbers) picks its own direction line by line */
.stApp textarea, .stApp input { unicode-bidi: plaintext; text-align: start; }
</style>
"""


def rtl_css(lang: str | None = None) -> str:
    return RTL_CSS if (lang or get_lang()) == "ar" else ""
