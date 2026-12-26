# Install and use GovShield

This is a **test build** for Chrome on a computer (Windows commands below). Use a **test
account and fake data** only. Read `docs/THREAT_MODEL.md` for what it does not protect.

GovShield has two parts that must both be running on the same computer:

1. the **local service** (a small Python server on `127.0.0.1:8000`), which finds and masks
   the private values;
2. the **Chrome extension**, which masks a message or an upload before it leaves the page and
   restores the reply.

Right now it works on **ChatGPT** (`chatgpt.com`) only.

## What you need

- Windows 10 or 11
- Google Chrome (Microsoft Edge also works with the same steps)
- Python 3.10 or newer, installed with the `py` launcher
- Git
- Tesseract 5 with Arabic (only for pictures and scanned PDFs)

Chrome on a phone cannot run extensions, so this does not work on a phone.

## Install

### 1. Get the code

```
git clone https://github.com/Ganna-Eslam/govshield.git
cd govshield
```

### 2. Python packages

```
py -m pip install -r requirements.txt
```

### 3. Name detection models (once, needs the internet)

```
py -m pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
py -m pip install -r requirements-ner.txt
py scripts\model_tools.py download
py scripts\model_tools.py check
```

`check` prints `ok` for each model and works offline. After this step the service never
downloads anything. If a model is missing, GovShield refuses messages instead of guessing.

### 4. Tesseract (pictures and scanned PDFs)

Install the Windows build from the UB Mannheim project (`github.com/UB-Mannheim/tesseract/wiki`)
and tick **Arabic** under *Additional language data*. Check it:

```
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

You want `ara` and `eng` in the list. Skip this step if you only need text, CSV and Excel.

### 5. Load the extension in Chrome

1. Use a **separate Chrome profile**.
2. Open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the folder `browser-extension\spike` inside the repo
   (the `spike` folder, not `browser-extension`).

## Run

### 1. Start the service

Open PowerShell in the repo folder. These last only for this window:

```
$env:GOVSHIELD_TOKEN = "dev-local-token"
$env:GOVSHIELD_TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:GOVSHIELD_OCR_LANGS = "ara+eng"
py -m uvicorn main:app --app-dir local-service --host 127.0.0.1 --port 8000
```

Wait until it prints `GOVSHIELD models ready`, and leave the window open. Close it with
`Ctrl+C`. If your Arabic language data is not in the Tesseract folder, also set
`$env:GOVSHIELD_TESSDATA` to the folder that holds `ara.traineddata`. To run without Tesseract,
leave the two `OCR` lines out.

Check it: open `http://127.0.0.1:8000/api/v1/health` in Chrome. You should see
`{"status":"ok"}`.

### 2. Use it on ChatGPT

1. Open `https://chatgpt.com` with a test account. If the page was already open when you loaded
   the extension, press F5.
2. Type a message with fake data, for example *my phone is 01012345678*, and send it. The
   provider receives a token such as `[[PHONE_...]]`; the reply you read has the original value
   back.
3. To upload a file, use the **+** button as usual: text, CSV, Excel, PDF, PNG, JPEG or WebP,
   up to 5 MB. The file is masked before it is sent.

What happens to each value (what is removed for good, what comes back) is the table in
`README.md`. In short: names, phones, national IDs, emails and dates of birth come back in the
reply; a card number, CVV and expiry never do; a plain password is removed and the message
still goes; a private key stops the message.

If something cannot be masked safely, nothing is sent and the page shows a reason. That is the
design.

## Update

```
git pull
```

Stop the service (`Ctrl+C`) and start it again. Then click the reload arrow on the GovShield card
in `chrome://extensions` and press F5 on the ChatGPT tab.

## Remove

Remove the extension from `chrome://extensions`, close the service window, and delete the repo
folder. The service keeps its token map in memory only, so nothing is left on disk.

## Before anyone else uses it

- The shared token `dev-local-token` is a placeholder from the repository. For another person,
  leave `GOVSHIELD_TOKEN` unset: the service prints a random `GOVSHIELD token: ...` at startup;
  paste it into the `SERVICE_TOKEN` line near the top of `browser-extension\spike\background.js`,
  then reload the extension. Never commit a real token.
- It runs from an unpacked folder, not from the Chrome Web Store.

## Problems

| What you see | What to do |
| --- | --- |
| red banner: could not reach the local service | the service is not running, or the token in `background.js` does not match `GOVSHIELD_TOKEN` |
| the page keeps working after you reloaded the extension | press F5 on the page; the extension only injects on page load |
| every send is refused with a reason | the engine could not mask it safely; read the reason, fake data usually fixes a model or Tesseract problem |
| `py` is not recognised | reinstall Python with the `py` launcher ticked |
| first message is slow | the models load at startup; wait for `GOVSHIELD models ready` before the first send |

More detail (every environment variable, the console lines to look for, known limits) is in
`README.md`.
