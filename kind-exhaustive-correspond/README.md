# Exhaustive correspondence experiments (Kind)

Part of *Counterexample-Guided Inductive Synthesis for Cluster Management*. The [formal experiments](../formal-exhaustive-verifications/) establish the verification outcomes for 216 configurations of the C3 family. Here, the same `(h,z)` assignments are evaluated in Kubernetes to examine whether the modeled HPA scale-up and scheduling failures correspond to observed cluster behavior. C3 is named `C3_pure` in this directory.

## Cases and results

Each run prepares three workers in two zones, starts with the required Pod placement and uses CPU consumption to stimulate the HPA to request one additional replica. For C3_Bk, the runner temporarily cordons the workers and binds the initial Pods to obtain `(k,k-1,k)`; it uncordons them before creating the HPA. The two workers in zone A are interchangeable for initial placement. B variants prefer zone B with affinity weight 5.

The HPA target is 91%, with a CPU request of 100m per Pod. CPU values below are workload targets, not measured utilization.

| Family | Replicas | Normal CPU | Boost CPU | CPU limit | PASS | S | B |
| --- | --- | --- | --- | --- | ---: | ---: | ---: |
| C3_pure | 5 → 6 | 97m | 125m | 250m | 35 | 1 | 0 |
| C3_B2 | 5 → 6 | 90m | 240m | 250m | 5 | 1 | 30 |
| C3_B3 | 8 → 9 | 90m | 250m | 500m | 4 | 2 | 30 |
| C3_B4 | 11 → 12 | 90m | 310m | 500m | 3 | 3 | 30 |
| C3_B5 | 14 → 15 | 90m | 370m | 500m | 2 | 4 | 30 |
| C3_B6 | 17 → 18 | 90m | 430m | 500m | 1 | 5 | 30 |
| Total | | | | | **50** | **16** | **150** |

The historical endpoint classifications agree with both formal experiments for all 216 assignments. S denotes an observed scheduling violation, B a node-balance violation, and PASS the absence of applicable violations at the observed endpoint.

## Repository contents

| Path | Contents |
| --- | --- |
| `cluster_yaml/`, `environment/` | Kind manifest and reference Kind/kubectl binaries. |
| `install_metrics_server.sh` | Metrics Server installation. |
| `beek-cpu-workload/` | CPU workload source and Dockerfile. |
| `failure_cases/` | Sweep scripts, base manifests and locally generated campaign outputs. Four reference reproductions are available through GitHub Releases. |
| `new-logging/` | Periodic collectors and final log collection. |
| `scripts/` | Offline analysis and comparison. |
| `reports/` | Historical and reproduction reports. |
| `results/` | Original raw evidence, distributed through GitHub Releases. |

### Historical data

The historical raw evidence (approximately 32 GiB) and four reference
reproductions are distributed as GitHub Release assets.

From this directory, restore the complete Kind dataset with:

```bash
../scripts/download_artifacts.sh kind-exhaustive-correspond
```

The installer downloads the archives, verifies their SHA-256 checksums,
and restores the original directory structure. Multipart archives are
reassembled automatically when applicable.

The historical archives are installed under `results/`, while the four
reference reproductions are restored under the corresponding directories
in `failure_cases/`.

Existing output directories are not overwritten. The installer skips an
archive when all its destination entries already exist, even if they
are empty; this does not verify that the evidence has been restored.
Move conflicting output directories aside before restoring the reference
reproductions, and restore them before starting new campaigns.

The Kind group restores all six historical families and both reference
reproduction archives. For a smaller selection, copy the installer,
`artifacts-manifest.tsv`, `SHA256SUMS` and `artifacts-base-url.txt` into a
separate workspace (keeping the installer under `scripts/`) and retain
only the desired rows in the copied manifest. Keep the original manifest
and checksums unchanged.

Allow sufficient disk space for both the downloaded archives and the
extracted data. New executions do not require the historical archives.

The bundled `reports/originals/runs.csv`, `runs.json` and `summary.txt`
contain the derived observations for all 216 historical runs. The raw
Kind archives are not required for the formal-verdict comparison when
these reports are used.

| Family | Original campaign ID |
| --- | --- |
| C3_pure | `20261114T183158Z-fc3b8a` |
| C3_B2 | `20261115T030922Z-e77260` |
| C3_B3 | `20261120T013203Z-13b45e` |
| C3_B4 | `20261115T090126Z-9131f1` |
| C3_B5 | `20261115T155922Z-585dd9` |
| C3_B6 | `20261115T224206Z-fa8856` |

