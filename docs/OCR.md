# OCR for images and scanned PDFs

Status: implemented on branch `feature/ocr`. It was Out of Scope for the MVP (BRD 4.2), so
adding it needs a change-control entry (SRS 14.4).

## What it does
- Supported: PNG, JPG/JPEG, BMP, TIFF (single frame) and PDF (every page is rendered as an image).
- The page is first copied and cleaned for the OCR (see Preprocessing below). Only that copy is read; the picture that is
  painted on keeps its own size and geometry.
- Tesseract reads the copy (ara+eng, two passes with different binarisation).
- The same detection used for text/CSV/XLSX runs on the recognised text.
- Matching words are covered (see Modes below). Words read with low confidence are always covered with black boxes.
- The output is rebuilt from pixels (EXIF and metadata are dropped). A PDF output has no text layer
  and no metadata.
- The protected file is read by OCR again. If anything sensitive can still be read, the file is blocked.

## Blocked (no output file is written)
Corrupt or unreadable file, unsupported type, multi-frame image, encrypted PDF, too many pages,
image too large, OCR engine or language data missing, OCR timeout, no readable text,
text too unclear to verify, sensitive data still readable after protection.

## Preprocessing (what the OCR reads)
`privacy-engine/files/ocr_preprocess.py`. Each step runs only when the page measures as needing it, so a clean page is
read exactly as before.

| Step | When | Why |
|---|---|---|
| Autocontrast, resize | always; enlarged below 1200 px on the long side (3x at most), reduced above 5000 px | as before |
| Deskew | tilt of 0.4 degrees or more (search range 15 degrees, and the rows must get at least 15% sharper) | Tesseract loses words, and then tokens, on tilted text |
| Flatten light | the paper colour varies by more than 40 grey levels across the page | a shadow or a bright corner makes one side unreadable |
| Denoise (non-local means) | mean difference from a 3x3 median above 3.0, measured on the original | speckle and sensor noise |
| CLAHE | 0.5% to 99.5% grey range below 120, measured on the original | faded print |

The OCR copy is not the page that is painted on. The copy keeps a 3x3 matrix (original pixels to OCR pixels); every word
box is mapped back through its inverse, as the bounds of the four mapped corners, so boxes only ever grow and land on the
original pixels. The protected picture therefore keeps the size of the upload, which the PDF and upload paths need.
The verification re-read uses the same preprocessing, so it is at least as sensitive as the first read.

`GOVSHIELD_OCR_PREPROCESS` = `adaptive` (default) or `basic` (autocontrast and resize only, the old behaviour). It needs
OpenCV (`opencv-python-headless`); if that is not installed, or a step fails on an odd picture, the basic path is used.

Measured on synthetic pages (English, Arabic, mixed; 3 pages x 10 variants: clean, tilt 3/6/-8 degrees, noise, faded,
shadow, JPEG q15, half size, tilt + noise) with `GOVSHIELD_OCR_PREPROCESS=basic` against `adaptive`:
- Black boxes: with basic, some sensitive ink stayed visible in 6 of the 30 runs (tilt 6 and -8 degrees on Arabic and
  mixed pages, tilt -8 on English, shadow on Arabic and mixed pages). With adaptive every value was fully hidden in all 30.
- Tokens (tilt 6, tilt -8 and shadow, 9 runs): basic gave 0 to 2 tokens in 8 of them (4 in the ninth), the rest black
  boxes. Adaptive gave at least as many tokens as the clean page in all 9.
- Cost: under 0.1 s per page when no step is needed, about 1 s when denoising runs.

## Rules for OCR (where they are)
All in `privacy-engine/files/ocr_rules.py`. The shared detection in `privacy-engine/detection/` is written for
clean text, so these rules sit on top of it and apply to images only.

| Rule | What it does | Why |
|---|---|---|
| R1 OCR confusions | In a mostly-numeric run, O/o, I/l/\|, S, B, Z are read as digits before detection. Never inside a word. | `O1O 1234 5678` is still found as a phone number |
| R2 Long numbers | Any run of 9 or more digits is covered even if no pattern or checksum matches. Runs with fewer than 3 distinct digits are ignored. `GOVSHIELD_OCR_MIN_DIGITS` (0 turns it off). | A card with one misread digit, a non-Egyptian phone, a phone with a misread prefix |
| R3 IBAN-shaped text | Covered even if the checksum fails. | One misread character breaks the IBAN checksum |
| R4 Token eligibility | A token only for values that pass their check (see Modes), never for passwords or secrets. | A misread value must not be restored later |

Dates (2026-11-30), page numbers, totals (1,234,567) and similar short numbers are not covered. Long reference or
invoice numbers (9+ digits) are covered on purpose. The other limits (confidence, pages, size, timeout) are at the
top of `ocr_engine.py` and listed under Settings. The final re-read uses the same rules, so a leftover long number
blocks the file. In token mode the token boxes are blanked before that re-read, because their text is ours.

## Unread ink (text the OCR could not see)
`privacy-engine/files/ocr_ink.py`. If Tesseract cannot see some text at all (very faint print, a stamp,
handwriting, an odd font) it returns no word for it, so nothing is detected and nothing is covered.
This check looks at the pixels instead:
1. It marks stroke edges (max minus min of the 3x3 neighbourhood >= `GOVSHIELD_OCR_UNREAD_CONTRAST`, default 6 grey levels).
2. It drops page-long lines (table borders) and erases everything either OCR pass read.
3. What is left is grouped into text-line bands and segments. Thin rules, underlines, dots, bullets,
   checkboxes and sparse noise are ignored.
