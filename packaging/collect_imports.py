"""Print the third-party modules the app imports, one per line (for PyInstaller --hidden-import).
Usage: py collect_imports.py <app folder>"""
import ast
import pathlib
import sys

SKIP = {"fitz", "pymupdf", "torch", "transformers", "tensorflow", "tokenizers", "huggingface_hub",
        "safetensors"}
app = pathlib.Path(sys.argv[1])
local = {p.stem for p in app.rglob("*.py")} | {p.name for p in app.rglob("*") if p.is_dir()}
std = set(sys.stdlib_module_names)
found = set()
for path in app.rglob("*.py"):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError:
        continue
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            names = [n.module]
        else:
            continue
        for name in names:
            top = name.split(".")[0]
            if top in std or top in local or top in SKIP:
                continue
            found.add(name)
print("\n".join(sorted(found)))