## Reproduction

Run from `kind-exhaustive-correspond/` on Linux amd64 (Development was done using Fedora 44). Install the following requirements before starting the experiments.

| Component | Reference version |
| --- | --- |
| Docker | 29.9.3 |
| Kind | v0.17.0 |
| Kubernetes / `kindest/node` | v1.24.7 |
| kubectl | v1.24.17 |
| Metrics Server | v0.6.2 |
| Python | Python 3 |
| `bc` | Required by the logging scripts |

Docker must be accessible without `sudo`. The Kind manifest pins the node image, and Metrics Server is installed in Step 2. No Beek or Z3 installation is required. On Fedora, install `bc` with `sudo dnf install bc` if `command -v bc` fails.

### Step 1. Prepare the environment

The following inotify limits were needed during development. They may not be necessary on every host, but we recommend setting them before starting Kind in the experiment session:

```bash
sudo sysctl -w fs.inotify.max_user_watches=655360
sudo sysctl -w fs.inotify.max_user_instances=1280
```

These settings apply to the host until reboot or until changed again. If your existing limits are higher, retain them.

### Step 2. Create the cluster

Use a dedicated cluster named `kind`, with no other workloads in `default`. The runners remove application resources and node labels and clear selected logs. Do not run them concurrently or against a shared cluster.

```bash
kind create cluster --name kind --config cluster_yaml/three_node_cluster.yaml
kubectl config use-context kind-kind
bash install_metrics_server.sh
kubectl -n kube-system patch deployment metrics-server --type=json \
    -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s
kubectl get nodes
kubectl top nodes
kubectl get deployment,hpa,replicasets,pods -n default
```

Apply the TLS patch once on the new cluster; it disables kubelet certificate verification for this test setup. Proceed when all four nodes are Ready, metrics are available and `default` has no application resources.

The original logging subsystem calls `/rm_scheduler_log.sh` inside the
`kind-control-plane` container through `new-logging/bin/clear_scheduler_log.sh`.
Prepare the bundled helper on the dedicated cluster if it is not already
installed:

```bash
if ! docker exec kind-control-plane test -x /rm_scheduler_log.sh; then
    test -f new-logging/bin/rm_scheduler_log.sh &&
        docker cp new-logging/bin/rm_scheduler_log.sh kind-control-plane:/rm_scheduler_log.sh &&
        docker exec kind-control-plane chmod +x /rm_scheduler_log.sh
fi
docker exec kind-control-plane test -x /rm_scheduler_log.sh
```

The final check must succeed. Repeat this setup after recreating the cluster.

The experiment manifests specify `icebka/beek-cpu-workload:0.1.0` with `imagePullPolicy: IfNotPresent`. The runner applies the Deployment, and Kubernetes pulls the image if it is not already available on the worker. No manual image loading into Kind is required when the registry image is available.

The workload source is provided in [`beek-cpu-workload/`](beek-cpu-workload/). To build it locally (optional):

```bash
docker build -t icebka/beek-cpu-workload:0.1.0 beek-cpu-workload/
```

### Step 3. Prepare and run selected cases

```bash
python3 failure_cases/C3_pure/sweep_c3_pure.py --prepare --dry-run
for k in {2..6}; do
    python3 "failure_cases/C3_B$k/sweep_c3_b.py" --prepare --dry-run
done
```

The dry runs check all 216 configurations without contacting Kubernetes. Run four representative assignments covering all three outcome classes:

```bash
export READY_TIMEOUT_SECONDS=240 METRICS_TIMEOUT_SECONDS=240
export OBSERVE_SECONDS=200 PLACEMENT_POLICY=zone-symmetric
python3 failure_cases/C3_pure/sweep_c3_pure.py \
    --cases h1z1,h2z2 --campaign-id repeat-c3
python3 failure_cases/C3_B6/sweep_c3_b.py \
    --cases h2z2,h1z6 --campaign-id repeat-b6
```

The observation window is 200 seconds after the CPU boost or, where admitted, early HPA scale-up. C3 waits for three stable HPA samples at 95–100% and aborts if the HPA scales before the CPU boost. B variants use 85–98% and record `early_hpa_scale` if growth occurs before boosting.

If C3 aborts during warmup, retain and inspect its ledger, snapshots and
HPA events before cleaning up. On the dedicated `kind` cluster only,
remove the experimental workloads and wait for their Pods to terminate:

