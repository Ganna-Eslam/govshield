import sys
sys.path.insert(0, "privacy-engine/detection")
from detect import detect

with open("my_test.txt", encoding="utf-8-sig") as f, open("my_result.txt", "w", encoding="utf-8") as out:
    for line in f:
        line = line.strip()
        if line:
            out.write(line + "\n")
            found = detect(line)
            for d in found:
                out.write(f"    {d}\n")
            if not found:
                out.write("    (nothing)\n")
