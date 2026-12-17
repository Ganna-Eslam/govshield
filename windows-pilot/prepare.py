"""Build-only: fetch the pinned model files and stage the distributable pilot."""
import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Source: the exact model revisions from the repository's models.lock.json.
MODELS = (
    ('CAMeL-Lab/bert-base-arabic-camelbert-da-ner', '36e7d767d339b7ed97e8861245db2aef8cb4aa03',
     'pytorch_model.bin', ()),
    ('dslim/bert-base-NER', 'd1a3e8f13f8c3566299d95fcfc9a8d2382a9affc',
     'model.safetensors', ('added_tokens.json',)),
)
COMMON = ('config.json', 'vocab.txt', 'tokenizer_config.json', 'special_tokens_map.json', 'README.md')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() if sys.version_info >= (3, 11) else _digest(f)


def _digest(f):
    h = hashlib.sha256()
    for block in iter(lambda: f.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def stage_models(build):
    from huggingface_hub import HfApi, hf_hub_download

    lock = json.loads((ROOT / 'privacy-engine/models.lock.json').read_text(encoding='utf-8'))['models']
    if lock != {repo: revision for repo, revision, _, _ in MODELS}:
        raise SystemExit('The model lock changed. Review the pilot build file selection first.')
    stamp = build / 'model-files.json'
    cache = build / 'models'
    api = HfApi(endpoint='https://huggingface.co', token=False)
    manifest = {}
    if stamp.is_file():
        existing = json.loads(stamp.read_text(encoding='utf-8'))
        expected = {f"models--{repo.replace('/', '--')}/snapshots/{rev}/{name}"
                    for repo, rev, weights, other in MODELS for name in (*COMMON, *other, weights)}
        if set(existing) == expected and all((cache / key).is_file() and digest(cache / key) == sha
                                            for key, sha in existing.items()):
            print('Both pinned model snapshots already staged and verified.', flush=True)
            return
    if cache.exists():
        shutil.rmtree(cache)
    for repo, revision, weights, other in MODELS:
        upstream = {item.path: item for item in api.list_repo_tree(repo, revision=revision)
                    if hasattr(item, 'blob_id')}
        dest = Path('models--' + repo.replace('/', '--')) / 'snapshots' / revision
        (cache / dest).mkdir(parents=True, exist_ok=True)
        for filename in (*COMMON, *other, weights):
            item = upstream[filename]
            source = Path(hf_hub_download(repo, filename, revision=revision, token=False,
                                         endpoint='https://huggingface.co',
                                         cache_dir=build / 'hub-downloads'))
            target = cache / dest / filename
            shutil.copyfile(source, target)
            if target.stat().st_size != item.size:
                raise SystemExit(f'File length mismatch for {repo}/{filename}.')
            sha = digest(target)
            if item.lfs and sha != item.lfs.sha256:
                raise SystemExit(f'Model hash mismatch for {repo}/{filename}.')
            manifest[(dest / filename).as_posix()] = sha
        print(f'ok  {repo} @ {revision}', flush=True)
    stamp.write_text(json.dumps(manifest, indent=2), encoding='utf-8')


def stage_app(destination):
    app = destination / 'app'
    if app.exists():
        raise SystemExit('An app folder already exists in the output. Build or stage in a fresh folder.')
    (app / 'local-service').mkdir(parents=True)
    for name in ('main.py', 'file_protect.py'):
        shutil.copyfile(ROOT / 'local-service' / name, app / 'local-service' / name)
    shutil.copytree(ROOT / 'privacy-engine', app / 'privacy-engine',
                    ignore=lambda _, names: [name for name in names if name.startswith('.')
                                             or name == '__pycache__'
                                             or Path(name).suffix not in ('', '.py', '.json', '.txt')])


def archive_files(archive, folder, archive_root):
    incomplete = archive.with_suffix('.zip.tmp')
    with zipfile.ZipFile(incomplete, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for p in sorted(folder.rglob('*')):
            if p.is_file():
                z.write(p, p.relative_to(archive_root))
    incomplete.replace(archive)


def app_update(dist):
    import tempfile

    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / 'GovShield-App-Update.zip'
    with tempfile.TemporaryDirectory(prefix='govshield-app-') as folder:
        stage = Path(folder)
        stage_app(stage)
        archive_files(archive, stage / 'app', stage)
    print(f'App-only update: {archive} ({archive.stat().st_size:,} bytes)')


def stage_release(dist, full=False):
    pilot = dist / ('GovShield-Full-Local' if full else 'GovShield')
    exe = pilot / 'GovShield.exe'
    if not exe.is_file():
        raise SystemExit('GovShield.exe not found; the Windows build did not complete.')
    with exe.open('rb') as stream:
        if stream.read(2) != b'MZ':
            raise SystemExit('GovShield.exe is not a Windows executable.')
    included = any(p for p in (pilot / '_internal').glob('*')
                   if p.name.lower().startswith(('pymupdf', 'mupdf', 'fitz')))
    if full != included:
        raise SystemExit('Unexpected presence/absence of PyMuPDF. Do not share this build.')
    from portable_ocr import stage as stage_ocr
    stage_ocr(pilot)
    stage_app(pilot)
    extension = pilot / 'ChromeExtension'
    extension.mkdir()
    source = ROOT / 'browser-extension/spike'
    for name in ('bridge.js', 'probe-main.js', 'options.html', 'options.js'):
        shutil.copyfile(source / name, extension / name)
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    manifest['name'] = 'GovShield Full (Local Only)' if full else 'GovShield Pilot'
    manifest['description'] = 'GovShield Windows pilot for ChatGPT. Use a separate test profile and fake data only.'
    (extension / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    bg = (source / 'background.js').read_text(encoding='utf-8')
    old = 'const DEV_SERVICE_TOKEN = "dev-local-token";'
    if bg.count(old) != 1:
        raise SystemExit('Extension token setting differs from the pilot patch; not packaging it.')
    bg = bg.replace(old, 'const DEV_SERVICE_TOKEN = null;')
    if 'dev-local-token' in bg:
        raise SystemExit('A dev token remains in the pilot extension; not packaging it.')
    (extension / 'background.js').write_text(bg, encoding='utf-8')
    for name in (('RUN_GOVSHIELD.bat',) if full else ('RUN_GOVSHIELD.bat', 'INSTALL_FOR_USERS.html', 'INSTALL_FOR_USERS.md')):
        source_file = ROOT / name if name.endswith('.md') else Path(__file__).parent / name
        shutil.copyfile(source_file, pilot / name)
    if full:
        (pilot / 'LOCAL_ONLY.txt').write_text('GovShield Full is for local use only. It includes PyMuPDF. Do not send this build.\n', encoding='ascii')
    archive = dist / ('GovShield-Windows-Full-Local-Only.zip' if full else 'GovShield-Windows-Pilot.zip')
    archive_files(archive, pilot, dist)
    size = sum(p.stat().st_size for p in pilot.rglob('*') if p.is_file())
    print(f'Folder: {size / 1_000_000:.0f} MB; ZIP: {archive.stat().st_size / 1_000_000:.0f} MB')
    print(f'Build archive: {archive}')


def smoke(full=False):
    import base64
    import os
    import urllib.error
    import urllib.request
    import uuid

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    root = 'http://127.0.0.1:8000/api/v1'
    token = (Path(os.environ['LOCALAPPDATA']) / 'GovShield/token.txt').read_text(encoding='ascii').strip()
    session = 'smoke-' + uuid.uuid4().hex
    number = '01012345678'
    text = 'my phone is ' + number

    def req(path, payload=None, content_type='application/json', secret=token):
        hdr = {'x-govshield-token': secret, 'content-type': content_type} if payload is not None else {}
        with opener.open(urllib.request.Request(root + path, headers=hdr, data=payload), timeout=30) as response:
            return json.load(response)

    body = json.dumps({'session_id': session, 'text': text}).encode()
    try:
        req('/protect/text', body, secret='incorrect-smoke-token')
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise SystemExit(f'FAIL: expected HTTP 401 for the wrong token, got HTTP {e.code}.') from None
    else:
        raise SystemExit('FAIL: wrong token was not rejected.')
    print('PASS: wrong token rejected (401).')
    answer = req('/protect/text', body)
    safe = answer.get('safe_text', '')
    if answer.get('status') != 'protected' or '[[PHONE_' not in safe or number in safe:
        raise SystemExit('FAIL: the fake phone was not masked in text.')
    print('PASS: authenticated text request masked the fake number.')
    boundary = 'GovShieldSmoke' + uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="session_id"\r\n\r\n{session}\r\n',
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="fake.txt"\r\n'
        f'Content-Type: text/plain\r\n\r\n{text}\r\n--{boundary}--\r\n',
    ]
    answer = req('/protect/file', ''.join(parts).encode(), f'multipart/form-data; boundary={boundary}')
    result = base64.b64decode(answer.get('bytes_b64', ''))
    if answer.get('status') != 'protected' or b'[[PHONE_' not in result or number.encode() in result:
        raise SystemExit('FAIL: the fake phone was not masked in a TXT upload.')
    print('PASS: authenticated TXT upload masked the fake number.')
    # A PDF signature sent as text should still be refused by the pilot gate;
    # the full build should reach the real parser and refuse the invalid PDF.
    pdf = ''.join(parts).replace(text, '%PDF-1.7\nsynthetic invalid PDF')
    answer = req('/protect/file', pdf.encode(), f'multipart/form-data; boundary={boundary}')
    expected = 'PDF files are not supported' if not full else 'PDF could not be opened'
    if answer.get('status') != 'blocked' or expected not in answer.get('reason', ''):
        raise SystemExit('FAIL: unexpected PDF response for this build variant.')
    print('PASS: PDF variant behavior matches the selected build.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['models', 'release', 'app-update', 'smoke'])
    parser.add_argument('directory', type=Path)
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    directory = args.directory.resolve()
    if args.mode == 'models':
        stage_models(directory)
    elif args.mode == 'release':
        stage_release(directory, args.full)
    elif args.mode == 'app-update':
        app_update(directory)
    else:
        smoke(args.full)
