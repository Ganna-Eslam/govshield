# GovShield

GovShield finds the private values in what you are about to send, replaces each one with a
token, and puts the original values back into the reply. It runs on your own machine: the
masking engine and the token map never leave it.

Install and use it step by step: [`INSTALL.md`](INSTALL.md). This file has the detail behind it.

Three parts:

| Part | What it is | Where |
| --- | --- | --- |
| Privacy engine | detection and masking (phone, national ID, address, names, cards, IBAN, and OCR for pictures) | `privacy-engine/` |
| Local service | a small FastAPI server on `127.0.0.1:8000` that the browser talks to | `local-service/` |
| Browser extension | masks a chat message and its uploads before they leave the page, and restores the reply | `browser-extension/spike/` |

What is protected and against whom: `docs/THREAT_MODEL.md`. What is in scope for this phase:
`docs/SCOPE.md`. What each file type gets in the Streamlit app tab: `docs/SUPPORTED_FORMATS.md`
(the extension's upload path follows the table below, which differs for a plain password: the
app tab refuses the file, the extension removes the password and sends the rest).

## Status

`main` has the ChatGPT path: a typed message is masked before it leaves the page and the reply
comes back restored, and uploads (`.txt`, `.csv`, `.xlsx`, a PDF with a text layer, pictures,
scanned PDFs through OCR) follow the same policy through the session API.

Verified in Chrome against the real service on Windows, with a test account and fake data:

- a typed message is masked before it leaves, the request payload holds tokens only, and the
  reply comes back with the original values restored;
- an uploaded `.txt`, `.csv` and `.xlsx`: name, phone, email, national ID and date of birth
  come back in the reply; card number, CVV and expiry stay hidden and are never put back; a
  plain password is removed and the file still goes through (in the CSV and XLSX the CVV,
  expiry and date of birth are columns of their own, found by their header);
- an uploaded PNG picture and a scanned PDF: name, phone and national ID come back; card
  number, CVV and expiry are covered with black boxes and do not come back.

Built and covered by tests, not yet run from a browser:

- a PDF with a text layer, and the pictures inside it;
- a JPEG picture (padded to the original byte length, like PNG).

Not covered by anything yet:

- whether the page ever fetches an uploaded file back to render a preview;
- whether a rasterized (image-only) PDF is still readable by the model;
- claude.ai: only ChatGPT is wired today; see `browser-extension/spike/README.md` for exactly
  which endpoints.

## What happens to each value

| Value | Typed text | Text, CSV, XLSX, text PDF | Picture, scanned PDF (OCR) |
| --- | --- | --- | --- |
| phone, national ID, name, email, address, IBAN, passport, URL, IP | token, put back in the reply | token, put back in the reply | token on a white box, put back in the reply (a value the OCR is not sure of becomes a black box) |
| date of birth | token, put back | token, put back | black box, not put back |
| card number, card CVV, card expiry | removed (`[[REDACTED_...]]`), never stored, never put back | removed, never stored, never put back | black box, never stored, never put back |
| password, API key, token | removed (`[[SECRET_REMOVED]]`), the message is sent without it | removed, the file is sent without it | black box |
| private key, AWS key | the whole message is refused | the file is refused | black box |

In a table (CSV, XLSX) a column is recognised by its header (name, phone, email, card, expiry,
CVV, date of birth, password, ...) and every cell is also read as text, so a bare CVV or date in
its own column is caught. A value in a column whose header is not recognised is only caught if
the text itself gives it away.

If the engine cannot be sure, it refuses instead of sending (fail-closed). OCR is best effort:
a value the OCR misreads and does not flag can stay visible in a picture.

## What you need

- Windows 10 or 11 (the commands below are PowerShell)
- Python 3.10 or newer, installed with the `py` launcher
- Google Chrome
- Tesseract 5, for pictures and scanned PDFs
- Git

## 1. Get the code

```
git clone https://github.com/Ganna-Eslam/govshield.git D:\govshield
cd D:\govshield
```

## 2. Python packages

```
py -m pip install -r requirements.txt
```

That covers the engine, the service and the tests, including `Pillow` and `PyMuPDF` for
pictures and PDFs.

Name detection (NER) is on by default. It uses two models, pinned to exact commits in
`privacy-engine/models.lock.json`, and it runs offline: nothing is fetched from the Hugging Face
Hub while the service runs. Install the libraries, then download the pinned models once (this
is the only step that needs the internet):

