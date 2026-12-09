# GovShield spike v4.1 - restore on the way back

v4.1 keeps everything v3 proved (mask before send, edited body accepted, upload rewrite with
`file_size` fixed, BLOCKME fail-closed) and restores the reply: `[[PERSON_TEST]]` reaches the page as
the original text, `PINEAPPLE`.

v4 missed it on the live run because the reply text does not arrive only as patch appends. v4.1 reads
both shapes the stream actually uses.

## Files

| File | What it is |
| --- | --- |
| `manifest.json` | unchanged from v3, no new permissions, still one MAIN-world content script |
| `probe-main.js` | v4.1 drop-in replacement for your v3 file |
| `selftest.html` | the self-test page, open it from disk |
| `selftest.js` | the self-test cases; it calls the real code in `probe-main.js`, it does not copy it |
| `run-selftest-node.js` | optional: the same cases under Node, if you want to check without Chrome |

All files stay in one folder, next to `manifest.json`.

## The two shapes the reply arrives in

Both were captured from the live run and both write to the same path,
`/message/content/parts/0`, which is why a token split between them still joins.

1. A message-object delta, with no `p` and often no `o`. The text is inside the message:

   `{"v":{"message":{ ... "content":{"content_type":"text","parts":["[["]}, ... }},"c":3}`

   The first one in the stream is an add at the root: `{"p":"","o":"add","v":{"message":{...}}}` with
   an empty first part.

2. A patch list, where the outer object has `o:"patch"` and a `v` array (the finishing patches have
   the `v` array and no `o` at all):

   `{"o":"patch","v":[{"p":"/message/content/parts/0","o":"append","v":"PERSON_TEST]]"}, ...]}`

The rest of the stream is not reply text: `event: delta_encoding` with `data: "v1"`, a token event, a
moderation event and `message_marker` events. They pass through untouched. The one exception is the
server's echo of the user's own message (`input_message.content.parts`), which carries the masked text:
it is restored too, so the page never shows the token back to the person who typed the original.

## Reload the extension

1. `chrome://extensions` -> Developer mode on -> **Load unpacked** -> pick the folder (first time only).
2. After any edit to `probe-main.js`, click the **Reload** (circular arrow) button on the GovShield card.
3. **Refresh the chatgpt.com tab.** The content script only injects on page load, so reloading the
   extension alone leaves the old script running in the open tab.

## What to type

- `PINEAPPLE` anywhere in a message: it leaves as `[[PERSON_TEST]]` and the reply shows `PINEAPPLE`.
- `BLOCKME` in a message: the send fails client side, nothing leaves the browser.
- Upload a `.txt` file containing `PINEAPPLE`: the upload body is rewritten and the size is corrected
  in `claim_and_finish`. A reply that quotes the file comes back restored too.

Use a separate Chrome profile, a test account and fake text only.

## Console on a successful restore

```
[GovShield spike] v4.1 loaded (observation + test hooks + streamed restore)
[GovShield spike] fetch POST chatgpt.com/backend-api/f/conversation {"json":{...}}
[GovShield spike] TEST HOOK: replaced 1 part(s), adjusted 0 attachment size(s)
[GovShield spike] response 200 text/event-stream; charset=utf-8
[GovShield spike] restore: response body wrapped, 1 token(s) in this request's map
[GovShield spike] sse event: delta_encoding "string(2)"
[GovShield spike] sse event:- {"type":"string(13)","input_message":{...}}
[GovShield spike] restore: rewrote 1 patch value(s)
[GovShield spike] sse event: delta {"v":{"message":{...}}}
[GovShield spike] restore: rewrote 1 patch value(s)
[GovShield spike] sse event: delta {"o":"string(5)","v":{"array(3)":[...]}}
[GovShield spike] restore: rewrote 1 patch value(s)
```

and the reply bubble shows `PINEAPPLE`, not `[[PERSON_TEST]]`. Three rewrites is the normal count here:
the echo of your own message, the message delta carrying `[[` (its tail is held back), and the patch
that completes it.

Reading the lines:

- No `restore: response body wrapped` line means the request had no token in its map (no `PINEAPPLE`
  typed, no upload) or the response was not `text/event-stream`. Nothing was touched.
