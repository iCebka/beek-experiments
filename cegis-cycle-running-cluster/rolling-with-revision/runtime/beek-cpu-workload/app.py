#!/usr/bin/env python3
"""Deterministic-ish CPU demand for Beek's Kubernetes HPA experiments.

A single worker is kept alive and targets CPU *time*, not wall-clock busy loops.
The `boost`/`normal` subcommands change only this container's workload mode.
They never modify Kubernetes Deployments, HPAs, or replicas.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

STATE_DIR = Path(os.environ.get("BEEK_STATE_DIR", "/tmp/beek-cpu"))
MODE_FILE = STATE_DIR / "mode"
STATUS_FILE = STATE_DIR / "status.json"
NORMAL_M = float(os.environ.get("NORMAL_CPU_MILLICORES", "97"))
BOOST_M = float(os.environ.get("BOOST_CPU_MILLICORES", "125"))
PERIOD_S = float(os.environ.get("PERIOD_SECONDS", "1.0"))
REPORT_EVERY_S = float(os.environ.get("REPORT_EVERY_SECONDS", "10"))


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(value, encoding="utf-8")
    os.replace(temporary, path)


def get_mode() -> str:
    try:
        value = MODE_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "normal"
    if value not in {"normal", "boost"}:
        raise ValueError(f"Unexpected workload mode: {value!r}")
    return value


def set_mode(mode: str) -> None:
    if mode not in {"normal", "boost"}:
        raise ValueError(f"Unsupported mode: {mode}")
    atomic_write(MODE_FILE, mode + "\n")
    print(json.dumps({"event": "mode_command", "mode": mode,
                      "time_utc": utc_timestamp(),
                      "pod": os.environ.get("HOSTNAME", "unknown")}), flush=True)


def validate_config() -> None:
    if not (0 <= NORMAL_M < BOOST_M <= 750):
        raise ValueError("Require 0 <= NORMAL_CPU_MILLICORES < BOOST_CPU_MILLICORES <= 750")
    if PERIOD_S < 0.05:
        raise ValueError("PERIOD_SECONDS must be >= 0.05")
    if REPORT_EVERY_S <= 0:
        raise ValueError("REPORT_EVERY_SECONDS must be > 0")


def busy_for_cpu_seconds(cpu_seconds: float) -> None:
    """Burn approximately cpu_seconds of process CPU time on a single Python thread.

    It is deliberately independent of NumPy / OpenBLAS and uses a process CPU
    clock, so differences in host CPU frequency alter work done, not the target.
    Actual cgroup usage can still vary due to scheduling, throttling, and noise.
    """
    start_cpu = time.process_time()
    value = 1
    while time.process_time() - start_cpu < cpu_seconds:
        for _ in range(512):
            value = (1664525 * value + 1013904223) & 0xFFFFFFFF
    # Avoid optimization / unused result concerns; a lightweight Python sink.
    if value == -1:  # pragma: no cover
        print(value)


def run() -> None:
    validate_config()
    # On each new run, begin in normal mode; changes are per-container only.
    set_mode("normal")
    pod = os.environ.get("HOSTNAME", "unknown")
    print(json.dumps({"event": "workload_started", "pod": pod,
                      "time_utc": utc_timestamp(),
                      "normal_cpu_m": NORMAL_M, "boost_cpu_m": BOOST_M,
                      "period_s": PERIOD_S}), flush=True)

    running = True

    def stop(signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    last_mode = "normal"
    report_cpu = 0.0
    report_wall = 0.0
    last_report = time.monotonic()

    while running:
        mode = get_mode()
        if mode != last_mode:
            print(json.dumps({"event": "mode_observed", "mode": mode,
                              "time_utc": utc_timestamp(), "pod": pod}), flush=True)
            last_mode = mode
            report_cpu = 0.0
            report_wall = 0.0
            last_report = time.monotonic()

        target_m = BOOST_M if mode == "boost" else NORMAL_M
        wall_start = time.monotonic()
        cpu_start = time.process_time()
        busy_for_cpu_seconds(target_m * PERIOD_S / 1000.0)
        elapsed = time.monotonic() - wall_start
        if elapsed < PERIOD_S:
            time.sleep(PERIOD_S - elapsed)
        wall_elapsed = time.monotonic() - wall_start
        cpu_elapsed = time.process_time() - cpu_start
        report_cpu += cpu_elapsed
        report_wall += wall_elapsed
        measured_m = 1000.0 * cpu_elapsed / wall_elapsed

        status = {"time_utc": utc_timestamp(), "pod": pod,
                  "mode": mode, "target_cpu_m": target_m,
                  "observed_process_cpu_m_last_period": round(measured_m, 2),
                  "period_wall_seconds": round(wall_elapsed, 3)}
        atomic_write(STATUS_FILE, json.dumps(status, sort_keys=True) + "\n")

        if time.monotonic() - last_report >= REPORT_EVERY_S:
            status["event"] = "cpu_sample"
            status["observed_process_cpu_m_report_window"] = round(
                1000.0 * report_cpu / report_wall, 2)
            print(json.dumps(status, sort_keys=True), flush=True)
            report_cpu = 0.0
            report_wall = 0.0
            last_report = time.monotonic()

    print(json.dumps({"event": "workload_stopped", "time_utc": utc_timestamp(),
                      "pod": pod}), flush=True)


def status() -> None:
    if STATUS_FILE.exists():
        print(STATUS_FILE.read_text(encoding="utf-8").strip())
    else:
        print(json.dumps({"time_utc": utc_timestamp(), "mode": get_mode(),
                          "status": "no_sample_yet"}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="run",
                        choices=["run", "boost", "normal", "status"])
    args = parser.parse_args()
    try:
        if args.action == "run":
            run()
        elif args.action in {"boost", "normal"}:
            set_mode(args.action)
        else:
            status()
    except (ValueError, OSError) as exc:
        print(f"beek-cpu-workload error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
