import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

here = Path(SPECPATH).resolve()
repo = here.parent
engine = repo / 'privacy-engine'
full = os.environ.get('GS_WINDOWS_FULL') == '1'
variant = 'full' if full else 'pilot'
model_cache = repo / '.govshield-build' / 'models'
# The stage script populates the exact revisions, with ordinary files (no symlinks).
if not model_cache.is_dir():
    raise SystemExit('Build with BUILD_WINDOWS.bat to prepare the pinned models first.')

# Flat imports let Analysis find dependencies. The app modules will be omitted
# from the frozen archive and read from the external app folder instead.
paths = [repo / 'local-service', engine, repo / 'engine-data'] + [engine / sub for sub in (
    'detection', 'files', 'masking', 'policy', 'validation', 'vault',
)]
datas = [(str(engine / 'models.lock.json'), 'govshield-data'),
         (str(here / 'variants' / variant / 'variant.txt'), 'govshield-data')]
datas += [(str(model_cache), 'govshield-models')]

# Keep the filesystem source that transformers' lazy model discovery reads and
# include the BERT modules from the actual pinned models. Stock hooks supply
# Torch's source/JIT modules and CPU DLLs, and metadata for Transformers.
datas += collect_data_files('transformers', include_py_files=True, includes=['models/**/*.py'])
for dist in ('torch', 'transformers', 'huggingface-hub', 'tokenizers', 'safetensors'):
    datas += copy_metadata(dist)
# PDF pages without PyMuPDF: pypdfium2 ships its own pdfium build, so the frozen
# binary has to carry both the Python package and the native library.
pdf_datas, pdf_binaries, pdf_hidden = collect_all('pypdfium2')
pdf2_datas, pdf2_binaries, pdf2_hidden = collect_all('pypdfium2_raw')
datas += pdf_datas + pdf2_datas
pd_datas, pd_binaries, pd_hidden = collect_all('pandas')
datas += pd_datas
hidden_pandas = pd_hidden
# GLiNER (names and addresses) and the encoder tokenizer it loads.
gl_datas, gl_binaries, gl_hidden = collect_all('gliner')
gl_hidden += collect_submodules('google.protobuf')
datas += gl_datas + copy_metadata('gliner')
for dist in ('sentencepiece', 'protobuf'):
    try:
        datas += copy_metadata(dist)
    except Exception:
        pass
binaries = pdf_binaries + pdf2_binaries + gl_binaries + pd_binaries

hidden = collect_submodules('uvicorn') + pdf_hidden + pdf2_hidden + gl_hidden + hidden_pandas + [
    'sentencepiece',
    'transformers.models.deberta_v2.configuration_deberta_v2',
    'transformers.models.deberta_v2.modeling_deberta_v2',
    'transformers.models.deberta_v2.tokenization_deberta_v2',
    'transformers.models.deberta_v2.tokenization_deberta_v2_fast',
    'transformers.models.auto.configuration_auto',
    'transformers.models.auto.modeling_auto',
    'transformers.models.auto.tokenization_auto',
    'transformers.models.bert.configuration_bert',
    'transformers.models.bert.modeling_bert',
    'transformers.models.bert.tokenization_bert',
    'transformers.models.bert.tokenization_bert_fast',
    'transformers.pipelines',
    'transformers.pipelines.token_classification',
    'torch._C', 'torch.nn.functional', 'torch.utils.data',
    'tokenizers', 'safetensors.torch', 'python_multipart', 'python_multipart.multipart',
    'lxml.etree', 'lxml._elementpath',      # DOCX masking
    'pandas', 'numpy', 'requests', 'openpyxl',   # table agent (govshield_data) and its Excel export
    # the code runner imports these by name at run time, so the build cannot see them by itself
    'statistics', 'decimal', 'fractions', 'difflib', 'heapq', 'bisect', 'calendar', 'unicodedata', 'random',
    'string', 'operator', 'itertools', 'functools', 'collections', 'datetime', 'pickle', 'zipfile', 'csv',
] + collect_submodules('openpyxl')

a = Analysis([str(here / 'launch.py')], pathex=[str(p) for p in paths] + [str(repo)],
             binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=['tensorflow', 'torchvision', 'torchaudio', 'streamlit', 'IPython', 'pytest']
                      + ([] if full else ['pymupdf', 'fitz']),
             module_collection_mode={'transformers': 'pyz+py', 'torch': 'pyz+py', 'gliner': 'pyz+py'})
# Keep third-party native and Python dependencies, not our app source. Otherwise
# the frozen importer can load old copies even when a replacement app is present.
app_modules = {p.stem for directory in paths for p in directory.glob('*.py')}
app_modules |= {'govshield_data', 'core', 'guards'}     # app packages of the table agent: read from the app folder
a.pure = [item for item in a.pure if item[0].split('.')[0] not in app_modules]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='GovShield',
          console=True, upx=False, icon=str(here / 'govshield.ico'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='GovShield-Full-Local' if full else 'GovShield')
