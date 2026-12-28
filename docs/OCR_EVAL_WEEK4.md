# OCR evaluation on made-up scans and phone photos (Week 4)

    python eval/ocr_bakeoff/privacy_eval.py

36 pages (English, Arabic, mixed; PNG and PDF; tilt, perspective, shadow, noise, blur, JPEG, half
size, a combined "phone photo"). Redact mode, NER models off, Tesseract ara+eng. Run on `main` at `dd9f2c9`. "Hidden" = at least
75% of the value's box is black.

| | |
| --- | --- |
| Pages written / blocked | 36 / 0 |
| Sensitive values on written pages | 144 |
| Hidden | 141 |
| **Still visible in a written file** | **3 (all national IDs)** |

## Failing cases

| Page | What happened |
| --- | --- |
| mixed, perspective, PNG | National ID fully readable, file written |
| arabic, phone photo, PNG | National ID partly readable, file written |
| arabic, phone photo, PDF | National ID visible, file written |

## Cause (checked on the mixed perspective page)

Tesseract read the 14 digits as `5`, `85` or `5+`, with confidence 56 to 85, in a box about 300 px
wide and 30 px high. The word is not sensitive by its text, so it is not covered, and the second read
misreads it the same way, so verification passes.

## To try (not done, not tested)

Treat a word whose box is far too wide for its character count as unread, and cover it. It must be
measured for over-masking on clean pages. This is in `ocr_engine.py`, outside the data engine.

## Not measured

Names (need the NER models), real scans or photos, handwriting, ID card backgrounds, over-masking.
