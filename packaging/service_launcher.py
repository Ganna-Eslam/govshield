"""GovShield launcher: becomes GovShield.exe (PyInstaller). The app code stays as plain files
in the app\\ folder beside the exe, so it can be reviewed and updated without rebuilding."""
import importlib
import os
import socket
import subprocess
import sys
import traceback

HOST, PORT = "127.0.0.1", 8000


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def pause(msg=""):
    if msg:
        print(msg)
    try:
        input("Press Enter to close...")
    except Exception:
        pass


def main():
    base = base_dir()
    app = os.path.join(base, "app")
    if not os.path.isfile(os.path.join(app, "local-service", "main.py")):
        pause("The app folder is missing. Install GovShield again.")
        return 1

    # OCR engine (shipped beside the exe) and the DLLs next to it
    tess = os.path.join(base, "Tesseract-OCR")
    os.environ.setdefault("GOVSHIELD_TESSERACT_CMD", os.path.join(tess, "tesseract.exe"))
    os.environ.setdefault("GOVSHIELD_TESSDATA", os.path.join(tess, "tessdata"))
    os.environ.setdefault("TESSDATA_PREFIX", os.path.join(tess, "tessdata"))
    internal = os.path.join(base, "_internal")
    os.environ["PATH"] = os.pathsep.join([internal, os.path.join(internal, "pypdfium2_raw"), tess,
                                          os.environ.get("PATH", "")])
    # Token maps stay in memory for an hour of inactivity (files from ChatGPT can still be restored)
    os.environ.setdefault("GOVSHIELD_SESSION_TTL", "3600")
    # The name models (torch) are not part of this build: names come from the dictionary and rules.
    os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
    os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")

    # Port must be free: an older GovShield may still be running
    probe = socket.socket()
    try:
        probe.bind((HOST, PORT))
    except OSError:
        pause("Port %d is busy. GovShield may already be running. Close it, then start again." % PORT)
        return 1
    finally:
        probe.close()

    sys.path[:0] = [os.path.join(app, "local-service"), os.path.join(app, "privacy-engine")]
    svc = importlib.import_module("main")     # prints the token

    if os.environ.get("GOVSHIELD_NO_CLIP") != "1":
        try:   # copy the token so the user only has to paste it into the extension settings
            subprocess.run(["clip"], input=svc.TOKEN.encode("ascii"), check=True,
                           creationflags=0x08000000)
            print("The token was copied. Paste it in the extension settings.")
        except Exception:
            print("Copy the token above into the extension settings.")
    print("Keep this window open while you use GovShield. Do not share the token.")

    import uvicorn
    uvicorn.run(svc.app, host=HOST, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        pause("GovShield stopped because of an error (above). Do not share the token.")
        code = 1
    sys.exit(code)
