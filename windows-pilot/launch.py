"""Windows pilot entry point; the repository's service and privacy engine are unchanged."""
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import traceback
import urllib.request
from pathlib import Path

HOST = '127.0.0.1'
PORT = 8000
HEALTH = f'http://{HOST}:{PORT}/api/v1/health'


def local_token(home):
    home.mkdir(parents=True, exist_ok=True)
    path = home / 'token.txt'
    if not path.exists():
        try:
            with path.open('x', encoding='ascii') as f:
                f.write(secrets.token_urlsafe(32) + '\n')
        except FileExistsError:
            pass
    token = path.read_text(encoding='ascii').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise RuntimeError('The token file is invalid. Close GovShield, rename token.txt in '
                           '%LOCALAPPDATA%\\GovShield, restart and save the new token in Chrome.')
    return token


def import_bundled_llm(exe_dir, home):
    """A build made for one person can carry the AI key (llm.env next to GovShield.exe). Copy it to the
    data folder the first time; never overwrite what the person set up there."""
    src, dst = exe_dir / 'llm.env', home / 'llm.env'
    try:
        if src.is_file() and not dst.exists():
            home.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    except OSError:
        pass                                  # the agent then asks for a key on its own page


def show_token(token):
    print('\n' + '=' * 65, flush=True)
    print(f'   GOVSHIELD TOKEN   (paste only into GovShield Extension options)\n\n   {token}\n')
    print('=' * 65, flush=True)
    try:
        clip = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'clip.exe'
        subprocess.run([str(clip)], input=token.encode('ascii'), check=True, timeout=5)
        print('Token copied. Paste it with Ctrl+V. Do not share or screenshot it.', flush=True)
    except (OSError, subprocess.SubprocessError):
        print('Clipboard unavailable. Select the token above and copy it yourself.', flush=True)


def configure_ocr(package_dir):
    # Keep the portable executable and all its DLLs outside _internal so it
    # uses its own Win32 DLL directory, not the frozen app's dependencies.
    import ctypes
    set_directory = ctypes.windll.kernel32.SetDllDirectoryW
    set_directory.argtypes = [ctypes.c_wchar_p]
    set_directory.restype = ctypes.c_int
    set_directory(None)
    from ocr_engine import ocr_ready

    original = {k: os.environ.get(k) for k in ('GOVSHIELD_TESSERACT_CMD', 'GOVSHIELD_TESSDATA', 'TESSDATA_PREFIX')}
    bundled = package_dir / 'Tesseract-OCR/tesseract.exe'
    if bundled.is_file():
        os.environ['GOVSHIELD_TESSERACT_CMD'] = str(bundled)
        os.environ['GOVSHIELD_TESSDATA'] = str(bundled.parent / 'tessdata')
        ok, reason = ocr_ready()
        if ok:
            print('OCR READY (bundled): Arabic + English.', flush=True)
            return
        print(f'Bundled OCR unavailable: {reason}. Checking an existing installation.', flush=True)
        for key, value in original.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = original['GOVSHIELD_TESSERACT_CMD'] or 'tesseract'

    candidates = [Path(p) / 'Tesseract-OCR' / 'tesseract.exe'
                  for var in ('ProgramW6432', 'ProgramFiles', 'LOCALAPPDATA')
                  if (p := os.environ.get(var))]
    if (on_path := shutil.which('tesseract.exe')):
        candidates.append(Path(on_path))
    if not os.environ.get('GOVSHIELD_TESSERACT_CMD'):
        for executable in candidates:
            if executable.is_file():
                os.environ['GOVSHIELD_TESSERACT_CMD'] = str(executable)
                langs = executable.parent / 'tessdata'
                if langs.is_dir():
                    os.environ.setdefault('GOVSHIELD_TESSDATA', str(langs))
                break
    ok, reason = ocr_ready()
    print('OCR READY (installed): Arabic + English.' if ok else
          f'OCR not ready: {reason}. Text/CSV/Excel setup can continue.', flush=True)


def report_ready(server, stop):
    while not stop.wait(0.25):
        if server.started:
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(HEALTH, timeout=3) as response:
                    if json.load(response) != {'status': 'ok'}:
                        raise RuntimeError('unexpected health result')
            except (OSError, ValueError, RuntimeError):
                print('NOT READY: the local health check did not answer as expected.', flush=True)
            else:
                print(f'READY: {HEALTH} (status: ok)\nKeep this window open. Ctrl+C stops GovShield.',
                      flush=True)
            return


CODE_CHILD_FLAG = '--govshield-code-child'


def run_code_child(args):
    """Table agent: this exe doubles as the isolated Python process that runs the checked pandas code.
    Only the app's own _code_child.py, inside the app folder, is ever run; nothing else is imported here."""
    import runpy
    app_root = (Path(sys.executable).resolve().parent / 'app').resolve()
    runner = Path(args[0]).resolve() if len(args) == 4 else None
    if runner is None or runner.name != '_code_child.py' or app_root not in runner.parents or not runner.is_file():
        return 2
    sys.argv = [str(runner)] + list(args[1:])
    runpy.run_path(str(runner), run_name='__main__')
    return 0