- `wrapped` but no `rewrote` line means the token never appeared in the stream in a shape the engine
  recognises. That is what v4 did: it only looked at patch appends, so the `[[` in the message delta
  went past it.
- `restore: internal error` would mean the transform gave up and passed the rest of the stream
  through untouched, so the page keeps working and you see the raw token.

## Run the self-test page

Double-click `selftest.html` (it opens as `file:///...` in Chrome). Keep it in the same folder as
`probe-main.js` and `selftest.js`; it loads them with plain `<script>` tags, no server, no build, no npm.

You should see a green **PASS - 50 of 50 cases passed**, a replay panel showing the reply from the
live run ending as `"PINEAPPLE"`, and one row per case. A red row prints the expected and the actual
text.

The list below covers the first 41 of them, the v4.1 set. The cases added since cover the upload
path (the bytes that go to the service, the size correction, and a picture whose length changed
being stopped in the extension) and the same-length picture rule. They cover: the token inside one event; split across two byte chunks (and at every possible
byte split of one event); two tokens in one event; the token in more than one patch; split across two
and three events; a nested `o:"patch"` list; a full-value `o:"replace"`; the real captured sequence
whole and fed in 3-byte chunks; the non-text events coming through untouched; a message-object delta
carrying the whole token, text around it, a non-string part, and the token split across two message
deltas; a patch list with no `o` at all; a second content part; a non-string patch value; malformed
JSON passed through; `data: [DONE]`; byte-identical output when there is no token (with and without
message deltas); CRLF framing; Arabic and emoji split at awkward byte boundaries; `$` and backslash in
the restored text; the held tail flushed at end of stream; two concurrent requests keeping separate
maps; plus three cases on the request side.

The fixtures are rebuilt from the console log of the live run. That log recorded shapes and string
lengths, not values, so the text-bearing events match the logged shapes and key order exactly, the
path strings are reconstructed from their logged lengths, and ids, timestamps and the non-text event
type names are placeholders of the logged length.

## What this spike does not cover

Only `PINEAPPLE` -> `[[PERSON_TEST]]`. A landline number, an address, an account number or any other
entity type is not part of this spike. The restore map accepts any number of `token -> original` pairs,
but only this one pair is wired up, and one fixed token is reused for every occurrence.

## Assumptions still open

Proved by the live log: the two shapes above, the `delta_encoding` event, `data: "v1"`, the patch list
with and without an outer `o`, the finishing patches, and that the text path is
`/message/content/parts/0`.

Still assumed:

- A message-object delta states the part's content (the page merges the message in) rather than
  adding to it. If the page instead appends the part, the only case that changes is a token split
  across two message deltas: the engine emits the restored word, and the page would show the earlier
  text plus the restored word either way. Nothing is lost, but I could not settle it from the log.
- That no other part of the stream carries reply text needing the token rewritten (a title, a
  `model_dil_v2` fallback, a metadata echo). Those are not rewritten, by design: only message content
  parts, the echoed input message, and patch `v` strings are.
- That the echo of the user's message is worth rewriting. It is the server's copy of what was sent, so
  restoring it can only make the page match what the person typed, but the log cannot show whether the
  page renders that bubble from the echo or from its own local copy. Rewriting it is harmless either way.
- That the held tail can be prepended to the next delta for the same path without the page noticing
  the extra patch. No synthetic patch is injected mid-stream; held tails are only flushed at the end
  of the stream, and only when a stream ends mid-token.

## Two behaviours worth knowing

- A token split across two deltas is held back until it completes, so the original word appears in one
  step rather than half-masked.
- The token map is built per request and each request gets its own transform state. The only thing
  shared between requests is the token learned from an uploaded file, because an upload is not tied to
  a chat request. With one fixed token that cannot collide; real masking should give each value its
  own token.

## Uploads (v5.3)

Typed text was the whole story up to v5.2. From v5.3 the bytes of an uploaded file are
masked too, before they leave the browser.

### What the page does

The raw bytes of an upload leave in exactly one request: an XHR `PUT` to
`<bucket>.oaiusercontent.com/files/<uuid>/raw`, with the file as the request body. The
console capture of 6 Dec 2026 shows the whole sequence: `POST /backend-api/files/upload_reservations`,
then that `PUT`, then `POST .../file_<id>/claim_and_finish` with `file_size`.

