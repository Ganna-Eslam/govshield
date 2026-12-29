# Run GovShield from source on Linux

For a developer who wants to build and run GovShield himself. **Use fake data only.** This was written for
Debian/Ubuntu and has not been run on every distribution. The Windows installer (`windows-pilot/`) is
separate and is not used here. For what GovShield does and does not protect, read `docs/THREAT_MODEL.md`.

GovShield has two parts that run on the same computer:

1. the **local service** (a Python server on `127.0.0.1:8000`) that finds and masks private values;
2. the **Chrome extension** (`browser-extension/chrome`) that masks messages and uploads before they leave the page,
   and the extension's **agent page** for questions about tables.

## What you need

- Linux with Chrome or Chromium
- Python 3.10 to 3.12, with `venv`
- Git
- Tesseract with Arabic (only for pictures and scanned PDFs)
- Your own AI key, only for the table agent (Groq `gsk_...` or Anthropic). Nothing else needs a key.

## 1. Get the code

```bash
git clone https://github.com/Ganna-Eslam/govshield.git
cd govshield
python3 -m venv .venv
source .venv/bin/activate
```

## 2. Python packages

```bash
pip install -r requirements.txt
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-ner.txt
pip install gliner==0.2.30 sentencepiece protobuf lxml
```

## 3. Models (once, needs the internet)

All the models are public, so no Hugging Face account or token is needed.

```bash
python scripts/model_tools.py download
python tools/download_gliner.py
python scripts/model_tools.py check
```

`check` prints `ok` for every model and works offline. After this the service never downloads anything. If a model is
missing, GovShield refuses messages instead of guessing.

## 4. Tesseract (pictures and scanned PDFs)

```bash
sudo apt install tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng
tesseract --list-langs
```

You want `ara` and `eng` in the list. Skip this step if you only use text, CSV and Excel.

## 5. Start the service

In the repo folder, with the virtual environment active:

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 GOVSHIELD_OFFLINE=1
export GOVSHIELD_GLINER_MODEL=GannaEslam38/govshield-gliner-pii
export GOVSHIELD_OCR_LANGS=ara+eng
# optional, only for the table agent (or paste the key later on the agent page)
export GOVSHIELD_LLM_API_KEY=your-own-key
python -m uvicorn main:app --app-dir local-service --host 127.0.0.1 --port 8000
```

Wait for `GOVSHIELD models ready` and leave the window open. The service prints a line `GOVSHIELD token: ...` at start-up.
Copy that token (do not share it). Check `http://127.0.0.1:8000/api/v1/health`: it should show `"status":"ok"`.

## 6. Load the extension in Chrome

1. Use a separate Chrome profile.
2. Open `chrome://extensions`, turn on **Developer mode**.
3. **Load unpacked**, choose the folder `browser-extension/chrome`.
4. Open the extension's **Options** and paste the token from step 5.

## 7. Try it

- Open `https://chatgpt.com` (or Claude / Gemini) with a test account, press F5, and send a message with fake data,
  for example *my phone is 01012345678*. The provider receives a token such as `[[PHONE_...]]`; the reply you read has the
  original value back.
- To ask questions about a table, open the extension's agent page and upload a CSV or Excel file with fake data. Only column
  aliases, kinds and your question (already masked) go to the AI model; the rows never leave the computer.

## Run the tests

```bash
pip install pytest httpx
python -m pytest tests -q
```

## Problems

| What you see | What to do |
| --- | --- |
| `MISSING ... (...)` from `check` | a model was not downloaded: run step 3 again (it needs the internet once) |
| every send is refused with a reason | the engine could not mask it safely; fake data and a working model/Tesseract usually fix it |
| red banner: could not reach the local service | the service is not running, or the token in the extension Options is wrong |
| pictures are refused | Tesseract or its Arabic data is missing (step 4) |
| the table agent says it is not set up | no AI key: set `GOVSHIELD_LLM_API_KEY` or paste it on the agent page |

## Update

```bash
git pull
```

Stop the service (`Ctrl+C`) and start it again, then reload the extension in `chrome://extensions`.