def main():
    if not getattr(sys, 'frozen', False):
        raise RuntimeError('Run BUILD_WINDOWS.bat, then run GovShield.exe from the built folder.')
    base = Path(sys._MEIPASS)
    app_root = Path(sys.executable).resolve().parent / 'app'
    detection = app_root / 'privacy-engine/detection'
    lock = app_root / 'privacy-engine/models.lock.json'
    cache = base / 'govshield-models'
    if not all(p.is_file() for p in (app_root / 'local-service/main.py', lock,
                                     detection / 'names_extra.txt', detection / 'names_ambiguous.txt')) or not cache.is_dir():
        raise RuntimeError('The package is incomplete. Extract the whole GovShield ZIP again, not just GovShield.exe.')
    if json.loads(lock.read_text(encoding='utf-8')) != json.loads((base / 'govshield-data/models.lock.json').read_text(encoding='utf-8')):
        raise RuntimeError('The app requires different models. Ask for a full build, not an app-only update.')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(app_root / 'local-service'))
    variant = (base / 'govshield-data/variant.txt').read_text(encoding='ascii').strip()
    if variant not in ('pilot', 'full'):
        raise RuntimeError('Unknown Windows build variant.')
    token = local_token(Path(os.environ['LOCALAPPDATA']) / 'GovShield')
    import_bundled_llm(Path(sys.executable).resolve().parent, Path(os.environ['LOCALAPPDATA']) / 'GovShield')
    for key in ('GOVSHIELD_NER_MODEL', 'GOVSHIELD_NER_MODEL_EN'):
        os.environ.pop(key, None)
    os.environ['GOVSHIELD_GLINER_MODEL'] = 'GannaEslam38/govshield-gliner-pii'   # the bundled, pinned model
    os.environ.update(GOVSHIELD_TOKEN=token, HF_HUB_CACHE=str(cache), HF_HUB_OFFLINE='1',
                      TRANSFORMERS_OFFLINE='1', GOVSHIELD_OFFLINE='1',
                      HF_HUB_DISABLE_IMPLICIT_TOKEN='1',
                      GOVSHIELD_MODELS_LOCK=str(lock),
                      GOVSHIELD_NAMES_EXTRA=str(detection / 'names_extra.txt'),
                      GOVSHIELD_NAMES_AMBIGUOUS=str(detection / 'names_ambiguous.txt'))
    # Transformers gives the legacy cache alias precedence over HF_HUB_CACHE.
    for key in ('TRANSFORMERS_CACHE', 'PYTORCH_TRANSFORMERS_CACHE', 'PYTORCH_PRETRAINED_BERT_CACHE'):
        os.environ.pop(key, None)
    label = 'Pilot' if variant == 'pilot' else 'Full (local only, do not redistribute)'
    print(f'GovShield | {label}\nStarting the local service. Please wait for READY.', flush=True)
    if os.name == 'nt':
        show_token(token)
    if variant == 'pilot':
        os.environ['GOVSHIELD_OCR_LANGS'] = 'ara+eng'
    import uvicorn
    from main import SERVICE_POLICY, app
    # PDFs are handled by the repository's PyMuPDF-free path (pypdfium2, bundled): no gate here.
    from ner import _get_pipe, load_lock
    from pipeline import close_session, protect
    print('Loading the bundled name models offline...', flush=True)
    gliner_models = {'GannaEslam38/govshield-gliner-pii', 'microsoft/mdeberta-v3-base'}
    for name in load_lock():
        if name in gliner_models:
            continue                  # GLiNER loads itself on the warm-up request below
        _get_pipe(name)  # Check real model loading before the public health endpoint starts.
    r = protect('warm up: Ahmed Hassan, 01012345678 \u0623\u062d\u0645\u062f \u062d\u0633\u0646', policy=SERVICE_POLICY)
    if r.get('status') != 'protected' or '01012345678' in r.get('safe_text', ''):
        raise RuntimeError('The local synthetic masking check did not pass.')
    close_session(r['session_id'])
    if os.name == 'nt':
        configure_ocr(Path(sys.executable).resolve().parent)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, loop='asyncio',
                                           http='h11', ws='none', lifespan='on', access_log=False))
    stop = threading.Event()
    health = threading.Thread(target=report_ready, args=(server, stop), daemon=True)
    health.start()
    try:
        server.run()
    finally:
        stop.set()
        health.join(timeout=4)
    return 0 if server.started else 1


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == CODE_CHILD_FLAG:
        raise SystemExit(run_code_child(sys.argv[2:]))
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except SystemExit as exc:
        if exc.code:
            print('GovShield did not start. If port 8000 is in use, stop the old GovShield window first.',
                  flush=True)
        raise
    except Exception:
        traceback.print_exc()
        print('NOT READY: give the error to the pilot owner or IT. Do not share the token.', flush=True)
        raise SystemExit(1)