`probe-main.js` intercepts the `PUT`, sends the bytes to the local service through
`bridge.js` and `background.js`, and sends the masked bytes instead. Two numbers then have
to match the new size, and both are corrected:

- `file_size` in `claim_and_finish`, matched by the id in its URL;
- `size` in `messages[].metadata.attachments[]` of the chat request, matched by
  `id` (`file_` plus the hex from the PUT path).

Anything that goes wrong aborts the request (`xhr.abort()`), shows the banner, and logs
the reason. The original bytes are never sent. A fetch-based `PUT` to the same host is
handled the same way, in case the page changes.

### What the service does with the bytes

`POST /api/v1/protect/file` (multipart) routes by magic numbers, not by file name:

| Kind | Engine | Tokens |
| --- | --- | --- |
| text, md, csv, tsv, json, log | `detect()` + `mask()`, the same as typed text | `[[PHONE_A1B2]]` |
| xlsx (OOXML) | `privacy-engine/files/file_masker.py`, in memory, no key files | `[[PHONE_1A2B3C4D]]` |
| pdf with a text layer | values redacted in place, token inserted as text | `[[PHONE_A1B2]]` |
| pdf that is a scan, or has Arabic text | `privacy-engine/files/ocr_engine.py`, token mode | `[[PERSON_1]]` |
| png, jpeg, bmp, tiff | same OCR path | `[[PERSON_1]]` |
| webp | same OCR path, and the masked picture comes back as WebP | `[[PERSON_1]]` |

Refused, with a plain reason: a zip or DOCX, an old or password-protected Excel file, a GIF,
a binary file, and anything whose bytes match nothing here.

Arabic PDFs take the OCR path on purpose. Writing Arabic back into a PDF as text loses the
shaping, and the text layer comes back scrambled, so a token in it would not be readable.

### The leak check (why the same file always gets the same answer)

After masking, the service re-reads the masked text with the same detectors. Two things had to
change before that re-read could be trusted, because the same 704-byte file was refused once
and accepted on the retry.

- **Tokens are derived from the value, not drawn at random.** `[[PHONE_A1B2]]` is now
  `HMAC(per-process key, value)` cut to four hex characters, so one value gets one token for
  the life of the service, the masked bytes of a file are identical on every attempt, and the
  re-read sees the same text each time. The key is random per process, so tokens from two runs
  cannot be linked to each other. A clash widens the token to six or eight hex characters.
- **The re-read never looks inside a token.** Every token is replaced by blocks of the same
  length before the detectors run. `[[EMPLOYEE_ID_E269]]` sits right after the "Employee ID"
  keyword and read back as the employee number `E269`, which is why the same file was refused
  about a third of the time and accepted the rest: only some random hex strings look like a
  number. The NER models were the other half of the same problem, because the random characters
  inside a token shift a borderline name in or out of a PERSON span.
- **A value the re-read still finds is masked, not refused.** Up to four passes. A password or
  key is still a hard refusal, and a value that survives into the masked text still blocks.
- **The exemption is the exact tokens this operation minted, never a shape.** `_neutralize()`
  blanks the tokens in this upload's own map, at the positions where they sit, and leaves
  everything else alone, so a file that carries a token-shaped string still has its contents
  read by the detectors. Blanking every token-shaped string would open a hole a crafted file
  could use, and there is a test for it.
- **A refusal carries a reason and a count, never a value.** The reason is shown in the browser
  and can end up in a log, so it says "the file contains a password or a key (1 match(es))" or
  "a value from the file is still in the masked text (1 of 13 values)" and never the value
  itself. The same rule holds in `pipeline.py`, including its catch-all, which reports the
  exception type and not its text.

The same defect sat in the typed-text path (`privacy-engine/pipeline.py`), which called
`validate()` on the raw masked text. It gets the same token-neutralised check.

### Limits (all constants in `local-service/file_protect.py`)

- `MAX_FILE_BYTES` 5 MB for everything, because the masked file travels base64 inside one
  JSON answer.
- `MAX_TEXT_BYTES` 100 KB for text files, because `detect()` runs the NER models on
  400-character windows. Raise it after measuring.
