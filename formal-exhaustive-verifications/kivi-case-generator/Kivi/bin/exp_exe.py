#!/usr/bin/env python3
"""Run a Kivi experiment, archive it under h{hostname}z{zone}, then clean Kivi.

Place this file in Kivi/bin and run: python3 run_and_collect.py

The destination is inferred from the literal ptcon["maxSkew"] assignments
associated with the hostname and zone topology keys in generate_S3().
This script never imports or modifies case_generator.py.
"""

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


# -----------------------------------------------------------------------------
# Editable experiment settings. Defaults match the final-lap directory layout.
# Environment overrides are optional (useful for testing and later automation).
# -----------------------------------------------------------------------------
"""
Directory setup was fixed during generation of results

KIVI_ROOT = Path(os.environ.get(
    "KIVI_ROOT", "/home/satt/icebka/usfq/thesis/code/final-lap/Kivi"
)).expanduser().resolve()
COLLECTION_ROOT = Path(os.environ.get(
    "COLLECTION_ROOT", "/home/satt/icebka/usfq/thesis/code/final-lap/results"
)).expanduser().resolve()
KIVI_CASE = os.environ.get("KIVI_CASE", "c3")
RESULT_GROUP = os.environ.get("RESULT_GROUP", "c3-b6")
"""

# To deliver reproducible results more general directories are provided
KIVI_ROOT = Path(os.environ.get(
    "KIVI_ROOT", str(Path(__file__).resolve().parent.parent)
)).expanduser().resolve()

COLLECTION_ROOT = Path(os.environ.get(
    "COLLECTION_ROOT", str(KIVI_ROOT.parent / "reproduced-results")
)).expanduser().resolve()

KIVI_CASE = os.environ.get("KIVI_CASE", "c3")
RESULT_GROUP = os.environ["RESULT_GROUP"]

BIN_DIR = KIVI_ROOT / "bin"
CASE_GENERATOR = KIVI_ROOT / "kivi" / "cases" / "case_generator.py"
LOG_PATH = BIN_DIR / "raw-trail.txt"

BIN_CLEANUP_FILES = (
    "raw-trail.txt", "pan", "main.pml.trail",
    "pan.t", "pan.p", "pan.m", "pan.h", "pan.c", "pan.b",
)
TEMP_CLEANUP_FILES = ("main.pml", "intentsCheck.pml", "event.pml", "config.pml")


def ptcon_assignment(statement):
    """Return (field_name, literal_value) for ptcon['field_name'] = literal."""
    if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
        return None
    target = statement.targets[0]
    if not isinstance(target, ast.Subscript):
        return None
    if not isinstance(target.value, ast.Name) or target.value.id != "ptcon":
        return None
    try:
        field = ast.literal_eval(target.slice)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    if field not in ("maxSkew", "topologyKey"):
        return None
    try:
        value = ast.literal_eval(statement.value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError) as exc:
        raise ValueError(
            f"Line {statement.lineno}: ptcon[{field!r}] must have a literal value "
            "for automatic experiment routing."
        ) from exc
    return field, value


def detect_skews(source_text):
    """Read explicit assignments in generate_S3; do not execute the file.

    Each maxSkew assignment must precede the corresponding topologyKey.
    Only assignments directly inside the function body are accepted.
    """
    module = ast.parse(source_text, filename=str(CASE_GENERATOR))
    functions = [n for n in module.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == "generate_S3"]
    if len(functions) != 1:
        raise ValueError("Expected exactly one generate_S3() function in case_generator.py")

    found = {}
    pending_skew = None
    for statement in functions[0].body:
        assignment = ptcon_assignment(statement)
        if assignment is None:
            continue
        field, value = assignment
        if field == "maxSkew":
            if type(value) is not int or value < 0:
                raise ValueError(f"Line {statement.lineno}: maxSkew must be a positive integer")
            if pending_skew is not None:
                raise ValueError("Found consecutive maxSkew assignments without a topologyKey")
            pending_skew = value
        elif field == "topologyKey":
            if value not in ("hostname", "zone"):
                raise ValueError(f"Line {statement.lineno}: unexpected topologyKey {value!r}")
            if pending_skew is None:
                raise ValueError(f"Line {statement.lineno}: topologyKey has no preceding maxSkew")
            if value in found:
                raise ValueError(f"Found more than one maxSkew for {value!r}")
            found[value] = pending_skew
            pending_skew = None

    if pending_skew is not None or set(found) != {"hostname", "zone"}:
        raise ValueError("Could not identify exactly one hostname and one zone maxSkew")
    return found["hostname"], found["zone"]


def assert_empty_destination(destination):
    # The caller prepared the h1z1 ... h6z6 directories in advance.
    # Requiring an existing empty directory catches typos and prevents overwrites.
    if destination.is_symlink() or not destination.is_dir():
        raise ValueError(f"Destination does not exist as a real directory: {destination}")
    if any(destination.iterdir()):
        raise ValueError(f"Destination is not empty; refusing to overwrite: {destination}")


