#!/usr/bin/env python3
"""Regression test of Beek's YAML-built C3 and C3_B2..B6 against a known verdict matrix.

Run from yaml-input/ (Beek/ and beek_c3_family/ are separate):
    python3 regression_c3_oracle_corrected.py --mode audit --output audit-results
    python3 regression_c3_oracle_corrected.py --mode smoke --output smoke-results
    python3 regression_c3_oracle_corrected.py --mode full --output reproduced-results

Classification:
  PASS: no violations and a completed pan search (errors: 0)
  S:    Scheduler - no_feasible_node (pod_always_schedulable)
  B:    checkBalanceNode (pod_balance_across_node)
  INCOMPLETE/OTHER: not silently promoted to PASS.

Expected matrix is a regression ORACLE, NEVER part of the constructed model.
This program does not change the source YAML files or Kivi's source code.
"""

import argparse
import csv
import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import traceback
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

CASES = ("C3", "C3_B2", "C3_B3", "C3_B4", "C3_B5", "C3_B6")
PML_FILES = ("main.pml", "config.pml", "event.pml", "intentsCheck.pml")
COLUMNS = ("case", "h", "z", "expected", "observed", "result", "pan_errors", "model_sha256", "detail")


def expected_verdict(case, h, z):
    """Ground truth from the supplied chart: h is the ROW, z is the COLUMN.

    C3: (h=1, z=1) gives S; every other cell is PASS.
    Bk: h=1 and z<k gives S; h=1 and z>=k gives PASS;
        h>=2 gives B at every z.
    This oracle is used only for evaluation, never to build a model.
    """
    if case == "C3":
        return "S" if h == 1 and z == 1 else "PASS"
    k = int(case.rsplit("B", 1)[1])
    if h >= 2:
        return "B"
    return "S" if z < k else "PASS"


def read_yaml(path):
    with Path(path).open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def construct(base, case, h, z, builder):
    """Rebuild from the six YAML inputs, overriding only two maxSkew fields in a temp YAML."""
    case_dir = base / case
    deployment_path = case_dir / "deployment.yaml"
    original = read_yaml(deployment_path)
    candidate = deepcopy(original)
    visited = set()
    for constraint in candidate["spec"]["template"]["spec"]["topologySpreadConstraints"]:
        key = constraint["topologyKey"]
        if key == "node":
            constraint["maxSkew"] = h
        elif key == "zone":
            constraint["maxSkew"] = z
        else:
            raise ValueError(f"Unsupported topology key in deployment YAML: {key}")
        if key in visited:
            raise ValueError(f"Duplicate topology key in deployment YAML: {key}")
        visited.add(key)
    if visited != {"node", "zone"}:
        raise ValueError("Both node and zone topology-spread constraints are required")
    with TemporaryDirectory(prefix="beek_case_") as tmp:
        candidate_path = Path(tmp) / "deployment.yaml"
        with candidate_path.open("w", encoding="utf-8") as stream:
            yaml.safe_dump(candidate, stream, sort_keys=False)
        result = builder.build_kivi_model(
            base / "common" / "three_node_cluster.yaml",
            candidate_path,
            case_dir / "initial_state.yaml",
            case_dir / "hpa.yaml",
            case_dir / "intents.yaml",
            base / "common" / "events.yaml",
        )
    return result


