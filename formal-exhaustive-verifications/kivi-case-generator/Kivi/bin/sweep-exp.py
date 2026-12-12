#!/usr/bin/env python3
"""Sweep generate_S3() topology-spread maxSkew over {1, ..., 6}^2.

This is a separate driver for the frozen Kivi/bin/exp_exe.py script.
It modifies ONLY the two integer literals in case_generator.py, calls the
individual runner once per unarchived pair, and restores the original generator
at the end (including on normal interruption).

Usage from Kivi/bin:
    python3 sweep_c3.py
    python3 sweep_c3.py --dry-run

Existing, verified successful archives are skipped. Unrecognized or partial
archives are never overwritten. If a run fails, the sweep stops so that its
artifacts can be investigated before continuing.

A persistent backup is kept at Kivi/.case_generator.py.sweep-backup while the
sweep is in progress. After an abrupt SIGKILL/power failure, restore with:
    python3 sweep_c3.py --restore
"""

import argparse
import ast
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


# Must match the frozen exp_exe.py defaults; environment overrides
# are supported by both scripts for tests and alternate installations.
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
GENERATOR = KIVI_ROOT / "kivi" / "cases" / "case_generator.py"
INDIVIDUAL_SCRIPT = BIN_DIR / "exp_exe.py"
BACKUP_FILE = KIVI_ROOT / ".case_generator.py.sweep-backup"
DOMAIN = range(1, 7)


def assignment_to_ptcon(statement):
    """Extract literal assignment to ptcon['maxSkew'/'topologyKey']."""
    if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
        return None
    target = statement.targets[0]
    if not isinstance(target, ast.Subscript):
        return None
    if not isinstance(target.value, ast.Name) or target.value.id != "ptcon":
        return None
    try:
        key = ast.literal_eval(target.slice)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    if key not in ("maxSkew", "topologyKey"):
        return None
    try:
        value = ast.literal_eval(statement.value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError) as exc:
        raise ValueError(
            f"Line {statement.lineno}: ptcon[{key!r}] must use a literal."
        ) from exc
    return key, value


def source_spans(source):
    """Find the two AST-identified numeric literals and their byte spans.

    Unlike a regex, this ignores commented code and unrelated assignments.
    The only replaced bytes are the two literal values, not surrounding syntax.
    """
    tree = ast.parse(source.decode("utf-8"), filename=str(GENERATOR))
    functions = [node for node in tree.body
                 if isinstance(node, ast.FunctionDef) and node.name == "generate_S3"]
    if len(functions) != 1:
        raise ValueError("Expected exactly one top-level generate_S3() function")

    found = {}
    pending = None
    for statement in functions[0].body:
        data = assignment_to_ptcon(statement)
        if data is None:
            continue
        field, value = data
        if field == "maxSkew":
            if pending is not None:
                raise ValueError("Two maxSkew assignments without a topologyKey")
            if type(value) is not int or value < 1:
                raise ValueError("maxSkew must be a positive integer literal")
            if not isinstance(statement.value, ast.Constant):
                raise ValueError("maxSkew must be a simple positive integer literal")
            pending = statement.value
        else:
            if pending is None:
                raise ValueError("topologyKey without a preceding maxSkew")
            if value not in ("hostname", "zone") or value in found:
                raise ValueError(f"Unexpected or duplicate topologyKey: {value!r}")
            found[value] = pending
            pending = None

    if pending is not None or set(found) != {"hostname", "zone"}:
        raise ValueError("Could not find exactly one hostname and one zone maxSkew")

    lines = source.splitlines(keepends=True)

    def offset(line, column):
        return sum(len(chunk) for chunk in lines[:line - 1]) + column

    spans = {}
    for topology, node in found.items():
        if node.lineno != node.end_lineno:
            raise ValueError(f"Unexpected multiline maxSkew literal for {topology}")
        start = offset(node.lineno, node.col_offset)
        end = offset(node.end_lineno, node.end_col_offset)
        # Protect against unusual expressions or unexpected AST offsets.
        literal = source[start:end].decode("utf-8")
        if not literal.isdecimal() or int(literal) != node.value:
            raise ValueError(f"Unexpected maxSkew token for {topology}: {literal!r}")
        spans[topology] = (start, end)
    if spans["hostname"][1] > spans["zone"][0]:
        raise ValueError("Unexpected assignment order: hostname must precede zone")
    return spans