```
py -m pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
py -m pip install -r requirements-ner.txt
py scripts\model_tools.py download
py scripts\model_tools.py check
```

`check` works offline and prints `ok` for each model. If a pinned model is missing from the
local cache the engine does not fall back to anything: it fails closed and refuses messages
until the models are there, or until you turn NER off explicitly (step 4). Without NER, names
are found only from the built-in name lists.

## 3. Tesseract

Install the Windows build from the UB Mannheim project
(`github.com/UB-Mannheim/tesseract/wiki`) and **tick Arabic under Additional language data**
during setup. That puts `ara.traineddata` where Tesseract expects it.

Check it from PowerShell:

```
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

You want to see `ara` and `eng` in the list. If Arabic is missing, download
`ara.traineddata` from the `tessdata` project and put it in the folder that already holds
`eng.traineddata`.

If your language data lives somewhere other than the install folder, point
`GOVSHIELD_TESSDATA` at it in step 4.

## 4. Environment variables

These last for the PowerShell window you set them in, which is what you want for a test run.
Set them in the same window you start the service from.

```
$env:GOVSHIELD_TOKEN = "dev-local-token"
$env:GOVSHIELD_TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:GOVSHIELD_OCR_LANGS = "ara+eng"
```

Only if your tessdata folder is not the Tesseract install folder:

```
$env:GOVSHIELD_TESSDATA = "$env:USERPROFILE\tessdata"
```

To run without the NER models (names then rely on the name lists only):

```
$env:GOVSHIELD_NER_MODEL = "none"
$env:GOVSHIELD_NER_MODEL_EN = "none"
```

`GOVSHIELD_TOKEN` is a shared secret between the service and the extension. The value above
is the placeholder that ships in `browser-extension/spike/background.js`
(`SERVICE_TOKEN`), so the two match out of the box. If you leave `GOVSHIELD_TOKEN` unset,
the service makes a random one at startup and prints it as `GOVSHIELD token: ...`; paste
that into `SERVICE_TOKEN` instead. Never commit a real token.

## 5. Start the service

```
cd D:\govshield\local-service
py -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Leave that window open; it is the service. `Ctrl+C` stops it. The extension calls port 8000,
so if you change the port, change `SERVICE_URL` and `FILE_URL` at the top of
`browser-extension/spike/background.js` too.

## 6. Check that it answers

Open `http://127.0.0.1:8000/api/v1/health` in the browser. You should get
`{"status":"ok"}`.

Then the real check, which needs the token: open `http://127.0.0.1:8000/docs`, expand
`POST /api/v1/protect/text`, click **Try it out**, and use

```json
{"session_id": "smoke", "text": "my phone is 01012345678"}
```

with `x-govshield-token` set to your token. The answer's `safe_text` should read
`my phone is [[PHONE_....]]`.

If you would rather do it from the shell:

```
'{"session_id":"smoke","text":"my phone is 01012345678"}' | Set-Content body.json -Encoding utf8
curl.exe -s -X POST http://127.0.0.1:8000/api/v1/protect/text -H "content-type: application/json" -H "x-govshield-token: dev-local-token" --data-binary "@body.json"
```

## 7. Point the extension at your token

Open `browser-extension\spike\background.js` and check the `SERVICE_TOKEN` line near the top
(line 23). It must equal `GOVSHIELD_TOKEN`. The value in the repo is the placeholder
`dev-local-token`.

## 8. Load the extension

1. Use a **separate Chrome profile** and a **test account**. Not your real account.
2. Go to `chrome://extensions`, turn on **Developer mode** (top right).
3. **Load unpacked**, and pick `D:\govshield\browser-extension\spike`. Pick the `spike`
   folder, not `browser-extension`.
4. Open the extension's **service worker** console from its card if you want to see the
   relay's own errors.
5. Open a chat page. The content script only injects on page load, so after any edit to a
   file: click the reload arrow on the GovShield card **and** press F5 on the page.

The tab's own console (F12) is where the `[GovShield spike]` lines appear.

## 9. Try it

Fake data only. Type a message containing a phone number or a national ID and send it.

What a working send looks like in the console:

