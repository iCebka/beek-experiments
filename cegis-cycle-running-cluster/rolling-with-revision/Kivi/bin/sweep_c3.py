
#!/usr/bin/env python3

from pathlib import Path
import re
import subprocess

BIN = Path(__file__).resolve().parent
KIVI = BIN.parent
SOURCE = KIVI / "kivi" / "cases" / "case_generator.py"
LOG = BIN / "c3b-n6-trail.txt"

# Match only the two assignments marked HERE_C3
PATTERN = re.compile(
    r'(?m)^([ \t]*ptcon\["maxSkew"\][ \t]*=[ \t]*)'
    r'\d+([ \t]*# HERE_C3[^\n]*)$'
)

original = SOURCE.read_text()

if len(PATTERN.findall(original)) != 2:
    raise RuntimeError("Expected exactly two HERE_C3 assignments")


def set_skews(hostname, zone):
    values = iter((hostname, zone))

    modified = PATTERN.sub(
        lambda m: f"{m.group(1)}{next(values)}{m.group(2)}",
        original,
    )

    SOURCE.write_text(modified)

    # Prevent Python from loading stale bytecode
    cache = SOURCE.parent / "__pycache__"
    for pyc in cache.glob("case_generator.*.pyc"):
        pyc.unlink()


try:
    for hostname in range(1, 7):
        for zone in range(1, 7):
            print(f"\n[C3] hostname={hostname}, zone={zone}", flush=True)

            set_skews(hostname, zone)

            with LOG.open("a") as f:
                f.write(
                    f"\n========== h{hostname}z{zone} | "
                    f"hostname={hostname} | zone={zone} ==========\n"
                )

            result = subprocess.run(
                [
                    "python3",
                    "kivi_runner.py",
                    "-o",
                    "-c", "c3",
                    "-lf", LOG.name,
                ],
                cwd=BIN,
            )

            if result.returncode != 0:
                print(
                    f"[WARNING] Runner exited with code "
                    f"{result.returncode}"
                )

finally:
    # Restore the original two values after the sweep
    SOURCE.write_text(original)

    cache = SOURCE.parent / "__pycache__"
    for pyc in cache.glob("case_generator.*.pyc"):
        pyc.unlink()

    print("\nOriginal case_generator.py restored.")