def patched_source(original, spans, hostname, zone):
    edits = [(spans["hostname"], str(hostname).encode()),
             (spans["zone"], str(zone).encode())]
    result = original
    for (start, end), replacement in sorted(edits, reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def replace_file_atomically(path, data, mode):
    """Write all bytes before replacing the existing source file."""
    fd, temporary = tempfile.mkstemp(prefix=".case_generator.sweep-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def create_backup(original):
    # Write a complete backup first, then install it without replacing an
    # existing recovery copy (hard-link creation is atomic on this filesystem).
    fd, temporary = tempfile.mkstemp(prefix=".case_generator.backup-", dir=KIVI_ROOT)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(original)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.link(temporary, BACKUP_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def restore_backup():
    if not BACKUP_FILE.is_file():
        raise FileNotFoundError(f"No backup to restore: {BACKUP_FILE}")
    original = BACKUP_FILE.read_bytes()
    # The backup contains only bytes; use the source's current permission mode.
    mode = stat.S_IMODE(GENERATOR.stat().st_mode)
    replace_file_atomically(GENERATOR, original, mode)
    BACKUP_FILE.unlink()
    print(f"Restored original generator: {GENERATOR}", flush=True)


def archive_status(path, h, z, expected_source):
    """Return 'ready'/'done'; otherwise raise instead of overwriting evidence."""
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"Missing or non-directory destination: {path}")
    if not any(path.iterdir()):
        return "ready"
    metadata = path / "experiment.json"
    required = [path / name for name in ("bin", "results", "temp")]
    if metadata.is_file() and all(p.is_dir() for p in required) and (path / "kivi-run.log").is_file():
        try:
            info = json.loads(metadata.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            info = {}
        if (info.get("kivi_case") == KIVI_CASE
                and info.get("results_group") == RESULT_GROUP
                and info.get("hostname_maxSkew") == h
                and info.get("zone_maxSkew") == z
                and info.get("runner_exit_code") == 0
                and (path / "case_generator.py").is_file()
                and (path / "case_generator.py").read_bytes() == expected_source):
            # Do not treat an archive from a different version of the
            # generator as part of this reproducible sweep.
            return "done"
    raise ValueError(
        f"Destination is occupied but not a verified successful experiment: {path}\n"
        "Move/inspect its contents before restarting; nothing will be overwritten."
    )


def run_individual(h, z):
    environment = os.environ.copy()
    environment.update({
        "KIVI_ROOT": str(KIVI_ROOT),
        "COLLECTION_ROOT": str(COLLECTION_ROOT),
        "KIVI_CASE": KIVI_CASE,
        "RESULT_GROUP": RESULT_GROUP,
    })
    command = [sys.executable, str(INDIVIDUAL_SCRIPT)]
    # New process group: an interruption of this orchestrator can stop the
    # entire experiment before restoring the source file.
    process = subprocess.Popen(command, cwd=BIN_DIR, env=environment,
                               start_new_session=True)
    try:
        return process.wait()
    except BaseException:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise


def on_sigterm(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the 36 destinations without modifying files or running Kivi")
    parser.add_argument("--restore", action="store_true",
                        help="Restore the generator from the persistent emergency backup")
    args = parser.parse_args()

    if args.restore:
        restore_backup()
        return 0

    if BACKUP_FILE.exists():
        raise RuntimeError(
            f"An emergency backup already exists at {BACKUP_FILE}.\n"
            "Another sweep may be running, or a previous one may have crashed.\n"
            "Check that no sweep/Kivi process is active, then run --restore."
        )
    if not GENERATOR.is_file() or not INDIVIDUAL_SCRIPT.is_file():
        raise FileNotFoundError("Missing case_generator.py or frozen exp_exe.py")
    original = GENERATOR.read_bytes()
    original_mode = stat.S_IMODE(GENERATOR.stat().st_mode)
    spans = source_spans(original)

    plan = []
    
    for h in DOMAIN:
        for z in DOMAIN:
            destination = COLLECTION_ROOT / RESULT_GROUP  / f"h{h}z{z}"
            expected = patched_source(original, spans, h, z)
            plan.append((h, z, destination, archive_status(destination, h, z, expected)))

    completed = sum(status == "done" for _, _, _, status in plan)
    print(f"Case: {KIVI_CASE}  |  Results group: {RESULT_GROUP}", flush=True)
    print(f"Experiments: {len(plan)}  |  Previously completed: {completed}  |  Pending: {len(plan) - completed}", flush=True)
    if args.dry_run:
        for h, z, dest, status in plan:
            print(f"h{h}z{z}: {status:5} -> {dest}")
        return 0
    if completed == len(plan):
        print("All 36 experiments are already archived; nothing to execute.", flush=True)
        return 0

    # Check compatibility with the frozen detector before changing any source.
    # Import only the read-only detection function; do not modify that script.
    from exp_exe import detect_skews

    create_backup(original)
    signal.signal(signal.SIGTERM, on_sigterm)
    executed = 0
    try:
        for index, (h, z, dest, status) in enumerate(plan, start=1):
            if status == "done":
                print(f"[{index}/36] h{h}z{z}: already complete; skipping.", flush=True)
                continue
            modified = patched_source(original, spans, h, z)
            if detect_skews(modified.decode("utf-8")) != (h, z):
                raise RuntimeError(f"Detector mismatch for h{h}z{z}; refusing to run")
            replace_file_atomically(GENERATOR, modified, original_mode)
            print(f"\n[{index}/36] Running h{h}z{z} -> {dest}", flush=True)
            exit_code = run_individual(h, z)
            if GENERATOR.read_bytes() != modified:
                raise RuntimeError("case_generator.py was changed during the experiment")
            if exit_code != 0:
                raise RuntimeError(
                    f"Experiment h{h}z{z} exited with status {exit_code}.\n"
                    f"Check artifacts in {dest}; sweep stopped to avoid hiding errors."
                )
            executed += 1
            print(f"[{index}/36] h{h}z{z}: completed successfully.", flush=True)
    finally:
        # Never leave the repository with the last experimental maxSkew values.
        # On restoration failure the on-disk backup is deliberately retained.
        restore_backup()

    print(f"Sweep complete: {executed} new runs, {completed} previously completed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nSweep interrupted. Check archived outputs and resume by rerunning.", file=sys.stderr)
        sys.exit(130)
    except (OSError, ValueError, SyntaxError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
