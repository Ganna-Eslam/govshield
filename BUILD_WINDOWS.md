# GovShield Windows pilot build

This is the source overlay, not the Windows executable. Extract it **into the repo root**, next to `README.md`, so the paths in the ZIP line up with the repo. The repo this targets is the port-8000 ChatGPT build with the working `browser-extension\spike`, not the older port-8765 build. Back up any local edits to `spike\background.js` and `spike\manifest.json` before replacing those two files.

## Choose the build

- `BUILD_WINDOWS.bat` is the default **Pilot**. It does not include PyMuPDF or support PDF uploads. A PDF is refused with a clear message; it is not sent by the covered upload path. Test and clear your team's distribution terms before sharing.
- `BUILD_WINDOWS.bat full` builds the **Full Local Only** version. It includes PyMuPDF and the original PDF handling. Do not send this ZIP or executable to business testers. PyMuPDF is [AGPLv3 or commercially licensed](https://pymupdf.io/licensing); the source overlay does not grant rights to redistribute the full build. Its output is `.govshield-pilot-dist\GovShield-Full-Local\GovShield.exe` and `GovShield-Windows-Full-Local-Only.zip` in the same dist folder. The two builds use the same port and token on a given Windows user account, so run one at a time. The full build also needs Tesseract to test scanned PDFs.

## Build on Hend's machine only

Use official **Python 3.12 x64** alongside your current Python; there is no need to uninstall your current version. `py -3.12 -V` must print `Python 3.12.x`. The recipient does not install Python. On a Windows 10/11 x64 machine, open **cmd** and run:

```bat
cd /d "D:\Down\GOVSHIELD\govshield"
py -3.12 -V
BUILD_WINDOWS.bat
```

The batch creates its own `.govshield-build\venv`, installs a pinned CPU-only PyTorch wheel (no CUDA), downloads only the working files for the two pinned NER models, and builds a PyInstaller **onedir**. It does not need the repo's Streamlit UI or packages from your current Python. It needs internet access to PyPI, the PyTorch wheel index and Hugging Face and its download CDN. The model downloads say `ok` once per pinned model, and the build ends with `BUILD COMPLETE` and prints the measured folder and ZIP sizes. If a step fails, don't send the output of an older run. For an existing broken build environment, rename `.govshield-build` and run again. Plan for 6 GB of free space while building.

- **Executable:** `.govshield-pilot-dist\GovShield\GovShield.exe`. Keep it alongside `_internal`, `app`, `ChromeExtension`, and `RUN_GOVSHIELD.bat`.
- **File to send after testing:** `.govshield-pilot-dist\GovShield-Windows-Pilot.zip`. It has `GovShield.exe`, the dependencies, models, the unpacked extension and the guide. The extension folder can also be sent separately, but it **cannot** work without the app. No Chrome Web Store account or fee.
- **Size:** both model weights are ~870 MB alone. Expect roughly **1.3–1.8 GB extracted**, and **around 1 GB zipped**, until the Windows build prints the real sizes. The recipients need disk space for both the ZIP and the unpacked folder, but no model download or internet for local startup. They need internet for ChatGPT itself. First launch scans and loads the models into RAM; expect tens of seconds, potentially a few minutes on older machines or under endpoint antivirus. Leave the window open and wait for `READY`. It loads the models on later app starts too, without a download.
- **Images:** the default Pilot includes a portable Windows Tesseract 5 x64 and Arabic/English data, copied from the build PC's installed UB Mannheim copy. Only the build PC needs an installation. If either language is missing there, the build downloads and checks the pinned upstream language file; pilot start does not download anything. The build must print `OCR READY (bundled)` before it creates the ZIP. The launcher tries the bundled copy first and an installed copy only as a fallback. The optional Full Local Only build uses the existing installation, including for scanned PDFs. The engine's Apache-2.0 text and supplied install notices travel in `Tesseract-OCR`; confirm that the exact UB Mannheim DLLs' separate notices and source obligations are covered before sending outside the project team. The build prints the exact OCR footprint; it depends on the installed version and data.
- **Managed laptops:** Chrome policy can disable Developer mode or unpacked extensions. SmartScreen, AppLocker/WDAC, endpoint security or download policy may block an unsigned app/ZIP or its DLLs. Contact IT for approval; do not bypass controls. Port 8000 must be free; the app listens only on `127.0.0.1`. The Microsoft Visual C++ x64 runtime may need IT installation if Windows reports a missing runtime DLL.

## Windows smoke test before sharing

1. Stop the existing `py -m uvicorn ...` service in its cmd window (`Ctrl+C`). Extract the *generated pilot ZIP* into a different folder. Start `RUN_GOVSHIELD.bat`. Expect `GOVSHIELD TOKEN`, the clipboard confirmation or manual copy prompt, `GOVSHIELD models ready`, and `READY: ... (status: ok)`. An unsigned executable warning or DLL error is **not** a pass. Close and reopen; the token should be the same. Never send a token or screenshot of the console with the token visible.
2. Back in cmd in the source repo, run `curl.exe --noproxy "*" http://127.0.0.1:8000/api/v1/health`, then `.govshield-build\venv\Scripts\python.exe windows-pilot\prepare.py smoke .` as the same Windows user. The health endpoint must return `{"status":"ok"}`; the smoke command must say `PASS` for wrong-token rejection, text, TXT upload, and the PDF gate without printing the token. For Full Local Only, add `--full` to this smoke command and test a synthetic PDF separately.
3. Follow `INSTALL_FOR_USERS.html` in the build using a new Chrome profile and a test ChatGPT account. Set a deliberately wrong fake token of at least 16 letters once, refresh ChatGPT, and confirm that a synthetic message is blocked. Save the actual local token, refresh and retry. On the recognized send path, the Chrome tab's F12 Console should show `[GovShield spike] service: masked ...` with a nonzero token count. Inspect the corresponding outbound chat payload in Network with **fake data only**: it should contain `[[PHONE_...]]` and not the fake number. The reply can show the number because the extension restores it locally. Test a fake TXT upload as well; if OCR is in your demo, test a synthetic image with separate Arabic/English lines after checking `OCR READY (bundled)`
4. Repeat the launch and browser steps on a clean Windows x64 laptop with no Python, no Tesseract installation, and no Hugging Face cache, preferably one with the same IT policies as the recipients. If you are not testing ChatGPT, the app itself should reach `READY` and report `OCR READY (bundled): Arabic + English.` with internet disconnected. From the extracted `GovShield` folder the check `"Tesseract-OCR\tesseract.exe" --list-langs --tessdata-dir "%CD%\Tesseract-OCR\tessdata"` should list `ara` and `eng`. Do not share with recipients until these checks pass; this is a pilot with fake data only, not a production or compliance guarantee. The extension still covers only the repo's wired ChatGPT request paths; it does not protect arbitrary sites or every ChatGPT feature.

## Update the app without rebuilding

For a code or data change inside `local-service` or `privacy-engine` that uses the **same bundled dependencies, model revisions and launcher interfaces**, stop the running app, prepare a small ZIP in the source repo, and test it against the existing Windows package:

```bat
cd /d "D:\Down\GOVSHIELD\govshield"
.govshield-build\venv\Scripts\python.exe windows-pilot\prepare.py app-update .govshield-pilot-dist
```

It prints `GovShield-App-Update.zip` (tens of KB in this repo). In the installed pilot, rename the old `app` folder to `app-backup`, then extract the new `app` next to `GovShield.exe`. Do not merge the folders. Restart, check `READY` and run the smoke test again. Roll back by stopping the app and putting the old `app` back. Updates contain executable source code; accept them from the project owner through the agreed private or IT-approved route only. The client still needs no Python installation. A change to native or Python dependencies, Torch, pinned models, the launcher or packaging flags needs a new full size package. An extension-only update requires replacing `ChromeExtension`, reloading its card and refreshing the chat tab, not a new executable. Keep the same extension folder path if you intend to keep its Chrome settings. The pilot's PDF gate is in the launcher, outside `app`.

## Files in this overlay

Added: `BUILD_WINDOWS.bat`, `BUILD_WINDOWS.md`, `INSTALL_FOR_USERS.md`, `windows-pilot/GovShield.spec`, `windows-pilot/requirements-build.txt`, `windows-pilot/launch.py`, `windows-pilot/prepare.py`, `windows-pilot/portable_ocr.py`, `windows-pilot/TESSERACT-LICENSE.txt`, `windows-pilot/RUN_GOVSHIELD.bat`, `windows-pilot/INSTALL_FOR_USERS.html`, `windows-pilot/variants/pilot/variant.txt`, `windows-pilot/variants/full/variant.txt`, `browser-extension/spike/options.html`, `browser-extension/spike/options.js`.

Changed: `browser-extension/spike/manifest.json` (register options) and `browser-extension/spike/background.js` (read the saved token on each request; developer fallback in the source only). The build strips the fallback from the pilot folder and labels the distributed extension `GovShield Pilot`. Detection, upload masking, policy and vault files are unchanged. The per-user token is generated under `%LOCALAPPDATA%\GovShield\token.txt` at runtime; it is not in the ZIP. Keep it private.
