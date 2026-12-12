"""Discover finalized round directories without modifying experimental results."""
from pathlib import Path
import re

SUMMARY = "c3_family_experiment_summary.json"


def select_rounds(root, selected=None):
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Not a runs directory: {root}")
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"round-\d{2}", p.name) and int(p.name[-2:]) > 0)
    if selected is not None:
        dirs = [root / f"round-{n:02d}" for n in sorted(set(selected))]
        missing = [p.name for p in dirs if not (p / SUMMARY).is_file()]
        if missing:
            raise ValueError(f"Selected rounds missing final summary: {', '.join(missing)}")
    pending = [p for p in dirs if not (p / SUMMARY).is_file()]
    complete = [p for p in dirs if (p / SUMMARY).is_file()]
    if pending:
        print("Pending rounds (no final summary; excluded):", ", ".join(p.name for p in pending), flush=True)
    if not complete:
        raise ValueError("No rounds with a final summary found")
    print("Selected rounds:", ", ".join(p.name for p in complete), flush=True)
    return complete, pending