```
[GovShield spike] v5.5 loaded (mode=service, DEBUG=true)
[GovShield spike] fetch POST chatgpt.com/backend-api/f/conversation {"json":{...}}
[GovShield spike] service: masked 1 of 1 part(s), 2 token(s) in this request's map
[GovShield spike] response 200 text/event-stream; charset=utf-8
[GovShield spike] restore: response body wrapped, 2 token(s) in this request's map
```

The reply bubble shows your original values, not `[[PHONE_...]]`.

For an upload, the line to look for is

```
[GovShield spike] service: masked upload 27414 -> 27414 bytes (image), 3 token(s) known
```

The two numbers are the size before and after masking. For a picture they must be identical,
because the image upload declares its size before the bytes are sent.

Files that should be refused, with a plain reason rather than a stack trace: zip, docx, GIF,
password-protected or old-format Excel, an animated WebP, a file with a private key or a cloud
key, and anything whose bytes match nothing the engine knows.

## 10. Run the tests

Clear the token first. The tests set their own (`test-token`), so a `GOVSHIELD_TOKEN` in this
window overrides it and every call comes back 401:

```
Remove-Item Env:GOVSHIELD_TOKEN
cd D:\govshield
py -m pytest tests/test_service_file_endpoint.py -q
```

The whole suite is `py -m pytest tests -q` (406 passed on `main`). (Or run them in a fresh
PowerShell window, which has no token set.) Then open `browser-extension\spike\selftest.html` in
Chrome (double-click it, it runs from `file://`, no server): every case it lists must pass.
The number of cases changes as cases are added, so do not compare it with an old count.

## Known limits

- 5 MB per uploaded file; 100 KB for a text file, because the name models run on
  400-character windows.
- 5 pages of OCR per scanned PDF. Bigger scans are refused, not half-read.
- Arabic and Latin on the same line in a picture garble each other, and the file is refused.
  Put them on separate lines.
- The token map lives in the browser session. When Chrome closes it is gone: a stored
  conversation reopened later shows tokens, and the file on the AI side stays masked. That is
  the safe direction, but it is not a restore.
- The masking engine and the map are in memory in the service process. Restarting the
  service invalidates the tokens it minted.
- A picture goes back in the format it arrived in (WebP, PNG or JPEG) and with exactly the same
  byte length, because the upload declares its size before the bytes are sent: a WebP is
  padded with a JUNK chunk, a PNG with a private chunk, a JPEG with comment segments. An
  animated WebP is refused, and so is a masked picture that came out larger than the original.

## Troubleshooting

| What you see | What it means |
| --- | --- |
| red banner: could not reach the local service | the service is not running, or not on port 8000, or `GOVSHIELD_TOKEN` and `SERVICE_TOKEN` differ |
| the service prints `GOVSHIELD token: ...` at startup | you did not set `GOVSHIELD_TOKEN`; paste that value into `SERVICE_TOKEN` |
| 401 in the service window | token mismatch, same as above |
| "the GovShield extension was reloaded while this page stayed open" | press F5; the content script only injects on page load |
| picture upload fails with "Unknown error occurred" | look for the `DEBUG upload` lines in the tab console: they carry the server's status and error text |
| a picture is refused asking for Pillow | `py -m pip install -U pillow`, then check `py -c "from PIL import features; print(features.check('webp'))"` prints `True` |
| every send is refused with a reason | that is the design: a file or message the engine cannot mask is not sent |
| `py` is not recognised | reinstall Python with the `py` launcher ticked |
| tests fail with `401 Unauthorized` | `GOVSHIELD_TOKEN` is set in that window and the tests use their own token: `Remove-Item Env:GOVSHIELD_TOKEN` and run them again |

## Layout

```
privacy-engine/      detection, masking, file and OCR protection (the engine)
local-service/       FastAPI service: /api/v1/protect/text, /protect/file, /restore/response
browser-extension/
  spike/             the working ChatGPT extension: manifest, content script, bridge, worker
  adapters/          where per-site adapters will live
tests/               pytest suite
docs/                threat model, scope, supported formats, OCR notes
```

## Safety

Test with fake data and a test account. The service listens on loopback only and is meant to
stay that way. The token map holds the original values, so treat the service process as
sensitive: the map is kept in memory only. While a file is being masked, its bytes sit in a
temporary folder that is deleted as soon as that step ends; the masked copy and the map are
never saved.