```bash
kubectl --context kind-kind -n default delete hpa --all --ignore-not-found
kubectl --context kind-kind -n default delete deployment --all --ignore-not-found
kubectl --context kind-kind -n default get deployment,hpa,replicasets,pods
```

Wait until the application resources are gone, verify that the workers
are Ready and uncordoned, and resume with the same campaign ID and
runner settings:

```bash
python3 failure_cases/C3_pure/sweep_c3_pure.py \
    --resume --campaign-id repeat-c3
```

Do not count the aborted attempt as a completed protocol run or change
the warmup conditions to force completion.

### Step 4. Run the full sweep

```bash
(
    set -e
    export READY_TIMEOUT_SECONDS=240 METRICS_TIMEOUT_SECONDS=240
    export OBSERVE_SECONDS=200 PLACEMENT_POLICY=zone-symmetric
    python3 failure_cases/C3_pure/sweep_c3_pure.py --all --repetitions 1 --campaign-id repeat-full
    for k in {2..6}; do
        python3 "failure_cases/C3_B$k/sweep_c3_b.py" --all --repetitions 1 --campaign-id repeat-full
    done
)
```

New runs are stored in `failure_cases/`. Use unused campaign IDs for independent runs. To resume an interrupted campaign, inspect its evidence, restore a clean cluster state and invoke the same sweep script with `--resume --campaign-id repeat-full` (without `--all`, `--cases` or `--repetitions`).

## Reading the results

A campaign contains `campaign.json` and `runs.jsonl` in `<family>/campaigns/<id>/`. Each ledger entry identifies a snapshot under `<family>/h<h>z<z>/final-snapshots/<run_id>/`.

| Snapshot file | Evidence |
| --- | --- |
| `initial-state/` | Prepared Pod placement and initial Kubernetes objects. |
| `deployment.json`, `hpa.json` | Final requested replica count and HPA state. |
| `pods.json`, `nodes.json` | Pod readiness, scheduling conditions, placement and topology. |
| `events.json` | HPA rescaling and scheduling events. |
| `stimulus.json` (B variants), `boost-pod.txt`, boost timestamps | CPU intervention and timing, when applicable. |
| `placement-analysis.json` (B variants) | Initial/final placement and node skew. |
| `orchestrator-run.json` | Completion status and snapshot provenance. |
| `*-get*.log.*`, `*-top*.log.csv`, `*-describe*.log.txt`, scheduler/kubelet logs | Monitoring and diagnostic evidence. |

The collectors sample independently, approximately once per second. The original logging scripts are retained as used in the experiments. If collection takes longer than the nominal sampling interval, some scripts may report `sleep` errors; inspect the timestamps and missing samples rather than assuming a uniform interval. The analyzer checks the prepared state, the HPA/Deployment scale-up and the identity of the additional Pod. A completed runner is not necessarily a successful scheduling outcome.

| Observed class | Endpoint criterion |
| --- | --- |
| S | New Pod is Pending, unassigned and `PodScheduled=False` (`Unschedulable`). Inspect its `FailedScheduling` event for the rejection reason. |
| B | Additional Pod scheduled, with final worker Pod-count skew greater than one (B variants). |
| PASS | All requested Pods Ready, with skew at most one when balance applies. |
| INCONCLUSIVE | Required initial state, scale-up or endpoint evidence not established. |

The analyzer records `not_exercised_full_placement` for balance when the additional Pod remains unassigned and `not_applicable` for C3. Preparation events are distinguished from events of the new Pod by UID.

Four reference reproductions available through the artifact installer illustrate the classifications:

| Configuration | Final placement | Ready / requested | Class |
| --- | --- | --- | --- |
| C3_pure/h1z1 | (1,2,2) | 5/6 | S |
| C3_pure/h2z2 | (2,2,2) | 6/6 | PASS |
| C3_B6/h2z2 | (6,5,7) | 18/18 | B |
| C3_B6/h1z6 | (6,6,6) | 18/18 | PASS |

## Reports and comparison

The analysis scripts use Python's standard library and do not require a running cluster.

### Generate reports

After restoring the external archive, regenerate the historical observations:

```bash
python3 scripts/analyze_results.py originals --output reports/originals-check
```

Expected: 216 completed runs. After restoring the reference reproductions, analyze them with:

```bash
python3 scripts/analyze_results.py campaign failure_cases/C3_pure reproduction-test-c3 \
    --output reports/included-c3
python3 scripts/analyze_results.py campaign failure_cases/C3_B6 reproduction-test-b6 \
    --output reports/included-b6
```

