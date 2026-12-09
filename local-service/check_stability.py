"""Upload the same file ten times through the masking path and print the verdicts.

Run it from D:\\NTI\\govshield\\local-service so the engine imports the way the
service imports it:

    py check_stability.py "C:\\path\\to\\fake_employee.txt"

Every line must say "masked" and the last line must say SAME DECISION EVERY TIME.
"""
import collections
import sys

sys.path.insert(0, ".")

import file_protect as fp

path = sys.argv[1] if len(sys.argv) > 1 else "fake_employee.txt"
raw = open(path, "rb").read()
seen = collections.Counter()
masks = set()
for _ in range(10):
    try:
        safe, mapping, count, notes = fp._protect_text(raw)
    except fp.Blocked as e:
        seen["REFUSED: " + str(e.reason)] += 1
        continue
    seen["masked, %d tokens" % len(mapping)] += 1
    masks.add(safe)

print(len(raw), "bytes")
for line, times in seen.items():
    print("%2d x %s" % (times, line))
print("distinct masked outputs:", len(masks), "(must be 1)")
print("SAME DECISION EVERY TIME" if len(seen) == 1 and len(masks) == 1 else "STILL UNSTABLE")
