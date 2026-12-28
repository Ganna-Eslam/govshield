"""Step 2: video -> speech text -> normalize -> mask -> de-mask, all on this machine.

    python try_video_mask.py samples/video1_arabic.mp4 --lang ar --no-ner

Use fake data only: the raw text is printed so you can compare.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--model", default="small")
    parser.add_argument("--lang", default=None)
    parser.add_argument("--no-ner", action="store_true", help="names from the built-in lists only (weaker)")
    args = parser.parse_args()
    if args.no_ner:                                   # must be set before the engine is imported
        os.environ["GOVSHIELD_NER_MODEL"] = "none"
        os.environ["GOVSHIELD_NER_MODEL_EN"] = "none"

    for sub in ("", "detection", "masking", "validation", "files", "policy", "vault"):
        sys.path.insert(0, str(ROOT / "privacy-engine" / sub))
    import pipeline
    from faster_whisper import WhisperModel
    from processors.speech_normalize import normalize_segments
    from try_transcribe import load_audio, transcribe

    if not args.video.is_file():
        sys.exit(f"File not found: {args.video}")
    try:
        audio = load_audio(args.video)
    except ValueError as exc:
        sys.exit(f"Refused: {exc}")
    raw = transcribe(audio, WhisperModel(args.model, device="cpu", compute_type="int8"), args.lang)
    if not raw:
        sys.exit("No speech found.")
    segments = normalize_segments(raw)

    session = pipeline.new_session()                  # one session: same value -> same token
    try:
        masked = []
        for s in segments:
            result = pipeline.protect(s["text"], session)
            if result.get("status") != "protected":   # fail closed: nothing may be sent
                sys.exit(f"Blocked at {s['start']}s: {result.get('reason', 'unknown reason')}")
            masked.append(f"[{s['start']:.2f}] {result['safe_text']}")
        masked = "\n".join(masked)

        print("\n--- 1. Whisper ---")
        print("\n".join(s["text"] for s in raw))
        print("\n--- 2. Normalized ---")
        print("\n".join(s["text"] + ("  <-- CHECK" if s["low_confidence"] else "") for s in segments))
        print("\n--- 3. Masked (the only text the AI may see) ---")
        print(masked)
        print("\n--- 4. De-masked ---")
        print(pipeline.restore_text(masked, session))
    finally:
        pipeline.close_session(session)


if __name__ == "__main__":
    main()