def run_kivi(destination):
    """Keep console output visible and write the same output to kivi-run.log."""
    environment = os.environ.copy()
    environment["LOG"] = str(LOG_PATH)
    command = [sys.executable, "kivi_runner.py", "-o", "-c", KIVI_CASE,
               "-lf", str(LOG_PATH)]
    with (destination / "kivi-run.log").open("w", encoding="utf-8") as log_file:
        print("Command:", " ".join(command), flush=True)
        process = subprocess.Popen(
            command, cwd=BIN_DIR, env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1,
        )
        try:
            assert process.stdout is not None
            for line in process.stdout:
                print(line, end="", flush=True)
                log_file.write(line)
                log_file.flush()
            return process.wait()
        except KeyboardInterrupt:
            # Do not archive/clean a run interrupted by the user.
            if process.poll() is None:
                process.terminate()
                process.wait()
            raise
        finally:
            if process.stdout is not None:
                process.stdout.close()


def collect_outputs(destination):
    for name in ("bin", "results", "temp"):
        source = KIVI_ROOT / name
        target = destination / name
        print(f"Copying: {source} -> {target}", flush=True)
        shutil.copytree(source, target, copy_function=shutil.copy2, symlinks=True)


def clean_working_tree():
    print("Cleaning selected generated artifacts in the original Kivi tree...", flush=True)
    for name in BIN_CLEANUP_FILES:
        (BIN_DIR / name).unlink(missing_ok=True)

    temp_dir = KIVI_ROOT / "temp" / "s3" / "3"
    min_exp = temp_dir / "min_exp"
    if min_exp.is_symlink():
        min_exp.unlink()
    elif min_exp.is_dir():
        shutil.rmtree(min_exp)
    for name in TEMP_CLEANUP_FILES:
        (temp_dir / name).unlink(missing_ok=True)


def main():
    for directory in (BIN_DIR, KIVI_ROOT / "results", KIVI_ROOT / "temp"):
        if not directory.is_dir():
            raise FileNotFoundError(f"Missing required source directory: {directory}")
    if not (BIN_DIR / "kivi_runner.py").is_file():
        raise FileNotFoundError(f"Missing runner: {BIN_DIR / 'kivi_runner.py'}")

    # Read once; detect routing before the experiment starts.
    source_bytes = CASE_GENERATOR.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    hostname_skew, zone_skew = detect_skews(source_bytes.decode("utf-8"))
    destination = COLLECTION_ROOT / RESULT_GROUP / f"h{hostname_skew}z{zone_skew}"
    assert_empty_destination(destination)

    print(f"Kivi source:      {KIVI_ROOT}")
    print(f"Kivi case:        {KIVI_CASE}")
    print(f"Results group:    {RESULT_GROUP}")
    print(f"hostname maxSkew: {hostname_skew}")
    print(f"zone maxSkew:     {zone_skew}")
    print(f"Destination:      {destination}", flush=True)

    # Preserve the original behavior: remove only the old raw text trace before
    # running. Any other stale artifacts are a limitation of the existing flow.
    # LOG_PATH.unlink(missing_ok=True)

    # Change: Invalidate cached bytecode after changing the case generator.
    cache_dir = CASE_GENERATOR.parent / "__pycache__"

    for pyc in cache_dir.glob("case_generator.*.pyc"):
        pyc.unlink()

    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    status = run_kivi(destination)

    # Never route a snapshot based on source that changed during the execution.
    if hashlib.sha256(CASE_GENERATOR.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError(
            "case_generator.py changed while Kivi ran. "
            "The original artifacts were left untouched (no copy/cleanup)."
        )

    # Even if Kivi exits nonzero, preserve evidence and return its status.
    # Any copy failure leaves the source untouched: clean_working_tree is below.
    collect_outputs(destination)
    # Preserve the exact generator version: it is outside bin/results/temp and
    # will otherwise be lost as the user changes maxSkew between experiments.
    (destination / "case_generator.py").write_bytes(source_bytes)
    metadata = {
        "kivi_case": KIVI_CASE,
        "results_group": RESULT_GROUP,
        "hostname_maxSkew": hostname_skew,
        "zone_maxSkew": zone_skew,
        "case_generator": str(CASE_GENERATOR),
        "case_generator_sha256": source_hash,
        "started_at": started_at,
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "runner_exit_code": status,
    }
    (destination / "experiment.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    clean_working_tree()
    with (destination / "kivi-run.log").open("a", encoding="utf-8") as log_file:
        log_file.write(f"\nRunner exit status: {status}\n")
    print(f"Runner exit status: {status}")
    print(f"Artifacts saved in: {destination}")
    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nExecution interrupted: original artifacts were not cleaned.", file=sys.stderr)
        sys.exit(130)
    except (OSError, ValueError, SyntaxError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
