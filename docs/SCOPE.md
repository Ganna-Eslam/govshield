# Scope

## This phase

- ChatGPT in Chrome, through the extension and the local service on `127.0.0.1:8000`.
- Typed messages and uploads: text, CSV, XLSX, PDF (text layer and scanned), PNG, JPEG, WebP.
- One policy for text and files: values are removed for good or tokenised, as in the README
  table.
- Test accounts and fake data only.

## Not in this phase

- claude.ai and every other site, voice, desktop and mobile apps.
- Word documents (`.docx`) and archives; they are refused with a reason.
- Handwriting and heavily distorted pictures.
- Crowded phone photos (for example a photographed paper with a dense table, stamps and a signature): the page is never sent unprotected, but unreadable areas are covered with large `[[HIDDEN]]` boxes, so the picture may be hard to use, or the file is blocked. A text-first path for pictures (sending the recognised text with tokens instead of a redrawn picture) was considered and left out of this phase. See docs/OCR.md, known limits.
- Any claim of compliance with a regulation.
- The Phase 2 agent: its design is open (whether the model is local or external, how much the
  agent may see). The rule that does not change: the model never sees the original values.

## Decisions

## Decision: OCR for images and scanned PDFs
Added after the MVP baseline (see docs/OCR.md). Covers PNG, JPG, BMP, TIFF and PDF.
Masking is irreversible and the file is blocked whenever it cannot be read or verified.

Note (updated): in the extension, pictures and scanned PDFs get tokens on white boxes for names, phones and similar values, and black boxes for cards, CVV, expiry, passwords and anything the OCR is not sure of. The irreversible black-box mode described above is the one the Streamlit app tab uses.