- `OCR_PAGE_CAP` 5 pages for a scanned PDF: a browser upload cannot wait for thirty pages
  of OCR. Bigger scans get "mask it in the app and upload the masked copy".
- The upload waits for the masking. Text and spreadsheets take well under a second; a scan
  takes seconds per page.
- How long each side waits (v5.4). The page waits 25 s for a typed message and 150 s for a
  file; the service worker stops itself at 20 s for a message, 90 s for a text or spreadsheet
  file and 140 s for a picture or a PDF. These are stops for a service that has stopped
  answering, not budgets for the work. Up to v5.3 the page waited 4 s for everything, which
  blocked a 27 KB webp card that needed 4.7 s.

### A PDF with a text layer and an embedded picture

The text path rebuilds the text layer and nothing else, so a value printed inside a picture on
the page (a scanned card, a stamped form, a screenshot pasted into the document) used to leave
in the clear while the text beside it was tokenised. It no longer does: `_protect_pdf_images`
walks the pictures on every page and puts each one through the same engine an uploaded picture
goes through, with the same vault, so a value found in a picture gets a token exactly like one
found in the text and restores from the same map.

What that costs, and what it leaves alone:

- A picture smaller than 64x64 px (4096 px) is never opened. Measured on a rendered ID stamp:
  the text is still read down to 110x39 px, and below that nothing legible survives, so anything
  smaller is a rule, an icon or a bullet.
- A picture the OCR finds nothing in keeps its bytes: no re-encode, no replacement. A page with
  a logo in it comes out with the logo byte-identical.
- The same picture on several pages is checked once, by xref.
- A page with a usable text layer is never rasterised: the text stays text, and the 5-page OCR
  cap does not apply.
- Up to 20 pictures are checked per upload. Past that the file is refused with a plain reason
  rather than sent with pictures nobody looked at.
- A picture that cannot be protected (no Tesseract, an unreadable stream, a replace that fails)
  refuses the whole file. A clean text layer says nothing about the pictures.

Measured on the fixture (`sample-mixed.pdf`, 18 397 B: a text layer, a 300x380 photo and a
420x150 "Employee ID copy" stamp): 2.6 s, about 13.9 KB out, 3 detections, 3 tokens, the stamp's
national ID blacked out and its phone replaced with the same `[[PHONE_...]]` the text layer
uses. The output size moves a few bytes between service restarts because the token's hex comes
from a key made at startup.

The token count on this fixture is 3 or 4, and both are right: 3 with the NER models off
(address, national ID, phone), 4 with them installed (the Latin name in the text layer joins
them). A picture never mints a second token for a value the text layer already has: with the
same phone in the text and on the stamp the map holds one `[[PHONE_...]]`, and with a different
phone on the stamp it holds two. Verified by building both fixtures. The photo picks up a few small black marks over ink the OCR could not read, which is the
engine's own fail-safe and the same treatment an uploaded photo gets. A text-only PDF is
unaffected: `sample-report.pdf` still takes 0.01 s and comes out as before.

### Pictures arrive as WebP, and go back as WebP

ChatGPT re-encodes an uploaded picture before the PUT the extension intercepts. The card went
in as a 51 241-byte PNG and arrived at the intercept as `blob(image/webp, 27388 bytes)`, which
the service used to refuse. It no longer does.

- WebP takes the same OCR path as PNG and JPEG, and the masked picture goes back as WebP.
  Staying in WebP keeps the bytes and the type the page already declared in agreement: the PUT's
  Content-Type comes from the blob, and `claim_and_finish` and the attachment metadata carry
  `image/webp` from the page, so nothing outside the service has to change. Handing back a PNG
  labelled WebP, or a PNG with the type rewritten in three places, is a mismatch waiting to
  happen.
- The output is WebP of **exactly the same byte length** as the original. The image upload
  flow is `POST /backend-api/files` (which declares `file_size`) -> `PUT` -> `POST
  /backend-api/files/process_upload_stream`, and unlike the PDF flow it has no
  `claim_and_finish` afterwards to restate the size. A masked picture of a different length
  leaves that declaration wrong and the upload fails with the page's "Unknown error occurred".
  So the encoder keeps the length: lossless when it fits that budget, otherwise the highest
  quality that does, then a RIFF `JUNK` chunk pads to the exact length. Her card: 27 414 bytes
  in, 27 414 out, quality 90 lossy. The drawn tokens read back the same as from a lossless
  encode, so the budget costs nothing in legibility.