def audit_model(base, case, h, z, model):
    """Independent checks of key structure and consistency with declared input data."""
    case_dir = base / case
    state = read_yaml(case_dir / "initial_state.yaml")
    deploy = read_yaml(case_dir / "deployment.yaml")
    hpa = read_yaml(case_dir / "hpa.yaml")
    event_catalog = read_yaml(base / "common" / "events.yaml")
    setup = model["setup"]
    nodes, pods = setup["nodes"], setup["pods"]
    deployment, template = setup["d"][0], setup["podTemplates"][0]
    k = 2 if case == "C3" else int(case.rsplit("B", 1)[1])
    expected_counts = (k, k - 1, k)
    active = [pod for pod in pods if pod["status"] == 1]
    spare = [pod for pod in pods if pod["status"] == 0]
    requested_replicas = sum(expected_counts)
    res = state["abstraction"]
    labels = deploy["spec"]["template"]["metadata"]["labels"]

    assert len(nodes) == 3, (case, "node count")
    assert [node["numPod"] for node in nodes] == list(expected_counts), (case, "node counts")
    assert [n["running_pods"] for n in state["nodes"]] == list(expected_counts), (case, "source YAML counts")
    assert len(active) == requested_replicas, (case, "active pods")
    assert len(pods) == requested_replicas + 1 and len(spare) == 1, (case, "spare pod")
    assert spare[0]["loc"] == 4, (case, "spare location")
    assert Counter(p["loc"] for p in active) == Counter({1: k, 2: k - 1, 3: k}), (case, "placement")
    assert all(p["labels"] == labels for p in active), (case, "pod labels")
    assert all(p["cpu"] == res["running_pod_cpu"] and p["memory"] == res["running_pod_memory"] for p in active), (case, "resources")
    assert all(p["workloadId"] == 1 and p["podTemplateId"] == 1 for p in active), (case, "pod refs")

    for i, node in enumerate(nodes):
        asserted_node = state["nodes"][i]
        assert node["labels"]["zone"] == state["zone_encoding"][asserted_node["zone"]], (case, "node zones")
        assert node["cpu"] == res["node_cpu"] and node["memory"] == res["node_memory"], (case, "node capacity")
        assert node["cpuLeft"] == node["cpu"] - expected_counts[i] * res["running_pod_cpu"], (case, "cpuLeft")
        assert node["memLeft"] == node["memory"] - expected_counts[i] * res["running_pod_memory"], (case, "memLeft")
        assert node["status"] == 1, (case, "node status")

    assert deployment["replicas"] == deployment["specReplicas"] == deploy["spec"]["replicas"] == requested_replicas, (case, "replicas")
    replica_set = deployment["replicaSets"][0]
    assert replica_set["replicas"] == requested_replicas, (case, "replicaset count")
    assert replica_set["podIds"] == list(range(1, requested_replicas + 1)), (case, "replicaset ids")
    assert deployment["hpaSpec"]["minReplicas"] == hpa["spec"]["minReplicas"] == requested_replicas, (case, "hpa min")
    assert deployment["hpaSpec"]["maxReplicas"] == hpa["spec"]["maxReplicas"] == requested_replicas + 1, (case, "hpa max")
    assert deployment["hpaSpec"]["metricTargets"] == [hpa["spec"]["metrics"][0]["resource"]["target"]["averageUtilization"]] == [91], (case, "hpa cpu target")

    spread = {c["topologyKey"]: c for c in template["topoSpreadConstraints"]}
    assert set(spread) == {"hostname", "zone"}, (case, "spread keys")
    assert spread["hostname"]["maxSkew"] == h and spread["zone"]["maxSkew"] == z, (case, "spread values")
    for c in spread.values():
        assert c["whenUnsatisfiable"] == 0 and c["labels"] == labels, (case, "spread policy/selectors")
    assert template["cpuRequested"] == res["pod_cpu_requested"], (case, "request CPU")
    assert template["memRequested"] == res["pod_memory_requested"], (case, "request memory")
    assert template["labels"] == labels, (case, "template labels")
    expected_affinity = [] if case == "C3" else [{"isRequired": 0, "weight": 5, "labels": {"zone": 2}}]
    assert template.get("affinityRules", []) == expected_affinity, (case, "affinity")
    expected_intents = [] if case == "C3" else [{"name": "checkBalanceNode", "para": {"did": 1, "maxSkew": 1}}]
    assert model.get("intents", []) == expected_intents, (case, "intents")
    assert len(event_catalog["events"]) == 1, (case, "event catalog")
    assert model["events"] == [{"name": "eventCpuChange", "para": {"targetDeployment": deployment["name"]}, "after_stable": True}], (case, "CPU event")
    assert set(model["controllers"]) == {"scheduler", "hpa", "deployment"}, (case, "controller selection")


