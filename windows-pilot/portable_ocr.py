"""Build-time helper: stage a portable copy of an installed UB Mannheim Tesseract 5."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request

HERE = Path(__file__).resolve().parent
MODELS_REF = '65727574dfcd264acbb0c3e07860e4e9e9b22185'
MODELS_URL = f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{MODELS_REF}'
MODELS_HASH = {
    'ara': 'e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729',
    'eng': '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2',
}


def installed_exe():
    for key in ('ProgramW6432', 'ProgramFiles', 'LOCALAPPDATA'):
        if (value := os.environ.get(key)):
            p = Path(value) / 'Tesseract-OCR/tesseract.exe'
            if p.is_file():
                return p.resolve()
    if p := shutil.which('tesseract.exe'):
        return Path(p).resolve()
    raise RuntimeError('Tesseract 5 x64 was not found on the build PC. Install the official UB Mannheim build and retry.')


def linked_files(exe):
    # pefile is provided by PyInstaller on Windows. Follow app-local regular
    # and delay-loaded imports, not system DLLs or unrelated training files.
    import pefile
    available = {p.name.lower(): p for p in exe.parent.iterdir()
                 if p.is_file() and p.suffix.lower() == '.dll'}
    todo = [exe]
    found = set()
    while todo:
        p = todo.pop()
        if p in found:
            continue
        with pefile.PE(str(p), fast_load=True) as pe:
            if pe.FILE_HEADER.Machine != 0x8664:
                raise RuntimeError(f'{p.name} is not an x64 Windows binary.')
            pe.parse_data_directories(directories=[1, 13])
            for table in ('DIRECTORY_ENTRY_IMPORT', 'DIRECTORY_ENTRY_DELAY_IMPORT'):
                for item in getattr(pe, table, []):
                    name = item.dll.decode('ascii').lower()
                    if name in available:
                        todo.append(available[name])
        found.add(p)
    return sorted(found)


def isolated_env(tessdata):
    env = dict(os.environ)
    system = Path(env.get('SystemRoot', r'C:\Windows'))
    env['PATH'] = os.pathsep.join(map(str, (system / 'System32', system)))
    env['TESSDATA_PREFIX'] = str(tessdata)
    return env


def verify(exe):
    langs = exe.parent / 'tessdata'
    env = isolated_env(langs)

    def run(*args):
        return subprocess.run([str(exe), *args], cwd=exe.parent, env=env, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30).stdout.decode('utf-8', 'replace')

    report = run('--version')
    if not re.search(r'^tesseract\s+v?5\.', report, re.M | re.I):
        raise RuntimeError('Pilot requires the UB Mannheim Tesseract 5 x64 CLI.')
    m = re.search(r'^tesseract\s+v?(\d+)\.(\d+)\.(\d+)', report, re.M | re.I)
    if not m or tuple(int(x) for x in m.groups()) < (5, 5, 6):
        raise RuntimeError('Pilot requires Tesseract 5.5.6 or newer (older 5.5.x builds skip whole text lines). '
                           'Uninstall the old one, install 5.5.6+ in Program Files, then build again.')
    available = run('--list-langs')
    if not {'ara', 'eng'} <= set(available.splitlines()):
        raise RuntimeError('The portable OCR copy did not see both bundled ara and eng languages.')
    # Tiny synthetic PGM: checks that both language models actually load, not
    # merely that the CLI enumerates two filenames.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='govshield-ocr-') as tmp:
        test = Path(tmp) / 'blank.pgm'
        test.write_bytes(b'P5\n100 50\n255\n' + b'\xff' * 5000)
        result = run(str(test), 'stdout', '-l', 'ara+eng', '--psm', '6')
        if re.search(r'failed loading language|error opening data file', result, re.I):
            raise RuntimeError('The portable OCR copy could not load both language files.')
    return report.splitlines()[0]


def stage(destination):
    source = installed_exe()
    dest = destination / 'Tesseract-OCR'
    data = dest / 'tessdata'
    data.mkdir(parents=True)
    for f in linked_files(source):
        shutil.copyfile(f, dest / f.name)
    model_sources = []
    for lang, sha in MODELS_HASH.items():
        name = lang + '.traineddata'
        target = data / name
        installed = source.parent / 'tessdata' / name
        if installed.is_file():
            shutil.copyfile(installed, target)
            origin = 'build PC installation'
        else:
            print(f'OCR: {name} not installed; fetching the pinned upstream fallback.', flush=True)
            with urllib.request.urlopen(f'{MODELS_URL}/{name}', timeout=30) as response:
                payload = response.read(20 * 1024 * 1024 + 1)
            if hashlib.sha256(payload).hexdigest() != sha:
                raise RuntimeError(f'SHA-256 mismatch for {name}.')
            target.write_bytes(payload)
            origin = MODELS_URL
        model_sources.append(f'{name}: {origin} (SHA-256 {hashlib.sha256(target.read_bytes()).hexdigest()})')
    shutil.copyfile(HERE / 'TESSERACT-LICENSE.txt', dest / 'TESSERACT-LICENSE.txt')
    for folder in (source.parent, source.parent / 'doc'):
        for f in sorted(folder.glob('*')):
            if f.is_file() and f.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE', 'AUTHORS', 'COPYRIGHT')):
                notices = dest / 'upstream-notices' / ('doc' if folder.name == 'doc' else 'root')
                notices.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, notices / f.name)
    version = verify(dest / 'tesseract.exe')
    (dest / 'BUNDLE-NOTICE.txt').write_text('\n'.join([
        version + ' (unmodified program and app-local DLLs from the build PC installation)',
        'Engine: https://github.com/tesseract-ocr/tesseract',
        'UB Mannheim Windows build: https://github.com/UB-Mannheim/tesseract/wiki',
        'Language data: https://github.com/tesseract-ocr/tessdata_fast',
        'The Apache-2.0 engine and individual DLLs may have different licenses.',
        'Preserve supplied notices and satisfy the licenses of all linked DLLs before distributing.',
        '', *model_sources, '', 'Included binary files:',
        *[f.name for f in sorted(dest.iterdir()) if f.suffix in ('.exe', '.dll')], '',
    ]), encoding='utf-8')
    size = sum(f.stat().st_size for f in dest.rglob('*') if f.is_file())
    print(f'OCR READY (bundled): {version}, ara+eng; verified with Windows-only PATH: {size:,} bytes.', flush=True)