Replace the campaign IDs with `repeat-c3` and `repeat-b6` for the new selected runs, and use different output directories. For a full reproduction:

```bash
for family in C3_pure C3_B{2..6}; do
    python3 scripts/analyze_results.py campaign "failure_cases/$family" repeat-full \
        --output "reports/reproduced-new/$family" || break
done
```

Each report contains `runs.csv`, `runs.json` and `summary.txt`. The analyzer reports missing campaign slots and returns nonzero for incomplete or invalid evidence. For a single run, use `analyze_results.py run <snapshot>`.

### Kind vs formal verification

Restore the formal reference artifacts before running these comparisons:

```bash
../scripts/download_artifacts.sh formal-exhaustive-verifications
```

The formal experiments compare the two model constructors and verify the same repair space. This comparison tests whether the classifications derived from the actual cluster observations correspond to the verdicts recorded by both formal experiments, rather than comparing Kind directly with the manually derived rules.

```bash
python3 scripts/compare_with_formal.py reports/originals/runs.csv \
    --require-complete --output reports/formal-originals
python3 scripts/compare_with_formal.py reports/included-{c3,b6}/runs.csv \
    --output reports/formal-included
```

The first command uses the bundled historical report; use `reports/originals-check/runs.csv` to compare observations regenerated from the raw archive. For the complete new sweep:

```bash
python3 scripts/compare_with_formal.py reports/reproduced-new/*/runs.csv \
    --require-complete --output reports/formal-new
```

Expected: 216 matches for the full sweep, four for the included runs. The comparator reads the native `../formal-exhaustive-verifications/kivi-case-generator/reports/originals/summary.csv` and YAML `../formal-exhaustive-verifications/yaml-input/results/summary.csv`. Override them with `--native` and `--yaml` to use other formal reports. It maps the observed endpoint labels to PASS/S/B by `(case,h,z)`, reporting `MATCH`, `DIFFERENCE`, `INCONCLUSIVE` or `MISSING` in `correspondence.csv` and `correspondence.txt`. For selected runs omit `--require-complete`.

### New Kind vs historical Kind

This comparison requires the historical raw artifacts restored by the artifact installer. It checks the experimental inputs and observed states of two campaigns of the same family. For the included C3 and B6 runs:

```bash
python3 scripts/compare_reproductions.py \
    results/C3_pure 20261114T183158Z-fc3b8a \
    failure_cases/C3_pure reproduction-test-c3
python3 scripts/compare_reproductions.py \
    results/C3_B6 20261115T224206Z-fa8856 \
    failure_cases/C3_B6 reproduction-test-b6
```

For the full sweep:

```bash
while read -r family original; do
    python3 scripts/compare_reproductions.py \
        "results/$family" "$original" "failure_cases/$family" repeat-full \
        --output "reports/comparison-new/$family"
done <<'EOF'
C3_pure 20261114T183158Z-fc3b8a
C3_B2 20261115T030922Z-e77260
C3_B3 20261120T013203Z-13b45e
C3_B4 20261115T090126Z-9131f1
C3_B5 20261115T155922Z-585dd9
C3_B6 20261115T224206Z-fa8856
EOF
```

 The comparator pairs configurations and repetition numbers within the smaller declared campaign (union for equally sized campaigns). It reports incomplete selected runs and counts extra slots outside the scope. The output is `comparison.csv`, `comparison.json` and `comparison.txt` under `reports/comparison/`.

A strict `MATCH` requires matching source hashes, YAML, runner settings, image identity, stimulus mode, admissible initial states (allowing zone-A symmetry), exact final states and intent observations. The four reference reproductions previously matched their historical counterparts.

### Variability

HPA metrics, scheduling order, Pod identities, timings and intermediate states may vary. A different final placement or stimulus mode may fail the strict historical comparison while still matching the formal verdict; inspect the individual checks. A different verdict requires examination of the prepared state, HPA decision, Pod condition and events. The formal comparison concerns the scale-up and observed endpoint, not all Kubernetes executions or transient states. Z3 is not involved.

## Acknowledgments

The infrastructure adapts [k8s-failure-reproduction](https://github.com/gangmuk/k8s-failure-reproduction) (Gangmuk Lim, 2024), including the logging subsystem and experiment runners. The CPU workload and specific routines for experiments C3_BX were developed for these experiments.