def check_maxskew_isolation(base, case, h, z, current_model, builder, baseline_cache):
    if case not in baseline_cache:
        baseline_cache[case] = construct(base, case, 1, 1, builder)
    fixed = deepcopy(baseline_cache[case])
    for constraint in fixed["setup"]["podTemplates"][0]["topoSpreadConstraints"]:
        constraint["maxSkew"] = h if constraint["topologyKey"] == "hostname" else z
    assert current_model == fixed, (case, h, z, "non-maxSkew model fields changed")


def model_hash(model):
    payload = json.dumps(model, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def convert_bytes(x):
    if isinstance(x, bytes):
        return x.decode("utf-8", errors="replace")
    return "" if x is None else str(x)


def read_kivi_trace(verifier):
    kinds = set()
    for failure in verifier.failures:
        trace = convert_bytes(failure[1])
        if "[Scheduler - no_feasible_node]" in trace or "No feasible node!" in trace:
            kinds.add("S")
        if "[checkBalanceNode]" in trace or "The pods are unbalanced on Node!" in trace:
            kinds.add("B")
        if "[checkOscillation" in trace or "[kernel_panic]" in trace:
            kinds.add("OTHER")
        if not any(s in trace for s in ("[Scheduler - no_feasible_node]", "No feasible node!", "[checkBalanceNode]", "The pods are unbalanced on Node!")):
            kinds.add("OTHER")
    if not kinds:
        return "PASS"
    return "+".join(sorted(kinds))


def verify_with_evidence(builder, model, root, case_id, run_dir):
    """Observe Kivi's *actual* Spin/gcc/pan subprocess outputs without changing its source."""
    kivi_package_dir = str(root / "kivi")
    if kivi_package_dir not in sys.path:
        sys.path.insert(0, kivi_package_dir)
    argv_before = sys.argv[:]
    try:
        # util.py parses argv during first import, as the original Kivi CLI does.
        sys.argv = ["kivi_runner.py", "-c", "c3", "-o"]
        kivi_operator = importlib.import_module("verifier_operator")
    finally:
        sys.argv = argv_before

    if not hasattr(kivi_operator, "run_script"):
        raise RuntimeError("This Kivi version does not expose verifier_operator.run_script")
    original = kivi_operator.run_script
    observations = []

    def intercept(command, *args, **kwargs):
        response = original(command, *args, **kwargs)
        argv = [str(value) for value in command]
        executable = Path(argv[0]).name
        if executable == "spin":
            stage = "spin"
        elif executable == "gcc":
            stage = "gcc"
        elif executable == "pan" and not any(s == "-r" or s.startswith("-r") for s in argv[1:]):
            stage = "pan_search"
        elif executable == "pan":
            stage = "pan_replay"
        else:
            stage = "other"
        if stage != "other":
            ok, stdout, stderr = response[:3]
            observations.append({"stage": stage, "argv": argv, "ok": bool(ok), "stdout": convert_bytes(stdout), "stderr": convert_bytes(stderr)})
        return response

    kivi_operator.run_script = intercept
    try:
        verifier = builder.verify_kivi_model(model, root, case_id=case_id)
    finally:
        kivi_operator.run_script = original

    for i, rec in enumerate(observations, 1):
        (run_dir / f"{i:02d}_{rec['stage']}.stdout.txt").write_text(rec["stdout"], encoding="utf-8")
        (run_dir / f"{i:02d}_{rec['stage']}.stderr.txt").write_text(rec["stderr"], encoding="utf-8")
    (run_dir / "subprocesses.json").write_text(
        json.dumps([{"stage": o["stage"], "command": o["argv"], "success": o["ok"]} for o in observations], indent=2), encoding="utf-8"
    )

    if verifier.failures:
        (run_dir / "counterexample.txt").write_text(verifier.str_failures(), encoding="utf-8")
        (run_dir / "failure_details.txt").write_text("\n\n".join(convert_bytes(f[2]) for f in verifier.failures), encoding="utf-8")

    pml_path = root / "temp" / case_id / "3"
    if not all((pml_path / filename).is_file() for filename in PML_FILES):
        return "INCOMPLETE", None, "Missing generated PROMELA files"
    for filename in PML_FILES:
        shutil.copy2(pml_path / filename, run_dir / filename)

    preliminary = read_kivi_trace(verifier)
    searches = [o for o in observations if o["stage"] == "pan_search"]
    if not searches:
        return "INCOMPLETE", None, "No pan search observed"
    if any((o["stage"] in ("spin", "gcc") and not o["ok"]) for o in observations):
        return "INCOMPLETE", None, "SPIN generation or gcc compilation failed"
    search_output = searches[-1]["stdout"]
    errors = re.findall(r"\berrors\s*:\s*(\d+)\b", search_output, re.IGNORECASE)
    if not errors:
        return "INCOMPLETE", None, "pan did not report its errors count"
    count = int(errors[-1])
    truncation = re.search(
        r"max search depth too small|VECTORSZ too small|out of memory|search (?:was )?truncated|search not completed",
        search_output + "\n" + searches[-1]["stderr"],
        flags=re.IGNORECASE,
    )
    # A genuine counterexample proves a safety violation even if pan ends
    # the search early with "Search not completed" (its normal behavior
    # after finding an assertion violation).
    if count > 0 and preliminary in ("S", "B"):
        return preliminary, count, (
            "Confirmed pan violation and replayed Kivi counterexample"
            + (" (search stopped after the violation)" if truncation else "")
        )

    # Only a PASS needs evidence that the entire bounded state space was
    # explored. Do not mistake an interrupted zero-error search for PASS.
    if truncation:
        return "INCOMPLETE", count, (
            f"pan search incomplete without a confirmed counterexample: {truncation.group(0)}"
        )
    if count == 0 and preliminary == "PASS" and searches[-1]["ok"]:
        return "PASS", 0, "Completed pan search: errors: 0"
    return "INCOMPLETE", count, f"Inconsistent pan error count vs. Kivi failure: {preliminary}"


def write_summary(path, records):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(records)
    temporary.replace(path)


def write_matrices(path, records, cases):
    """Use the supplied chart orientation: hostname h down rows, zone z across columns."""
    indexed = {(r["case"], int(r["h"]), int(r["z"])): r for r in records}
    output = []
    for case in cases:
        output.append(case)
        output.append("Expected (from supplied reference):")
        output.append("h / z | 1  2  3  4  5  6")
        for h in range(1, 7):
            values = [("✓" if expected_verdict(case, h, z) == "PASS" else expected_verdict(case, h, z)) for z in range(1, 7)]
            output.append(f"  {h}   | " + "  ".join(values))
        output.append("Observed (from Kivi/SPIN; ?=not yet run, !=invalid):")
        output.append("h / z | 1  2  3  4  5  6")
        for h in range(1, 7):
            values = []
            for z in range(1, 7):
                rec = indexed.get((case, h, z))
                if rec is None or rec["observed"] == "AUDITED":
                    values.append("?")
                elif rec["result"] in ("INCOMPLETE", "ERROR"):
                    values.append("!")
                else:
                    value = rec["observed"]
                    values.append("✓" if value == "PASS" else value if value in ("S", "B") else "!")
            output.append(f"  {h}   | " + "  ".join(values))
        output.append("")
    path.write_text("\n".join(output), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=Path, default=Path("beek_c3_family"))
    ap.add_argument("--beek-root", type=Path, default=Path("Beek"),
                    help="Directory containing the published Beek Python modules")
    ap.add_argument("--kivi-root", type=Path, default=Path("Kivi"))
    ap.add_argument("--output", type=Path, default=Path("reproduced-results"))
    ap.add_argument("--mode", choices=("audit", "smoke", "full"), default="smoke")
    ap.add_argument("--case", action="append", choices=CASES, help="Repeatable selection; default all six")
    ap.add_argument("--pair", action="append", nargs=2, type=int, metavar=("H", "Z"),
                    help="Repeatable exact maxSkew pair; overrides default smoke/full selection")
    ap.add_argument("--resume", action="store_true", help="Skip previously MATCHed runs with identical model hash")
    args = ap.parse_args()

    base, root, out = args.base.resolve(), args.kivi_root.resolve(), args.output.resolve()
    beek_root = args.beek_root.resolve()
    if not (beek_root / "beek_model_builder.py").is_file():
        ap.error(f"Missing builder: {beek_root / 'beek_model_builder.py'}")
    if not (beek_root / "beek_events.py").is_file():
        ap.error(f"Missing events module: {beek_root / 'beek_events.py'}")
    if args.mode != "audit" and not (root / "kivi" / "verifier_operator.py").is_file():
        ap.error(f"Missing Kivi checkout at {root}")
    cases = args.case or list(CASES)
    sys.path.insert(0, str(beek_root))
    builder = importlib.import_module("beek_model_builder")
    out.mkdir(parents=True, exist_ok=True)
    baseline_cache = {}
    records = []
    counts = Counter()

    for case in cases:
        k = 2 if case == "C3" else int(case.rsplit("B", 1)[1])
        if args.pair:
            pairs = [tuple(pair) for pair in args.pair]
            if any(not (1 <= h <= 6 and 1 <= z <= 6) for h, z in pairs):
                ap.error("Each --pair H Z must have H,Z in 1..6")
        elif args.mode == "smoke":
            pairs = [(1, 1), (2, 1), (1, 2 if case == "C3" else k)]
        else:
            pairs = [(h, z) for h in range(1, 7) for z in range(1, 7)]
        for h, z in pairs:
            path = out / case / f"h{h}z{z}"
            path.mkdir(parents=True, exist_ok=True)
            answer = expected_verdict(case, h, z)
            record = dict(case=case, h=h, z=z, expected=answer, observed="", result="", pan_errors="", model_sha256="", detail="")
            metadata_path = path / "result.json"
            try:
                model = construct(base, case, h, z, builder)
                audit_model(base, case, h, z, model)
                check_maxskew_isolation(base, case, h, z, model, builder, baseline_cache)
                record["model_sha256"] = model_hash(model)
                if args.mode == "audit":
                    record.update(observed="AUDITED", result="AUDIT_OK", detail="Structural and maxSkew isolation checks passed")
                elif args.resume and metadata_path.is_file():
                    saved = json.loads(metadata_path.read_text(encoding="utf-8"))
                    if saved.get("result") == "MATCH" and saved.get("model_sha256") == record["model_sha256"] and saved.get("expected") == answer:
                        record = saved
                        print(f"[SKIP MATCH] {case} h{h}z{z}", flush=True)
                    else:
                        record = run_case(builder, root, path, case, h, z, model, record)
                else:
                    record = run_case(builder, root, path, case, h, z, model, record)
                (path / "model.json").write_text(json.dumps(model, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                record.update(observed="ERROR", result="ERROR", detail=f"{type(exc).__name__}: {exc}")
                (path / "exception.txt").write_text(traceback.format_exc(), encoding="utf-8")
                print(f"[ERROR] {case} h{h}z{z} {exc}", flush=True)
            metadata_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
            records.append(record)
            counts[record["result"]] += 1
            write_summary(out / "summary.csv", records)
            write_matrices(out / "matrices.txt", records, cases)
            if args.mode != "audit":
                print(f"[{record['result']}] {case} h{h}z{z}: expected={answer} observed={record['observed']} {record['detail']}", flush=True)
    print("\nSummary:", dict(counts))
    print("CSV:", out / "summary.csv")
    print("Matrices:", out / "matrices.txt")
    print("NOTE: MATCH is agreement with the supplied verdict matrix under the selected Kivi model, not a formal proof of bisimulation with native C3.")
    return 0 if counts.get("MISMATCH", 0) == counts.get("INCOMPLETE", 0) == counts.get("ERROR", 0) == 0 else 1


def run_case(builder, root, path, case, h, z, model, record):
    # A unique Kivi directory per configuration prevents cross-run PML overwriting.
    case_id = f"beek_oracle_{case.lower()}_h{h}z{z}"
    observed, pan_errors, detail = verify_with_evidence(builder, model, root, case_id, path)
    record.update(observed=observed, pan_errors=pan_errors if pan_errors is not None else "", detail=detail,
                  result="INCOMPLETE" if observed == "INCOMPLETE" else "MATCH" if observed == record["expected"] else "MISMATCH")
    return record


if __name__ == "__main__":
    sys.exit(main())
