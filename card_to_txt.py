"""ID card picture / PDF -> text file -> masked text -> AI -> restored reply, all on this computer.

  py card_to_txt.py card.pdf            read the card, write card.masked.txt (tokens, safe to send)
  py card_to_txt.py card.pdf --raw      also write card.txt with the REAL values (stays local!)

After the masked file is written the script waits: send card.masked.txt (or paste it) to the AI,
save the AI's answer as card.reply.txt next to it and press Enter. The real values are put back and
card.reply.restored.txt is written. The token map lives only in this process: nothing but the
files named above is written, and the picture itself is never sent anywhere.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("local-service", "privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(HERE, sub))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("card", help="picture (png/jpg/webp/...) or PDF of the card")
    ap.add_argument("--raw", action="store_true", help="also save the unmasked text (real values, local only)")
    ap.add_argument("--no-wait", action="store_true", help="do not wait for the AI reply")
    args = ap.parse_args(argv)

    import card_text
    import file_protect
    import ocr_engine

    stem = os.path.splitext(os.path.abspath(args.card))[0]
    try:
        text = card_text.card_to_text(args.card)
    except ocr_engine.OcrBlocked as exc:
        print("stopped: %s. Nothing was written." % exc)
        return 2
    try:
        res = file_protect.protect_file_bytes(text.encode("utf-8"), "text/plain", "token", "card.txt")
    except file_protect.Blocked as exc:
        print("stopped: %s. Nothing was written." % exc)
        return 2
    masked = res["bytes"].decode("utf-8")
    mapping = res["mapping"]
    try:
        card_text.verify_masked(masked)      # a second look before anything is written
    except ocr_engine.OcrBlocked as exc:
        print("stopped: %s. Nothing was written." % exc)
        return 2

    if args.raw:
        with open(stem + ".txt", "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote %s.txt  (REAL values: keep it on this computer)" % os.path.basename(stem))
    with open(stem + ".masked.txt", "w", encoding="utf-8") as f:
        f.write(masked)
    print("wrote %s.masked.txt  (%d value(s) replaced by tokens)" % (os.path.basename(stem), len(mapping)))
    if args.no_wait:
        return 0

    reply_path = stem + ".reply.txt"
    input("Send the masked file to the AI, save its answer as %s and press Enter... "
          % os.path.basename(reply_path))
    if not os.path.exists(reply_path):
        print("no reply file found; nothing restored")
        return 1
    with open(reply_path, encoding="utf-8") as f:
        reply = f.read()
    with open(stem + ".reply.restored.txt", "w", encoding="utf-8") as f:
        f.write(card_text.restore(reply, mapping))
    print("wrote %s.reply.restored.txt" % os.path.basename(stem))
    return 0


if __name__ == "__main__":
    sys.exit(main())
