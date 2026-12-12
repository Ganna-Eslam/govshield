"""
CLI for masking / de-masking CSV and XLSX files.

  python mask_file.py mask   data.csv
  python mask_file.py unmask data.masked.csv
  python mask_file.py mask   scan.png                       (OCR, black boxes, irreversible)
  python mask_file.py mask   scan.png --image-mode token    (OCR, tokens + encrypted mapping)
  python mask_file.py restore reply.txt --map-file scan.masked.png.map.enc --key-file scan.masked.png.key

Exit codes: 0 ok, 1 error, 2 rejected (an original value was found in the masked file, or the
policy blocked the file because it contains a secret). On exit code 2 nothing is written.
"""
import argparse
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.abspath(__file__))


def _parse_overrides(items):
    out = {}
    for c in items:
        if "=" not in c:
            raise ValueError(f"--col expects HEADER=TYPE, got: {c!r}")
        header, etype = c.rsplit("=", 1)
        out[header] = etype
    return out


def _key_path(key_dir, masked_file):
    """مسار المفتاح لما --key-dir يتحدد (نفس اسم الملف المحمي + .key). None = الافتراضي."""
    if not key_dir:
        return None
    os.makedirs(key_dir, exist_ok=True)
    return os.path.join(key_dir, os.path.basename(masked_file) + ".key")


def _same_dir(a, b):
    return os.path.dirname(os.path.abspath(a)) == os.path.dirname(os.path.abspath(b))


def main():
    p = argparse.ArgumentParser(description="GOVSHIELD file masking (CSV/XLSX/TXT, images and scanned PDF via OCR)")
    p.add_argument("action", choices=["mask", "unmask", "restore"])
    p.add_argument("input")
    p.add_argument("-o", "--output")
    p.add_argument("--map-file", help="encrypted mapping file (default: <masked>.map.enc)")
    p.add_argument("--key-file", help="encryption key file (default: <masked>.key)")
    p.add_argument("--key-dir", help="keep the key in this folder instead of next to the masked file "
                                     "(use the same --key-dir for unmask)")
    p.add_argument("--header-row", type=int, default=1)
    p.add_argument("--col", action="append", default=[], metavar="HEADER=TYPE",
                   help="force a column type, e.g. --col \"الاسم=PERSON\" or --col \"Product Name=SKIP\"")
    p.add_argument("--secrets", choices=["block", "remove"], default=None,
                   help="what to do with secrets (passwords, keys, tokens): block = reject the file (default), "
                        "remove = delete them permanently (never stored, never restored)")
    p.add_argument("--image-mode", choices=["redact", "token"], default="redact",
                   help="images/scanned PDF: redact = black boxes (default, irreversible); "
                        "token = tokens on white boxes + encrypted mapping to restore the AI's text reply")
    p.add_argument("--no-ner", action="store_true",
                   help="disable HuggingFace NER models (much faster, dictionary + regex only)")
    p.add_argument("--debug", action="store_true", help="show full tracebacks (may include file details)")
    a = p.parse_args()

    if a.no_ner:  # must be set BEFORE importing the engine
        os.environ["GOVSHIELD_NER_MODEL"] = "none"
        os.environ["GOVSHIELD_NER_MODEL_EN"] = "none"
    sys.path.insert(0, os.path.join(ROOT, "privacy-engine", "files"))
    from file_masker import mask_file, unmask_file, restore_text_file, LeakDetected, SecretBlocked
    from policy_engine import Policy
    from ner import ModelPinError

    if a.key_file and a.key_dir:
        print("ERROR: use either --key-file or --key-dir, not both", file=sys.stderr)
        return 1

    stem, ext = os.path.splitext(a.input)
    try:
        if a.action == "mask":
            out = a.output or f"{stem}.masked{ext}"
            key_file = a.key_file or _key_path(a.key_dir, out)
            overrides = _parse_overrides(a.col)
            policy = Policy.from_json({"types": {"SECRET": "REDACT"}}) if a.secrets == "remove" else None
            r = mask_file(a.input, out, a.map_file, key_file, a.header_row, overrides, a.image_mode, policy=policy)
            print(f"Masked file : {r['output']}")
            if r.get("reversible") is False:
                print("Image/scanned PDF: covered irreversibly (no mapping, nothing to restore)\n")
            else:
                print(f"Mapping     : {r['map_file']}  (encrypted)")
                print(f"Key         : {r['key_file']}")
                print(f"Unique tokens: {r['unique_tokens']}\n")
            print(f"{'SHEET':12} {'COLUMN':25} {'TYPE':10} COUNT")
            for k, n in sorted(r["stats"].items(), key=lambda x: str(x[0])):
                if len(k) == 3:
                    print(f"{str(k[0]):12} {str(k[1]):25} {k[2]:10} {n}")
                else:
                    print(f"{k[0]}: {n}")
            if r.get("reversible") is not False:
                print("\nWARNING: keep the key + mapping files private and NEVER upload them "
                      "with the masked file.")
                if _same_dir(r["key_file"], r["output"]):
                    print("WARNING: the key is stored next to the masked file. "
                          "Use --key-dir <private folder> to keep it elsewhere.")
            if r.get("mapping") is not None:
                print("Note: tokens store the value the OCR READ. It was not checked by a person; "
                      "use the Streamlit review step before relying on the restore.")
            if r.get("fallbacks"):
                print(f"{r['fallbacks']} item(s) could not be tokenised safely and were covered with black boxes.")
        elif a.action == "restore":
            out = a.output or f"{os.path.splitext(a.input)[0]}.restored.txt"
            if not (a.map_file and a.key_file):
                print("ERROR: restore needs --map-file and --key-file (the ones saved when the image was protected)",
                      file=sys.stderr)
                return 1
            r = restore_text_file(a.input, out, a.map_file, a.key_file)
            print(f"Restored text: {r['output']}")
            for k, n in r["stats"].items():
                print(f"{k[0]}: {n}")
        else:
            base = stem[:-7] if stem.endswith(".masked") else stem
            out = a.output or f"{base}.restored{ext}"
            key_file = a.key_file or _key_path(a.key_dir, a.input)
            r = unmask_file(a.input, out, a.map_file, key_file, a.header_row)
            print(f"Restored file: {r['output']}")
            for k, n in r["stats"].items():
                print(f"{k[0]}: {n}")
        return 0
    except SecretBlocked as e:
        print(f"REJECTED by policy: {e}\nNo masked file, mapping or key was written. "
              "Remove the secret, or use --secrets remove.", file=sys.stderr)
        return 2
    except ModelPinError as e:
        print(f"ERROR: NER models are not pinned correctly: {e}\n"
              "Fix privacy-engine/models.lock.json, or use --no-ner.", file=sys.stderr)
        return 1
    except LeakDetected as e:
        print(f"REJECTED: {e}\nNo masked file, mapping or key was written.", file=sys.stderr)
        return 2
    except (ValueError, FileNotFoundError, PermissionError) as e:
        if a.debug:
            raise
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # رسالة عامة: التفاصيل ممكن تحتوي على جزء من الملف
        if type(e).__name__ == "OcrBlocked":
            print(f"BLOCKED: {e}. No output file was produced.", file=sys.stderr)
            return 2
        if a.debug:
            raise
        print(f"ERROR: unexpected {type(e).__name__} (rerun with --debug for details)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
