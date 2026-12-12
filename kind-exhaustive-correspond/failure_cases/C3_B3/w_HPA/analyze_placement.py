#!/usr/bin/env python3
"""Compute descriptive C3-B snapshots; never claim a Kivi intent verdict.

Run from any directory. Inputs are immutable Kubernetes JSON snapshots captured
by kubectl_command_ice.sh. This report is NOT an assessment of transient states.
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

NODES = ("kind-worker", "kind-worker2", "kind-worker3")


def read_json(path: Path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def summarize(snapshot: Path, initial_replicas: int) -> dict:
    pods = read_json(snapshot / "pods.json").get("items", [])
    nodes = read_json(snapshot / "nodes.json").get("items", [])
    deploy = read_json(snapshot / "deployment.json")
    hpa = read_json(snapshot / "hpa.json")
    node_zone = {
        node["metadata"]["name"]: node.get("metadata", {}).get("labels", {}).get("zone")
        for node in nodes
    }
    counts = collections.Counter()
    phases = collections.Counter()
    ready_count = 0
    scheduled = 0
    unscheduled = []
    for pod in pods:
        podname = pod.get("metadata", {}).get("name", "<missing-name>")
        status = pod.get("status") or {}
        phase = status.get("phase", "Unknown")
        phases[phase] += 1
        node = (pod.get("spec") or {}).get("nodeName", "")
        if node:
            counts[node] += 1
            scheduled += 1
        else:
            unscheduled.append(podname)
        if status.get("phase") == "Running" and any(
            item.get("type") == "Ready" and item.get("status") == "True"
            for item in status.get("conditions", [])
        ):
            ready_count += 1

    zone_counts = collections.Counter()
    for node, count in counts.items():
        zone_counts[node_zone.get(node) or "<unknown-zone>"] += count
    node_values = [counts[node] for node in NODES]
    skew = max(node_values) - min(node_values)
    deploy_status = deploy.get("status") or {}
    hpa_status = hpa.get("status") or {}
    desired = hpa_status.get("desiredReplicas")
    spec = (deploy.get("spec") or {}).get("replicas")
    return {
        "capture_time": (snapshot / "capture-time.txt").read_text(encoding="utf-8").strip(),
        "counted_pods": len(pods),
        "scheduled_pods": scheduled,
        "ready_pods": ready_count,
        "unscheduled_pod_names": sorted(unscheduled),
        "pod_phases": dict(sorted(phases.items())),
        "node_pod_counts": {node: counts[node] for node in NODES},
        "zone_pod_counts": dict(sorted(zone_counts.items())),
        "node_balance_skew": skew,
        "node_balance_within_one_for_scheduled_pods": skew <= 1,
        "deployment_spec_replicas": spec,
        "deployment_ready_replicas": deploy_status.get("readyReplicas") or 0,
        "hpa_desired_replicas": desired,
        "hpa_requested_growth": (spec is not None and spec > initial_replicas),
        "deployment_all_desired_replicas_ready": (
            spec is not None and deploy_status.get("readyReplicas", 0) == spec
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-json", type=Path, required=True)
    parser.add_argument("--initial", type=Path, required=True)
    parser.add_argument("--final", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    case = read_json(args.case_json)
    expected = case["initial_replicas"]
    report = {
        "variant": case["family"],
        "case": case["case"],
        "initial_replicas_expected": expected,
        "max_replicas_expected": case["hpa_max_replicas"],
        "formal_intent": {"name": "checkBalanceNode", "maxSkew": 1},
        "interpretation": (
            "Snapshot diagnostics only. A balanced set of scheduled Pods does not "
            "establish schedulability or absence of transient balance violations."
        ),
        "initial": summarize(args.initial, expected),
        "final": summarize(args.final, expected),
    }
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
