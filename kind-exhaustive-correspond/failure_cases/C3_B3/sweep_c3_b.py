#!/usr/bin/env python3
"""Prepare and run the C3-B2..B6 Kubernetes experiment campaigns.

Install one copy in each failure_cases/C3_Bk/ (k=2..6), next to that
family's w_HPA/ reference templates. The variant is inferred from the folder
name, and all case results and campaign metadata stay in that folder.
--variant is optional and, when supplied, must match the folder name.
No experiments are started for --prepare or --dry-run.

A completed run means Bash exited 0 AND expected evidence exists. It does NOT
mean the HPA actually scaled or either Kivi property held/failed.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SOURCE_DIR = ROOT / "w_HPA"
SOURCE_YAML = SOURCE_DIR / "deploy_h1-app.yaml"
SOURCE_RUNNER = SOURCE_DIR / "kubectl_command_ice.sh"
SOURCE_ANALYZER = SOURCE_DIR / "analyze_placement.py"
ALL_CASES = [f"h{h}z{z}" for h in range(1, 7) for z in range(1, 7)]
CASE_PATTERN = re.compile(r"h([1-6])z([1-6])\Z")
RUN_DIR_PATTERN = re.compile(r"\d{8}T\d{6}Z\Z")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def update_skew(source: str, key: str, value: int) -> str:
    # Preserve the YAML byte-for-byte except for the two maxSkew integer values.
    # In the validated source, each '- maxSkew' is followed by its topologyKey.
    pattern = re.compile(
        rf"(^[ \t]*-[ \t]*maxSkew:[ \t]*)\d+"
        rf"([ \t]*(?:\#[^\n]*)?\n[ \t]*topologyKey:[ \t]*{re.escape(key)}[ \t]*(?:\#[^\n]*)?$)",
        re.MULTILINE,
    )
    updated, count = pattern.subn(lambda m: m.group(1) + str(value) + m.group(2), source)
    if count != 1:
        raise ValueError(f"Expected exactly one maxSkew/topologyKey={key}; found {count}")
    return updated


def read_reference() -> tuple[str, bytes, bytes, dict[str, str]]:
    if not all(p.is_file() for p in (SOURCE_YAML, SOURCE_RUNNER, SOURCE_ANALYZER)):
        raise ValueError(f"Missing source YAML, runner or placement analyzer under {SOURCE_DIR}")
    yaml_bytes = SOURCE_YAML.read_bytes()
    runner_bytes = SOURCE_RUNNER.read_bytes()
    analyzer_bytes = SOURCE_ANALYZER.read_bytes()
    source = yaml_bytes.decode("utf-8")
    runner = runner_bytes.decode("utf-8")
    if len(re.findall(r"(?m)^  replicas: 5\s*$", source)) != 1:
        raise ValueError("Reference must contain one Deployment spec.replicas: 5")
    if "icebka/beek-cpu-workload:0.1.0" not in source:
        raise ValueError("Unexpected workload image")
    if "preferredDuringSchedulingIgnoredDuringExecution" not in source:
        raise ValueError("Missing C3-B preferred NodeAffinity")
    if "weight: 5" not in source or "- B" not in source:
        raise ValueError("C3-B reference must prefer zone=B with weight=5")
    if "SCRIPT_DIR/../../.." not in runner:
        raise ValueError("Runner does not have expected logging relative path")
    for required in ('SNAPSHOT_DIR=', 'logging_start.py', 'logging_end.py',
                     'check_c3_placement', 'deploy_h1-app.yaml',
                     'analyze_placement.py', 'INITIAL_REPLICAS', 'MAX_REPLICAS'):
        if required not in runner:
            raise ValueError(f"Runner lacks expected feature: {required}")
    for path in (SOURCE_RUNNER,):
        check = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
        if check.returncode:
            raise ValueError(f"Runner has Bash syntax errors: {check.stderr}")
    update_skew(update_skew(source, "node", 1), "zone", 1)
    return source, runner_bytes, analyzer_bytes, {
        "yaml_sha256": sha256(yaml_bytes),
        "runner_sha256": sha256(runner_bytes),
        "analyzer_sha256": sha256(analyzer_bytes),
    }


def render_case(reference: str, case: str, k: int) -> bytes:
    match = CASE_PATTERN.fullmatch(case)
    if not match:
        raise ValueError(f"Invalid case: {case}")
    if k not in range(2, 7):
        raise ValueError(f"Invalid C3-B variant B{k}")
    h, z = map(int, match.groups())
    content = update_skew(update_skew(reference, "node", h), "zone", z)
    content, count = re.subn(r"(?m)^([ ]{2}replicas: )5([ ]*)$",
                              lambda m: f"{m.group(1)}{3*k-1}{m.group(2)}", content)
    if count != 1:
        raise ValueError(f"Expected one Deployment replica count; found {count}")

    # For B3--B6, preserve a SINGLE boosted pod, but compensate for the
    # dilution caused by an increasing replica count. With N = 3k-1,
    # NORMAL=90m and BOOST=90+20*N m, the ideal average is 110m per pod.
    # Keep CPU requests at 100m so topology scheduling inputs do not change.
    # B2 stays byte-for-byte identical to the previously completed campaign.
    if k >= 3:
        boost_m = 90 + 20 * (3*k - 1)
        boost_pattern = re.compile(
            r'(?m)^([ \t]*-[ \t]*name:[ \t]*BOOST_CPU_MILLICORES[ \t]*\n'
            r'[ \t]*value:[ \t]*)"240"([ \t]*)$'
        )
        content, matches = boost_pattern.subn(
            lambda m: f'{m.group(1)}"{boost_m}"{m.group(2)}', content
        )
        if matches != 1:
            raise ValueError(f"Expected one BOOST_CPU_MILLICORES field; found {matches}")
        limit_pattern = re.compile(
            r'(?m)^([ \t]*limits:[ \t]*\n[ \t]*cpu:[ \t]*)250m([ \t]*)$'
        )
        content, matches = limit_pattern.subn(
            lambda m: f'{m.group(1)}500m{m.group(2)}', content
        )
        if matches != 1:
            raise ValueError(f"Expected one CPU limit of 250m; found {matches}")
    return content.encode("utf-8")


def ensure_case(case: str, dest_root: Path, k: int, reference: str,
                runner_bytes: bytes, analyzer_bytes: bytes, hashes: dict[str, str],
                dry_run: bool = False) -> str:
    destination = dest_root / case
    yaml_path = destination / SOURCE_YAML.name
    runner_path = destination / SOURCE_RUNNER.name
    analyzer_path = destination / SOURCE_ANALYZER.name
    case_path = destination / "case.json"
    expected_yaml = render_case(reference, case, k)
    match = CASE_PATTERN.fullmatch(case)
    assert match is not None
    if destination.exists():
        if not destination.is_dir() or not all(p.is_file() for p in
                 (yaml_path, runner_path, analyzer_path, case_path)):
            raise ValueError(f"{destination}: incomplete existing case; will not overwrite")
        if yaml_path.read_bytes() != expected_yaml:
            raise ValueError(f"{destination}: YAML differs from expected template; will not overwrite")
        if runner_path.read_bytes() != runner_bytes or analyzer_path.read_bytes() != analyzer_bytes:
            raise ValueError(f"{destination}: scripts differ from current templates; will not overwrite")
        manifest = json.loads(case_path.read_text(encoding="utf-8"))
        if manifest.get("family") != f"C3_B{k}" or manifest.get("case") != case:
            raise ValueError(f"{destination}: case.json inconsistent with requested experiment")
        if manifest.get("source_hashes") != hashes:
            raise ValueError(f"{destination}: source hashes differ; will not overwrite")
        return "EXISTS"
    if dry_run:
        return "WOULD CREATE"
    dest_root.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=False, exist_ok=False)
    yaml_path.write_bytes(expected_yaml)
    runner_path.write_bytes(runner_bytes)
    analyzer_path.write_bytes(analyzer_bytes)
    runner_path.chmod(SOURCE_RUNNER.stat().st_mode & 0o777)
    analyzer_path.chmod(SOURCE_ANALYZER.stat().st_mode & 0o777)
    atomic_json(case_path, {
        "family": f"C3_B{k}", "case": case,
        "h": int(match.group(1)), "z": int(match.group(2)),
        "pods_per_full_node": k,
        "initial_node_pod_counts": [k, k-1, k],
        "initial_replicas": 3*k-1,
        "hpa_min_replicas": 3*k-1,
        "hpa_max_replicas": 3*k,
        "hpa_target_cpu_percent": 91,
        "preferred_zone": "B", "preferred_affinity_weight": 5,
        "formal_intent": {"name": "checkBalanceNode", "maxSkew": 1},
        "source_hashes": hashes,
        "generated_utc": utc_now(),
    })
    return "CREATED"


def check_context() -> None:
    proc = subprocess.run(["kubectl", "config", "current-context"], capture_output=True, text=True)
    if proc.returncode:
        raise RuntimeError(f"Cannot read Kubernetes context: {proc.stderr.strip()}")
    context = proc.stdout.strip()
    if not context.startswith("kind-"):
        raise RuntimeError(f"Refusing to run in context {context!r}; expected a kind-* context")
    print(f"Kubernetes context: {context}", flush=True)


def kubectl_names(kind: str, extra: list[str] | None = None) -> list[str]:
    args = ["kubectl", "get", kind, "-n", "default"]
    if extra:
        args.extend(extra)
    args.extend(["-o", "name", "--ignore-not-found"])
    proc = subprocess.run(args, capture_output=True, text=True, timeout=20)
    if proc.returncode:
        raise RuntimeError(f"Kubernetes read failed: {' '.join(args)}\n{proc.stderr.strip()}")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def check_clean(timeout_seconds: int = 60) -> None:
    deadline = time.monotonic() + timeout_seconds
    while True:
        existing = (kubectl_names("deployment", ["h1-app"])
                    + kubectl_names("hpa", ["h1-app"])
                    + kubectl_names("replicasets", ["-l", "run=h1-app"])
                    + kubectl_names("pods", ["-l", "run=h1-app"]))
        if not existing:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Previous C3 resources still exist: " + ", ".join(existing)
                               + ". Aborted runs deliberately leave resources in place.")
        time.sleep(2)
    # A successful Bash run should stop its collector before returning. Never
    # kill a collector belonging to an unfinished or unrelated experiment.
    if shutil.which("pgrep"):
        check = subprocess.run(["pgrep", "-f", r"python3 .*/new-logging/logging_start\.py"],
                               capture_output=True, text=True)
        if check.returncode == 0:
            raise RuntimeError("A new-logging collector still appears to be running; "
                               "inspect it before continuing the campaign")


def observed_artifacts(run_dir: Path) -> list[str]:
    """Only structural checks: no classification of Kubernetes outcomes."""
    needed = ["deploy_h1-app.yaml", "case.json", "stimulus.json", "placement-analysis.json",
              "initial-state/pods.json", "pods.json",
              "deployment.json", "hpa.json", "events.json"]
    missing = [item for item in needed
               if not (run_dir / item).is_file() or (run_dir / item).stat().st_size == 0]
    stimulus_path = run_dir / "stimulus.json"
    if stimulus_path.is_file() and stimulus_path.stat().st_size:
        try:
            stimulus = json.loads(stimulus_path.read_text(encoding="utf-8"))
            mode = stimulus.get("mode")
            if mode == "cpu_boost" and stimulus.get("boost_applied") is True:
                for item in ("boost-pod.txt", "boost-command-start-utc.txt", "boost-command-end-utc.txt"):
                    if not (run_dir / item).is_file() or not (run_dir / item).stat().st_size:
                        missing.append(item)
            elif mode == "early_hpa_scale" and stimulus.get("boost_applied") is False:
                for item in ("early-hpa.json", "early-deployment.json"):
                    if not (run_dir / item).is_file() or not (run_dir / item).stat().st_size:
                        missing.append(item)
                if any((run_dir / item).exists() for item in ("boost-pod.txt", "boost-command-start-utc.txt", "boost-command-end-utc.txt")):
                    missing.append("unexpected boost artifacts for early_hpa_scale")
            else:
                missing.append("invalid stimulus.json mode or boost_applied")
        except (ValueError, OSError) as error:
            missing.append(f"unreadable stimulus.json: {error}")
    patterns = ["*-command-S3_w_HPA.log.csv", "*-getpod.log.json",
                "*-getdeployment.log.json", "*-getreplicaset.log.json",
                "*-gethpa.log.csv", "*-toppod.log.csv",
                "*-scheduler.log.txt", "*-events.log.txt"]
    for pattern in patterns:
        if not any(p.is_file() and p.stat().st_size > 0 for p in run_dir.glob(pattern)):
            missing.append(pattern)
    return missing


def existing_run_dirs(case_dir: Path) -> set[str]:
    snapshots = case_dir / "final-snapshots"
    return {p.name for p in snapshots.iterdir() if p.is_dir() and RUN_DIR_PATTERN.fullmatch(p.name)} \
        if snapshots.exists() else set()


def run_case(case: str, repetition: int, campaign_id: str, ledger: Path,
             dest_root: Path, hashes: dict[str, str],
             env_overrides: dict[str, str]) -> bool:
    case_dir = dest_root / case
    before = existing_run_dirs(case_dir)
    # The validated Bash runner uses second-resolution UTC RUN_IDs. Refuse an
    # immediate retry that would overwrite a snapshot with the same timestamp.
    next_run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if next_run_id in before:
        raise RuntimeError(f"RUN_ID collision with existing {case}/final-snapshots/{next_run_id}; "
                           "retry after the timestamp changes; nothing overwritten")
    timestamp = utc_now()
    start_record = {"phase": "started", "case": case, "repetition": repetition,
                    "campaign_id": campaign_id, "start_utc": timestamp}
    append_jsonl(ledger, start_record)
    temp_console = case_dir / f".orchestrator-{campaign_id}-{case}-r{repetition}.pending.log"
    proc: subprocess.Popen[str] | None = None
    interrupted = False
    print(f"\n{'=' * 65}\nRUN {case} / repetition {repetition} / {timestamp}\n{'=' * 65}", flush=True)
    try:
        with temp_console.open("w", encoding="utf-8", buffering=1) as console:
            proc = subprocess.Popen(["bash", "kubectl_command_ice.sh"], cwd=case_dir,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1, errors="replace",
                                    env={**os.environ, **env_overrides}, start_new_session=True)
            assert proc.stdout is not None
            for line in proc.stdout:
                console.write(line)
                sys.stdout.write(line)
                sys.stdout.flush()
            exit_code = proc.wait()
    except KeyboardInterrupt:
        interrupted = True
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=8)
        exit_code = 130
    except Exception as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        exit_code = 1
        with temp_console.open("a", encoding="utf-8") as console:
            console.write(f"\nOrchestrator error: {type(error).__name__}: {error}\n")
        print(f"Orchestrator error: {error}", file=sys.stderr, flush=True)

    after = existing_run_dirs(case_dir)
    created = sorted(after - before)
    issue = None
    if len(created) == 1:
        run_dir = case_dir / "final-snapshots" / created[0]
    else:
        # If Bash failed before creating RUN_ID, keep the console in its own
        # failure directory instead of overwriting any prior run.
        run_dir = case_dir / "final-snapshots" / (
            f"orchestrator-failed-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}")
        run_dir.mkdir(parents=True, exist_ok=False)
        issue = f"Expected exactly one new RUN_ID directory; found {created!r}"
    console_path = run_dir / "orchestrator-console.log"
    shutil.move(str(temp_console), str(console_path))
    missing = observed_artifacts(run_dir) if exit_code == 0 and issue is None else []
    if missing:
        issue = "Missing or empty evidence: " + ", ".join(missing)
    status = "completed" if exit_code == 0 and issue is None and not interrupted else "aborted"
    final = {
        "phase": "finished", "status": status,
        "case": case, "repetition": repetition, "campaign_id": campaign_id,
        "start_utc": timestamp, "end_utc": utc_now(), "exit_code": exit_code,
        "run_id": run_dir.name if RUN_DIR_PATTERN.fullmatch(run_dir.name) else None,
        "snapshot_dir": str(run_dir.relative_to(dest_root)),
        "console_log": str(console_path.relative_to(dest_root)),
        "source_yaml_sha256": hashes["yaml_sha256"],
        "source_runner_sha256": hashes["runner_sha256"],
        "interrupted": interrupted,
    }
    if status == "completed":
        final["stimulus_mode"] = json.loads(
            (run_dir / "stimulus.json").read_text(encoding="utf-8")
        )["mode"]
    if issue is not None:
        final["error"] = issue
    atomic_json(run_dir / "orchestrator-run.json", final)
    append_jsonl(ledger, final)
    print(f"[{status.upper()}] {case} r{repetition}; evidence: {run_dir}", flush=True)
    if issue:
        print(f"  {issue}", file=sys.stderr, flush=True)
    return status == "completed"


def load_completed(ledger: Path) -> set[tuple[str, int]]:
    completed: set[tuple[str, int]] = set()
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("phase") == "finished" and record.get("status") == "completed":
                completed.add((record["case"], int(record["repetition"])))
    return completed


def parse_cases(arg: str) -> list[str]:
    cases = [part.strip().lower() for part in arg.split(",")]
    if not cases or any(not CASE_PATTERN.fullmatch(case) for case in cases):
        raise ValueError("--cases must be comma-separated names like h1z1,h2z3 (h,z from 1 to 6)")
    if len(set(cases)) != len(cases):
        raise ValueError("Duplicate cases in --cases")
    return cases


def load_campaign_for_resume(campaigns_dir: Path,
                             campaign_id: str | None) -> tuple[Path, dict[str, Any]]:
    if campaign_id is None:
        candidates = [p for p in campaigns_dir.glob("*/campaign.json") if p.is_file()]
        if not candidates:
            raise ValueError("No previous campaign found to resume")
        campaign = max(candidates, key=lambda p: (
            json.loads(p.read_text(encoding="utf-8")).get("created_utc", ""), str(p)))
    else:
        campaign = campaigns_dir / campaign_id / "campaign.json"
    if not campaign.is_file():
        raise ValueError(f"Campaign does not exist: {campaign}")
    return campaign.parent, json.loads(campaign.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--all", action="store_true", help="Run all 36 cases")
    selection.add_argument("--cases", metavar="LIST", help="Run selected cases e.g. h1z1,h1z2")
    parser.add_argument("--variant", choices=[f"B{k}" for k in range(2, 7)], default=None,
                        help="Optional family assertion; must match the containing C3_Bk folder")
    parser.add_argument("--prepare", action="store_true", help="Prepare 36 cases without running")
    parser.add_argument("--repetitions", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="No file writes or Kubernetes commands")
    parser.add_argument("--resume", action="store_true", help="Resume a prior campaign")
    parser.add_argument("--campaign-id")
    args = parser.parse_args()
    match = re.fullmatch(r"C3_B([2-6])", ROOT.name)
    if match is None:
        parser.error("Install this orchestrator in a C3_B2, C3_B3, C3_B4, C3_B5 or C3_B6 folder")
    k = int(match.group(1))
    local_variant = f"B{k}"
    if args.variant is not None and args.variant != local_variant:
        parser.error(f"--variant {args.variant} conflicts with directory {ROOT.name}; "
                     f"use --variant {local_variant} or omit --variant")
    dest_root = ROOT
    campaigns_dir = dest_root / "campaigns"
    if args.repetitions is not None and not 1 <= args.repetitions <= 100:
        parser.error("--repetitions must be between 1 and 100")
    if args.campaign_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,90}", args.campaign_id):
        parser.error("Invalid --campaign-id")
    if args.campaign_id in (".", ".."):
        parser.error("Invalid --campaign-id")
    if args.prepare and (args.all or args.cases or args.resume or args.campaign_id):
        parser.error("--prepare is standalone (apart from --variant/--dry-run)")
    if args.resume and (args.all or args.cases or args.repetitions is not None or args.prepare):
        parser.error("--resume uses the cases and repetitions stored in campaign.json")
    if not args.prepare and not args.resume and not (args.all or args.cases):
        parser.error("Select --prepare, --all, --cases LIST, or --resume")

    try:
        reference, runner_bytes, analyzer_bytes, hashes = read_reference()
        if args.resume:
            folder, manifest = load_campaign_for_resume(campaigns_dir, args.campaign_id)
            cases = manifest["cases"]
            repetitions = manifest["repetitions"]
            campaign_id = folder.name
            if manifest.get("family") != f"C3_B{k}":
                raise ValueError("Wrong variant for campaign resumption")
            if manifest["source_hashes"] != hashes:
                raise ValueError("Reference files changed since campaign creation")
            env_overrides = manifest.get("runner_environment", {})
        else:
            cases = ALL_CASES if args.prepare or args.all else parse_cases(args.cases)
            repetitions = args.repetitions or 1
            campaign_id = args.campaign_id or (
                dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                + "-" + uuid.uuid4().hex[:6])
            folder = campaigns_dir / campaign_id
            env_overrides = {key: os.environ.get(key, default) for key, default in (
                ("READY_TIMEOUT_SECONDS", "240"),
                ("METRICS_TIMEOUT_SECONDS", "240"),
                ("OBSERVE_SECONDS", "200"),
                ("PLACEMENT_POLICY", "zone-symmetric"),
            )}
        print(f"Variant: C3_B{k}; results: {dest_root}")
        if args.prepare:
            print("Preparing all 36 configurations; source templates are unchanged")
        else:
            print(f"Campaign: {campaign_id} | {len(cases)} cases x {repetitions} repetitions")
        if args.dry_run:
            for case in cases:
                print(f"  {case}: {ensure_case(case, dest_root, k, reference, runner_bytes, analyzer_bytes, hashes, dry_run=True)}")
            print("DRY RUN: no files written and Kubernetes not contacted")
            return 0

        # All C3_Bk siblings use this same lock to protect the shared kind cluster.
        # Run this updated orchestrator in every family to share its lock.
        lock_path = ROOT.parent / ".sweep_c3_b.lock"
        with lock_path.open("a+") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Another C3-B preparation or campaign is already running")
            for case in cases:
                print(f"  {case}: {ensure_case(case, dest_root, k, reference, runner_bytes, analyzer_bytes, hashes)}")
            if args.prepare:
                print("Preparation complete: no Kubernetes commands executed")
                return 0
            if not args.resume:
                if folder.exists():
                    raise ValueError(f"Campaign folder already exists: {folder}; use --resume")
                folder.mkdir(parents=True)
                atomic_json(folder / "campaign.json", {
                    "campaign_id": campaign_id, "family": f"C3_B{k}",
                    "created_utc": utc_now(), "cases": cases,
                    "repetitions": repetitions, "source_hashes": hashes,
                    "runner_environment": env_overrides,
                    "reference_dir": f"{ROOT.name}/w_HPA",
                    "note": "Completed means evidence present, not a Kivi verdict",
                })
            ledger = folder / "runs.jsonl"
            completed = load_completed(ledger)
            remaining = [(case, rep) for rep in range(1, repetitions + 1)
                         for case in cases if (case, rep) not in completed]
            print(f"Already completed: {len(completed)}. Remaining: {len(remaining)}")
            if not remaining:
                return 0
            check_context()
            for case, rep in remaining:
                check_clean()
                if not run_case(case, rep, campaign_id, ledger, dest_root, hashes, env_overrides):
                    print("STOP: experiment incomplete. Resources left in place if Bash aborted. "
                          f"Inspect {case}; then use --resume --campaign-id {campaign_id}",
                          file=sys.stderr)
                    return 1
                check_clean()
            print(f"Campaign complete: {campaign_id} ({len(remaining)} executed now)")
            return 0
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