4. Each remaining segment is covered with a black box (counted as `UNREAD_TEXT`, never tokenised).
   If the unread part is more than `GOVSHIELD_OCR_UNREAD_MAX_AREA` (0.25) of the page, the file is blocked
   instead of guessed at.

`GOVSHIELD_OCR_UNREAD` = `cover` (default), `block` (refuse any file that has unread ink) or `off`.
It needs numpy, which is already installed with pandas.

Measured on synthetic pages: a phone number printed 6 to 24 grey levels away from white is read by neither
OCR pass and stays visible when this check is off; with it on it is covered. Ordinary pages, quality variants,
a table with rules, an underline and a checkbox produce no unread regions.

## Modes
- Black boxes (default, `image_mode="redact"`): irreversible. No mapping, no key file. Safest, and the
  right choice for highly sensitive documents.
- Tokens (`image_mode="token"`): each sensitive item is replaced by a short token such as `[[PERSON_1]]`
  drawn on a white box. The same value always gets the same token, so the AI can tell that two places
  mention the same person. The token -> value mapping is saved encrypted (same Fernet files as CSV/XLSX)
  and the AI's text reply is restored locally.
  - It restores the reply, not the image. Nothing keeps the original pixels.
  - The mapping stores the value the OCR READ, and an OCR misread would be restored wrongly later
    (a phone read as 91912345678 instead of 01012345678). So an item gets a token only if ALL hold:
    its structure check passes (Egyptian NID: length, century, real birth date, governorate code;
    Egyptian mobile; card Luhn; IBAN mod 97; email syntax), both OCR passes read the same value at the
    same place, every word was read with confidence >= `GOVSHIELD_OCR_TOKEN_MIN_CONF` (75), it sits on
    one line, it is not a password or secret, and a legible token fits (`GOVSHIELD_OCR_TOKEN_MIN_FONT`,
    13 px). Anything else is a black box with no mapping entry.
  - Names and addresses have no checksum, so they rely on the two-pass agreement and the confidence
    limit only. This reduces misreads but cannot remove them.
  - The remaining safety net is a person: in the Streamlit Images / PDF tab, "Check what the OCR read"
    shows a crop of the ORIGINAL pixels next to the stored value and lets the user fix it before
    relying on the restore. The CLI has no review step.
  - Extra check in this mode: the original values found before protection must not be readable
    in the result.
  - Numbering is per type and per vault. In the Streamlit app one vault lives for the session, so
    numbers never repeat across images. Using separate runs of the CLI on two images can produce
    the same token for different values; keep each image with its own mapping file.

## CLI
```
python mask_file.py mask scan.png                          # black boxes
python mask_file.py mask scan.png --image-mode token       # tokens + scan.masked.png.map.enc/.key
python mask_file.py restore reply.txt --map-file scan.masked.png.map.enc --key-file scan.masked.png.key
```
In the Streamlit app, choose the mode in the Images / PDF tab, then paste the AI reply in the Text tab
and use De-mask response.

## Behaviour to know
- In black-box mode there is no mapping or key file and `unmask` refuses images.
- A PDF with a real text layer is also rasterised and OCR'd, so its text layer is not kept.
- An image with no text at all is blocked (cannot be verified). Set `GOVSHIELD_OCR_ALLOW_NO_TEXT=1`
  to allow it, only if the team decides so.

## Settings (environment variables)
`GOVSHIELD_TESSERACT_CMD`, `GOVSHIELD_TESSDATA`, `GOVSHIELD_OCR_LANGS` (default `ara+eng`),
`GOVSHIELD_OCR_MIN_CONF` (50), `GOVSHIELD_OCR_MIN_DIGITS` (9), `GOVSHIELD_OCR_UNREAD`, `GOVSHIELD_OCR_UNREAD_CONTRAST`, `GOVSHIELD_OCR_UNREAD_MAX_AREA`, `GOVSHIELD_OCR_MIN_PAGE_CONF` (40), `GOVSHIELD_OCR_MAX_PIXELS`,
`GOVSHIELD_OCR_MAX_PAGES` (30), `GOVSHIELD_OCR_TIMEOUT` (90 s per OCR call), `GOVSHIELD_OCR_PDF_DPI` (250).

## Setup on Windows
1. Install Tesseract (UB Mannheim build) and tick the Arabic language data, or copy `ara.traineddata`
   into its `tessdata` folder.
2. If it is not on PATH, set `GOVSHIELD_TESSERACT_CMD` to `tesseract.exe`.
3. `pip install -r requirements-dev.txt`, then `python tests/test_ocr.py`.

## Known limits (state these in the report)
- Text the OCR cannot read is only covered if it shows up as ink: the unread-ink check needs about 6 grey
  levels of local contrast. Text fainter than that, or hidden in a photo or a busy background, can still be
  missed. Handwriting, stamps and logos are covered as a whole (the content is unknown), which also covers
  harmless graphics.
- Very low resolution, stylised fonts, busy backgrounds and heavy noise can be over-covered.
- Digits can be misread (for example O and 0), so a number may not match the ID/phone pattern.
- Arabic OCR accuracy is lower than English. Measure it on your own scans before claiming coverage.
- Images with a name that is not in the name dictionary are protected only when the NER model is on.
- Phone numbers other than Egyptian mobiles (010/011/012/015) are never tokenised: they stay black boxes.
- Tokens are drawn so that people and AI models can read them, but a model can still misread a token; the restore
  step leaves unknown tokens untouched.
- The tests use synthetic images drawn by code, not real scans.
