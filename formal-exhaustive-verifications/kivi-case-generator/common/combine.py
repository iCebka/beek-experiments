
from pathlib import Path
import re

root = Path(__file__).resolve().parent
pattern = re.compile(r"h(\d+)z(\d+)")
output = root / "raw-trails-summary.txt"

folders = sorted(
    (p for p in root.iterdir() if p.is_dir() and pattern.fullmatch(p.name)),
    key=lambda p: tuple(map(int, pattern.fullmatch(p.name).groups())),
)

count = 0
with output.open("w", encoding="utf-8") as summary:
    for folder in folders:
        source = folder / "bin" / "raw-trail.txt"
        if not source.is_file():
            print(f"Missing: {source}")
            continue

        h, z = map(int, pattern.fullmatch(folder.name).groups())
        summary.write(f"========== {folder.name} | hostname={h} | zone={z} ==========\n")
        summary.write(source.read_text(encoding="utf-8", errors="replace").rstrip("\n"))
        summary.write("\n\n\n")
        count += 1

print(f"Combined {count} traces into {output}")