- The extension refuses an image whose masked length did change, with a plain sentence, instead
  of letting the server fail it. That only fires for a PNG or JPEG, which the page does not send
  today; WebP always comes back the same length.
- The two upload endpoints' responses are logged as `DEBUG upload <path> <status> ... chars`,
  with the body when the call failed, because the page otherwise reports a failure only as
  "Unknown error occurred".
- An animated WebP is refused in 0.05 s: "this is an animated picture (3 frames) and the
  extension masks one frame at a time". The frame count is read from the container's `ANMF`
  chunks, not from Pillow, because a Pillow built without the animation plugin opens an
  animated WebP as a single picture and would have masked frame one and dropped the rest.
- If the machine's Pillow cannot decode or encode WebP, the refusal is one sentence asking for
  `py -m pip install -U pillow`, never a stack trace. Check it before an upload with
  `py -c "from PIL import features; print(features.check('webp'))"`; True is what you want.

Measured on a card-sized WebP: 2.2 to 2.5 s, 27 414 -> 27 414 bytes, kind `image`, `mime_type`
`image/webp`, 4 detections, 3 tokens. Console:
`service: masked upload 27414 -> 27414 bytes (image), 3 token(s) known`.

Still unknown from this side: whether the page converts *every* picture or only some. One
console line from a small JPEG upload answers it, because the PUT logs `blob(image/...)` with
the type it really sends. The service accepts either.

### What is verified, and what is not

Verified in Chrome against the real service on Windows, with a test account and fake data: a
typed message masks, sends and restores; an uploaded `.txt`, `.csv`, `.xlsx` and a PDF with a
text layer, including the pictures inside that PDF, mask, upload and restore. The extension's
50 self-test cases and the service's 38 pytest cases pass.

Pending a live check on the next build (v5.6). Built and covered by tests, never yet run from
a browser:

- A standalone picture upload, end to end. If one fails, the `DEBUG upload` lines carry the
  server's status and error text.
- A scan-only PDF, which takes the OCR path.

Not covered by anything yet:

- Whether the page ever fetches the uploaded file back to render a preview. If it does,
  that response needs the same rewrite as the stored conversation.
- Whether a rasterized (image-only) PDF is still readable by the model.

### What the picture path is covered by, without a live upload

The service side is exercised directly, not only through the extension:

- A WebP comes back WebP of exactly the same byte length, RIFF size field correct, pixel
  dimensions unchanged. Measured at 15 258, 25 094, 4 144, 15 972 and 4 020 bytes in, each
  identical out, including the case where lossless does not fit the budget and the encoder
  falls back to lossy and pads.
- BMP and TIFF keep their length too: 725 454 and 725 540 bytes in, identical out.
- A PNG or a JPEG comes back re-encoded at a different length, and the extension refuses it
  with a plain sentence instead of letting the server fail it. The page sends WebP, so this is
  a guard, not a path in use.
- The bytes survive the wire format the extension uses: through the multipart endpoint and
  base64, 14 300 bytes in, 14 300 out, kind `image`, mime `image/webp`.
- No original value is readable in the masked bytes: OCR over the padded output finds none of
  the values in the token map, checked on lossless, quality 80 and PNG.
- Refusals stay refusals: animated WebP (2 frames) in 0.0 s, GIF, a 1x1 picture (no readable
  text), and 11 MB (over the 5 MB limit).
- Timing: 2.1 to 2.9 s for a card-sized picture, 3.7 s for a small one, and up to 19 s for an
  800x800 picture with no text in it, which is then refused as unverifiable.

### Things that will bite

- The token map lives in `chrome.storage.session` and dies when Chrome closes. A stored
  conversation reopened later shows tokens, and a reply that quotes a file shows tokens
  too. The file on OpenAI's side stays masked, which is the safe direction.
- A file kept in the library (`store_in_library`) stays masked permanently.
- The same image uploaded twice in one session gets new numbers from the OCR vault, which
  is why the service keeps one vault per process and `background.js` refuses to store two
  values under one token.
