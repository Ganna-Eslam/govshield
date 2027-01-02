"""Build-only: fetch the pinned model files and stage the distributable pilot."""
import argparse
import hashlib
import json
import re
import os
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
# The two GLiNER models are copied as whole snapshots from this computer's Hugging Face cache (the
# same cache the service uses when you run it from the repository), at exactly the pinned commits.
GLINER_MODELS = {
    'GannaEslam38/govshield-gliner-pii': '6c04d0f0e28bbe010042341eacb7025855d73961',
    'microsoft/mdeberta-v3-base': 'a0484667b22365f84929a935b5e50a51f71f159d',
}
COMMON = ('config.json', 'vocab.txt', 'tokenizer_config.json', 'special_tokens_map.json', 'README.md')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() if sys.version_info >= (3, 11) else _digest(f)


def _digest(f):
    h = hashlib.sha256()
    for block in iter(lambda: f.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def _stage_bert_models(build):
    from huggingface_hub import HfApi, hf_hub_download

    lock = json.loads((ROOT / 'privacy-engine/models.lock.json').read_text(encoding='utf-8'))['models']
    if lock != {**{repo: revision for repo, revision, _, _ in MODELS}, **GLINER_MODELS}:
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


def _hf_cache():
    import os
    for key in ('HF_HUB_CACHE', 'HUGGINGFACE_HUB_CACHE'):
        if os.environ.get(key):
            return Path(os.environ[key])
    return Path(os.environ.get('HF_HOME') or Path.home() / '.cache' / 'huggingface') / 'hub'


def stage_gliner(build):
    """Copy the two pinned GLiNER snapshots next to the other models. Fails if one is missing."""
    cache = build / 'models'
    source = _hf_cache()
    manifest = {}
    for repo, revision in GLINER_MODELS.items():
        folder = 'models--' + repo.replace('/', '--')
        snap = source / folder / 'snapshots' / revision
        if not snap.is_dir():
            raise SystemExit(f'{repo} @ {revision} is not in {source}. Run GovShield once with '
                             'GOVSHIELD_GLINER_MODEL set (online download) or copy the cache folder here.')
        dest = cache / folder / 'snapshots' / revision
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(snap, dest, symlinks=False)      # real files, no symlinks
        refs = cache / folder / 'refs'
        refs.mkdir(parents=True, exist_ok=True)
        (refs / 'main').write_text(revision, encoding='ascii')   # GLiNER checks the encoder's ref
        files = [p for p in dest.rglob('*') if p.is_file()]
        if not files:
            raise SystemExit(f'{repo}: the copied snapshot is empty.')
        for p in files:
            manifest[p.relative_to(cache).as_posix()] = digest(p)
        print(f'ok  {repo} @ {revision} ({len(files)} files)', flush=True)
    if not (cache / 'models--GannaEslam38--govshield-gliner-pii/snapshots' / GLINER_MODELS['GannaEslam38/govshield-gliner-pii'] / 'gliner_config.json').is_file():
        raise SystemExit('gliner_config.json is missing from the GLiNER snapshot.')
    (build / 'gliner-files.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')


def stage_models(build):
    _stage_bert_models(build)      # wipes and refills the cache, so GLiNER is copied after it
    stage_gliner(build)


def stage_app(destination):
    app = destination / 'app'
    if app.exists():
        raise SystemExit('An app folder already exists in the output. Build or stage in a fresh folder.')
    (app / 'local-service').mkdir(parents=True)
    # every module of the service (main.py imports chat_code, local_calc, data_qa, ...): a fixed list of names
    # left new modules out of the installer before, and the service failed at start with ModuleNotFoundError.
    for src in sorted((ROOT / 'local-service').glob('*.py')):
        shutil.copyfile(src, app / 'local-service' / src.name)
    # table agent (Phase 2): the data engine and Hend's engine-data, read from the app folder like the rest
    for folder in ('govshield_data', 'engine-data', 'core', 'guards'):
        shutil.copytree(ROOT / folder, app / folder,
                        ignore=lambda _, names: [n for n in names if n.startswith('.') or n == '__pycache__'
                                                 or Path(n).suffix not in ('', '.py', '.json', '.txt')])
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
    # The current extension (ChatGPT + Gemini, PIN, masked PDF viewer, automatic pairing).
    # Its manifest "key" stays: it fixes the extension ID the service pairs with.
    source = ROOT / 'browser-extension/chrome'
    skip = {'INSTALL_AR.txt'}
    for item in source.iterdir():
        if item.name in skip:
            continue
        if item.is_dir():
            shutil.copytree(item, extension / item.name)
        else:
            shutil.copyfile(item, extension / item.name)
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    if 'key' not in manifest:
        raise SystemExit('The extension manifest has no key; pairing would not recognise it.')
    manifest['name'] = 'GovShield Full (Local Only)' if full else 'GovShield Pilot'
    (extension / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    for js in extension.glob('*.js'):
        if 'dev-local-token' in js.read_text(encoding='utf-8'):
            raise SystemExit('A dev token remains in the pilot extension; not packaging it.')
    bundled = os.environ.get('GOVSHIELD_BUNDLE_LLM_ENV')       # build PC only: a file with the AI key for this build
    if bundled:
        text = Path(bundled).read_text(encoding='utf-8-sig')
        if not re.search(r'^GOVSHIELD_LLM_API_KEY=\S{20,}', text, re.M):
            raise SystemExit('GOVSHIELD_BUNDLE_LLM_ENV does not hold a GOVSHIELD_LLM_API_KEY line.')
        (pilot / 'llm.env').write_text(text, encoding='utf-8')
        print('NOTE: this build carries an AI key (llm.env). Send it to one person only, never publish it, '
              'and revoke the key when the pilot ends.', flush=True)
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
    # PDFs now go through the PyMuPDF-free path in both variants: a broken PDF must be refused, not sent.
    if answer.get('status') != 'blocked' or not answer.get('reason'):
        raise SystemExit('FAIL: an invalid PDF was not refused.')
    print('PASS: an invalid PDF is refused with a reason.')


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
