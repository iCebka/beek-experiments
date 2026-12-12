#!/usr/bin/env bash
# C3-B: (3k-1) ready pods -> one CPU boost -> HPA up to 3k -> scheduling result.
# Uses the existing new-logging scripts unchanged.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../../.." && pwd)"
LOG_DIR="$REPO_ROOT/new-logging"
export PATH="$LOG_DIR/bin:$PATH"
cd "$SCRIPT_DIR" || exit 1

if [[ ! -f "$LOG_DIR/bin/time_function.sh" ]]; then
    echo "Missing $LOG_DIR/bin/time_function.sh (check script depth)" >&2
    exit 1
fi
if [[ ! -f "$SCRIPT_DIR/deploy_h1-app.yaml" || ! -f "$SCRIPT_DIR/case.json" || ! -f "$SCRIPT_DIR/analyze_placement.py" ]]; then
    echo "Missing Deployment, case.json or analysis script in $SCRIPT_DIR" >&2
    exit 1
fi

# The case manifest is generated and checked by sweep_c3_b.py.
PARAMS=$(python3 - "$SCRIPT_DIR/case.json" <<'PYCASE'
import json, sys
case = json.load(open(sys.argv[1], encoding="utf-8"))
k = case["pods_per_full_node"]
initial = case["initial_replicas"]
maximum = case["hpa_max_replicas"]
assert 2 <= k <= 6 and initial == 3*k-1 and maximum == 3*k
assert case["hpa_target_cpu_percent"] == 91
print(k, initial, maximum, case["family"])
PYCASE
) || exit 1
read -r K INITIAL_REPLICAS MAX_REPLICAS VARIANT <<< "$PARAMS"
PLACEMENT_POLICY="${PLACEMENT_POLICY:-zone-symmetric}"
if [[ "$PLACEMENT_POLICY" != "zone-symmetric" && "$PLACEMENT_POLICY" != "strict" ]]; then
    echo "Invalid PLACEMENT_POLICY=$PLACEMENT_POLICY" >&2
    exit 1
fi

source "$LOG_DIR/bin/time_function.sh"
START_TIME=$(date +%s)
RUN_ID=$(date -u +%Y%m%dT%H%M%SZ)
SNAPSHOT_DIR="$SCRIPT_DIR/final-snapshots/$RUN_ID"
mkdir -p "$SNAPSHOT_DIR"

cp -- "$SCRIPT_DIR/deploy_h1-app.yaml" \
      "$SNAPSHOT_DIR/deploy_h1-app.yaml" || exit 1
cp -- "$SCRIPT_DIR/case.json" "$SNAPSHOT_DIR/case.json" || exit 1

# Configurable timeouts. The HPA samples CPU periodically rather than instantly.
READY_TIMEOUT_SECONDS="${READY_TIMEOUT_SECONDS:-240}"
METRICS_TIMEOUT_SECONDS="${METRICS_TIMEOUT_SECONDS:-240}"
OBSERVE_SECONDS="${OBSERVE_SECONDS:-200}"
LOGGER_STARTED=0

update_time
fn="$SNAPSHOT_DIR/${CDT}-command-S3_w_HPA.log.csv"
printf 'command,keyword,start_cdt,start_utc,end_cdt,end_utc\n' > "$fn"

run_logged() {
    local description="$1" keyword="$2"; shift 2
    local start_cdt start_utc rc
    update_time
    start_cdt="$CDT"
    start_utc="$UTC"
    "$@"
    rc=$?
    update_time
    printf '%s,%s,%s,%s,%s,%s\n' \
        "$description" "$keyword" "$start_cdt" "$start_utc" "$CDT" "$UTC" >> "$fn"
    return "$rc"
}

save_snapshot() {
    local dest="$1"
    mkdir -p "$dest"
    date -u +'%Y-%m-%dT%H:%M:%S.%NZ' > "$dest/capture-time.txt"
    kubectl get pods -l run=h1-app -o json > "$dest/pods.json" || return 1
    kubectl get deployment h1-app -o json > "$dest/deployment.json" || return 1
    kubectl get replicasets -o json > "$dest/replicasets.json" || return 1
    kubectl get hpa h1-app -o json > "$dest/hpa.json" || return 1
    kubectl get nodes -o json > "$dest/nodes.json" || return 1
    kubectl get events --all-namespaces -o json > "$dest/events.json" || return 1
    kubectl top pods -l run=h1-app > "$dest/top-pods.txt" 2>&1 || true
}



stop_logger() {
    if (( LOGGER_STARTED )); then
        # Keep the established shutdown behavior of the logging subsystem.
        run_logged 'pkill -f logging_start.py' 'stop logging_start.py' \
            pkill -f '[l]ogging_start.py' || true
        LOGGER_STARTED=0
        sleep 5
        (
            cd "$SNAPSHOT_DIR" || exit 1
            run_logged "python3 $LOG_DIR/logging_end.py" 'end logging' \
                python3 "$LOG_DIR/logging_end.py" \
                > "$SNAPSHOT_DIR/logging-end.stdout" \
                2> "$SNAPSHOT_DIR/logging-end.stderr"
        ) || true
        #run_logged "python3 $LOG_DIR/logging_end.py" 'end logging' \
        #    python3 "$LOG_DIR/logging_end.py" || true
    fi
}

abort_run() {
    local reason="$1"
    echo "$VARIANT preparation/experiment aborted: $reason" >&2
    printf '%s\n' "$reason" > "$SNAPSHOT_DIR/abort-reason.txt"
    save_snapshot "$SNAPSHOT_DIR/aborted-state" || true
    stop_logger
    echo "Evidence saved in $SNAPSHOT_DIR" >&2
    echo 'Kubernetes resources were left in place for diagnosis.' >&2
    exit 1
}

# Avoid a previous experiment changing the initial configuration invisibly.
kubectl cluster-info >/dev/null 2>&1 || abort_run 'kubectl cannot reach the cluster'
if kubectl get deployment h1-app >/dev/null 2>&1 || \
   kubectl get hpa h1-app >/dev/null 2>&1 || \
   [[ -n "$(kubectl get replicasets,pods -l run=h1-app -o name --ignore-not-found 2>/dev/null)" ]]; then
    abort_run 'h1-app resources still exist; clean up the previous run first'
fi

# Keep the node topology used in the original C3 experiment.
run_logged 'kubectl label nodes kind-worker zone=A' 'label node' \
    kubectl label --overwrite nodes kind-worker zone=A || abort_run 'label worker zone'
run_logged 'kubectl label nodes kind-worker2 zone=A' 'label node' \
    kubectl label --overwrite nodes kind-worker2 zone=A || abort_run 'label worker2 zone'
run_logged 'kubectl label nodes kind-worker3 zone=B' 'label node' \
    kubectl label --overwrite nodes kind-worker3 zone=B || abort_run 'label worker3 zone'
run_logged 'kubectl label nodes kind-worker node=1' 'label node' \
    kubectl label --overwrite nodes kind-worker node=1 || abort_run 'label worker node'
run_logged 'kubectl label nodes kind-worker2 node=2' 'label node' \
    kubectl label --overwrite nodes kind-worker2 node=2 || abort_run 'label worker2 node'
run_logged 'kubectl label nodes kind-worker3 node=3' 'label node' \
    kubectl label --overwrite nodes kind-worker3 node=3 || abort_run 'label worker3 node'
sleep 5

check_c3_placement() {
    python3 - "$1" "$K" "$PLACEMENT_POLICY" <<'PY'
import collections, json, sys
pods = json.load(open(sys.argv[1], encoding='utf-8'))['items']
k, policy = int(sys.argv[2]), sys.argv[3]
counts = collections.Counter(p.get('spec', {}).get('nodeName', '') for p in pods)
expected_nodes = ('kind-worker', 'kind-worker2', 'kind-worker3')
ready = lambda p: p.get('status', {}).get('phase') == 'Running' and any(
    c.get('type') == 'Ready' and c.get('status') == 'True'
    for c in p.get('status', {}).get('conditions', []))
base = (len(pods) == 3*k-1 and all(ready(p) for p in pods)
        and counts[expected_nodes[2]] == k
        and not any(name not in expected_nodes for name in counts))
if policy == 'strict':
    valid = base and (counts[expected_nodes[0]], counts[expected_nodes[1]]) == (k, k-1)
else:
    valid = base and sorted((counts[expected_nodes[0]], counts[expected_nodes[1]])) == [k-1, k]
print(f'Initial pod placement: {dict(counts)} | k={k} | policy={policy} | valid={valid}')
sys.exit(0 if valid else 1)
PY
}


# Build the modeled initial state without using the default scheduler for those
# initial bindings. The default scheduler alone may not be able to construct
# (k,k-1,k) under the case's strict zone skew. The real experiment begins only
# AFTER all workers are uncordoned, all pods are ready, and HPA is created.
# Save the explicit preparation intervention as auditable evidence.
prepare_initial_state() {
    python3 - "$SCRIPT_DIR/case.json" "$SCRIPT_DIR/deploy_h1-app.yaml" \
      "$SNAPSHOT_DIR" <<'PYPREP'
import datetime
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

case_path, deployment_path, evidence_dir = map(Path, sys.argv[1:])
case = json.loads(case_path.read_text())
k = int(case['pods_per_full_node'])
initial = 3 * k - 1
nodes = ['kind-worker', 'kind-worker2', 'kind-worker3']
target = dict(zip(nodes, [k, k-1, k]))
assert 2 <= k <= 6 and int(case['initial_replicas']) == initial
assert case['initial_node_pod_counts'] == [k, k-1, k]
assert sum(target.values()) == initial
report_path = evidence_dir / 'initial-placement-preparation.json'
report = {
    'method': 'explicit_pod_binding_under_temporary_cordon',
    'initial_replicas': initial, 'node_targets': target,
    'warning': ('Initial pods are bound via Kubernetes Binding API, not placed by '
                'the default scheduler. This establishes a controlled initial '
                'condition; it does not prove that this condition is reachable '
                'from a clean Deployment under the case constraints.'),
    'actions': [], 'status': 'started',
}
changed_nodes = []

def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()

def action(event, **fields):
    report['actions'].append({'at_utc': now(), 'event': event, **fields})
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')

def kubectl(*args, input_data=None, timeout=35):
    command = ['kubectl', *map(str, args)]
    result = subprocess.run(command, input=input_data, text=True,
                            capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{' '.join(command)}: {result.stderr.strip()} "
                           f"{result.stdout.strip()}")
    return result.stdout

def getjson(*args):
    return json.loads(kubectl('get', *args, '-o', 'json'))

def pods():
    return getjson('pods', '-n', 'default', '-l', 'run=h1-app')['items']

def sigterm(_signum, _frame):
    raise InterruptedError('SIGTERM: restore any cordoned nodes')

signal.signal(signal.SIGTERM, sigterm)
failed = False
try:
    context = kubectl('config', 'current-context').strip()
    if not context.startswith('kind-'):
        raise RuntimeError(f'Refusing manual binding outside kind: {context}')
    if kubectl('get', 'hpa', 'h1-app', '-o', 'name', '--ignore-not-found').strip():
        raise RuntimeError('HPA must not exist during initial placement')
    if kubectl('get', 'deploy', 'h1-app', '-o', 'name', '--ignore-not-found').strip():
        raise RuntimeError('Deployment already exists before initial placement')
    node_data = getjson('nodes')['items']
    lookup = {n['metadata']['name']: n for n in node_data}
    for name in nodes:
        node = lookup[name]
        if node['spec'].get('unschedulable'):
            raise RuntimeError(f'{name} was cordoned before this run; refusing to change it')
        if not any(x['type'] == 'Ready' and x['status'] == 'True'
                   for x in node['status']['conditions']):
            raise RuntimeError(f'{name} is not Ready')
        labels = node['metadata'].get('labels', {})
        if labels.get('node') != str(nodes.index(name)+1):
            raise RuntimeError(f'{name} missing expected node label')
        if labels.get('zone') != ('B' if name == nodes[2] else 'A'):
            raise RuntimeError(f'{name} missing expected zone label')

    report['preparation_start_utc'] = now()
    for name in nodes:
        kubectl('cordon', name)
        changed_nodes.append(name)
        action('cordon', node=name)

    kubectl('apply', '-f', deployment_path)
    action('apply_deployment')
    deadline = time.monotonic() + 90
    while True:
        existing = pods()
        if len(existing) == initial:
            break
        if len(existing) > initial:
            raise RuntimeError('More pods than expected while preparing the baseline')
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Timed out waiting for {initial} initial pods; found {len(existing)}')
        time.sleep(2)
    if any(p['spec'].get('nodeName') or p['metadata'].get('deletionTimestamp') for p in existing):
        raise RuntimeError('An initial pod was already scheduled or terminating; cannot safely bind')

    # Stable deterministic mapping of ReplicaSet-generated pod names to nodes.
    # No change to spec.nodeSelector, spec.affinity, or topologySpreadConstraints.
    ordered_pods = sorted(existing, key=lambda p: p['metadata']['name'])
    placements = [name for name in nodes for _ in range(target[name])]
    for pod, node in zip(ordered_pods, placements):
        name = pod['metadata']['name']
        binding = {
            'apiVersion': 'v1', 'kind': 'Binding',
            'metadata': {'name': name, 'namespace': 'default'},
            'target': {'apiVersion': 'v1', 'kind': 'Node', 'name': node},
        }
        kubectl('create', '--raw', f'/api/v1/namespaces/default/pods/{name}/binding',
                '-f', '-', input_data=json.dumps(binding))
        action('manual_binding', pod=name, node=node)
    action('all_bindings_issued', count=initial)
except BaseException as exc:
    failed = True
    report['error'] = f'{type(exc).__name__}: {exc}'
    print(f'Initial placement failed: {exc}', file=sys.stderr)
finally:
    # Always reopen workers (including when a binding fails or SIGINT occurs).
    for name in reversed(changed_nodes):
        try:
            kubectl('uncordon', name)
            action('uncordon', node=name)
        except Exception as exc:
            failed = True
            action('uncordon_failed', node=name, error=str(exc))
    if not failed:
        try:
            current = {n['metadata']['name']: n for n in getjson('nodes')['items']}
            for name in nodes:
                obj = current[name]
                if obj['spec'].get('unschedulable'):
                    raise RuntimeError(f'{name} remains cordoned after preparation')
                if not any(c.get('type') == 'Ready' and c.get('status') == 'True'
                           for c in obj['status']['conditions']):
                    raise RuntimeError(f'{name} not Ready after preparation')
            action('worker_nodes_restored_and_ready')
        except Exception as exc:
            failed = True
            action('node_recovery_verification_failed', error=str(exc))
    report['preparation_end_utc'] = now()
    report['status'] = 'failed' if failed else 'bindings_issued_and_nodes_restored'
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')

if failed:
    sys.exit(1)
PYPREP
}

run_logged 'explicit initial placement via Binding API' 'prepare initial placement' \
    prepare_initial_state || abort_run 'cannot construct controlled initial state'

# All initial pods must be ready, and the scheduler must again have all three
# worker nodes available before the experimental autoscaling phase begins.
run_logged "kubectl rollout status deployment/h1-app --timeout=${READY_TIMEOUT_SECONDS}s" \
    'wait prepared replicas ready' \
    kubectl rollout status deployment/h1-app --timeout="${READY_TIMEOUT_SECONDS}s" \
    || abort_run 'manually bound initial replicas failed readiness'

kubectl get pods -l run=h1-app -o json > "$SNAPSHOT_DIR/check-initial-pods.json" \
    || abort_run 'cannot inspect prepared pods'
check_c3_placement "$SNAPSHOT_DIR/check-initial-pods.json" \
    || abort_run 'prepared placement does not equal (k,k-1,k)'

# First snapshot is BEFORE HPA creation, and includes the preparation evidence.
mkdir -p "$SNAPSHOT_DIR/pre-hpa"
kubectl get pods -l run=h1-app -o json > "$SNAPSHOT_DIR/pre-hpa/pods.json" \
    || abort_run 'cannot save prepared pods'
kubectl get deployment h1-app -o json > "$SNAPSHOT_DIR/pre-hpa/deployment.json" \
    || abort_run 'cannot save prepared deployment'
kubectl get nodes -o json > "$SNAPSHOT_DIR/pre-hpa/nodes.json" \
    || abort_run 'cannot save prepared nodes'
kubectl get events --all-namespaces -o json > "$SNAPSHOT_DIR/pre-hpa/events.json" \
    || abort_run 'cannot save preparation events'

run_logged "kubectl autoscale deployment h1-app --cpu-percent=91 --min=$INITIAL_REPLICAS --max=$MAX_REPLICAS" 'deploy autoscaler' \
    kubectl autoscale deployment h1-app --cpu-percent=91 --min="$INITIAL_REPLICAS" --max="$MAX_REPLICAS" \
    || abort_run 'create HPA'
sleep 5

update_time
LOGGER_START_CDT="$CDT"
LOGGER_START_UTC="$UTC"
(
    cd "$SNAPSHOT_DIR" || exit 1
    exec python3 "$LOG_DIR/logging_start.py"
) > "$SNAPSHOT_DIR/logging-start.stdout" \
  2> "$SNAPSHOT_DIR/logging-start.stderr" &
# python3 "$LOG_DIR/logging_start.py" \
#    > "$SNAPSHOT_DIR/logging-start.stdout" \
 #   2> "$SNAPSHOT_DIR/logging-start.stderr" &
LOGGER_PID=$!
LOGGER_STARTED=1
update_time
printf '%s,%s,%s,%s,%s,%s\n' \
    "python3 $LOG_DIR/logging_start.py" 'start logging' \
    "$LOGGER_START_CDT" "$LOGGER_START_UTC" "$CDT" "$UTC" >> "$fn"
echo "Logging started (PID $LOGGER_PID)"

# Prepared placement was verified before HPA creation.

# 3. A snapshot of the INITIAL state must predate any HPA scale-up.
#    Kivi starts with (k, k-1, k), then the CPU event. Kubernetes may
#    already rescale before our controlled CPU event; that is an observable
#    scheduling experiment, NOT an infrastructure failure.
save_snapshot "$SNAPSHOT_DIR/initial-state" || abort_run 'cannot save initial snapshot'
check_c3_placement "$SNAPSHOT_DIR/initial-state/pods.json" \
    || abort_run 'initial placement changed before first snapshot'

record_stimulus() {
    local mode="$1" pod="${2:-}"
    python3 - "$SNAPSHOT_DIR/stimulus.json" "$mode" "$pod" \
        "$SNAPSHOT_DIR/check-hpa.json" "$SNAPSHOT_DIR/check-deployment.json" <<'PYRECORD'
import datetime, json, sys
path, mode, pod, hpa_path, deploy_path = sys.argv[1:]
hpa = json.load(open(hpa_path, encoding='utf-8'))
deploy = json.load(open(deploy_path, encoding='utf-8'))
record = {
    'mode': mode,
    'boost_applied': mode == 'cpu_boost',
    'boost_pod': pod if mode == 'cpu_boost' else None,
    'detected_or_applied_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'hpa_desired_at_gate': (hpa.get('status') or {}).get('desiredReplicas'),
    'deployment_desired_at_gate': (deploy.get('spec') or {}).get('replicas'),
    'note': ('HPA scale-up preceded any manual CPU boost; no boost was issued.'
             if mode == 'early_hpa_scale' else 'CPU boost command executed.'),
}
for metric in ((hpa.get('status') or {}).get('currentMetrics') or []):
    resource = metric.get('resource') or {}
    if metric.get('type') == 'Resource' and resource.get('name') == 'cpu':
        record['hpa_cpu_utilization_at_gate_percent'] = (resource.get('current') or {}).get('averageUtilization')
        break
with open(path, 'w', encoding='utf-8') as stream:
    json.dump(record, stream, indent=2, sort_keys=True)
    stream.write('\n')
PYRECORD
}

STABLE_SAMPLES=0
EARLY_HPA_SCALE=0
METRICS_DEADLINE=$((SECONDS + METRICS_TIMEOUT_SECONDS))
while (( SECONDS < METRICS_DEADLINE )); do
    kubectl get hpa h1-app -o json > "$SNAPSHOT_DIR/check-hpa.json" \
        || abort_run 'cannot inspect HPA'
    kubectl get deployment h1-app -o json > "$SNAPSHOT_DIR/check-deployment.json" \
        || abort_run 'cannot inspect Deployment'

    METRIC_RESULT=$(python3 - "$SNAPSHOT_DIR/check-hpa.json" \
        "$SNAPSHOT_DIR/check-deployment.json" "$INITIAL_REPLICAS" "$MAX_REPLICAS" <<'PYGATE'
import json, sys
hpa = json.load(open(sys.argv[1], encoding='utf-8'))
deploy = json.load(open(sys.argv[2], encoding='utf-8'))
initial, maximum = int(sys.argv[3]), int(sys.argv[4])
hpa_status = hpa.get('status') or {}
deploy_status = deploy.get('status') or {}
current = None
for metric in hpa_status.get('currentMetrics') or []:
    resource = metric.get('resource') or {}
    if metric.get('type') == 'Resource' and resource.get('name') == 'cpu':
        current = (resource.get('current') or {}).get('averageUtilization')
        break
spec = (deploy.get('spec') or {}).get('replicas')
ready = deploy_status.get('readyReplicas') or 0
desired = hpa_status.get('desiredReplicas')
print(f'cpu={current} deploy={spec} ready={ready} hpa_desired={desired}', file=sys.stderr)
if spec == maximum or (spec == initial and desired == maximum):
    print('EARLY_SCALE')
elif spec != initial or desired not in (None, 0, initial):
    print('UNEXPECTED_CHANGE')
elif current is not None and 85 <= current <= 98 and ready == initial and desired == initial:
    print('STABLE')
else:
    print('WAIT')
PYGATE
    ) || abort_run 'failed to parse HPA or Deployment metrics'

    if [[ "$METRIC_RESULT" == 'EARLY_SCALE' ]]; then
        EARLY_HPA_SCALE=1
        echo "HPA requested $MAX_REPLICAS replicas BEFORE the CPU boost. Recording an early_hpa_scale run." >&2
        cp -- "$SNAPSHOT_DIR/check-hpa.json" "$SNAPSHOT_DIR/early-hpa.json" || abort_run 'save early HPA'
        cp -- "$SNAPSHOT_DIR/check-deployment.json" "$SNAPSHOT_DIR/early-deployment.json" || abort_run 'save early Deployment'
        record_stimulus early_hpa_scale || abort_run 'record early HPA trigger'
        break
    fi
    if [[ "$METRIC_RESULT" == 'UNEXPECTED_CHANGE' ]]; then
        abort_run 'HPA/Deployment changed to an unexpected replica count during warmup'
    fi
    if [[ "$METRIC_RESULT" == 'STABLE' ]]; then
        STABLE_SAMPLES=$((STABLE_SAMPLES + 1))
    else
        STABLE_SAMPLES=0
    fi
    if (( STABLE_SAMPLES >= 3 )); then
        break
    fi
    sleep 15
done

if (( EARLY_HPA_SCALE )); then
    # The desired Kubernetes behavior (including Pending pods) is observed
    # without mislabeling it as a boost-triggered run.
    echo "No CPU boost applied. Observing HPA and scheduler for $OBSERVE_SECONDS seconds."
else
    if (( STABLE_SAMPLES < 3 )); then
        abort_run 'no stable HPA CPU baseline (85-98%) within timeout; inspect metrics'
    fi

    # Refresh the baseline immediately before the controlled intervention.
    save_snapshot "$SNAPSHOT_DIR/initial-state" || abort_run 'cannot refresh initial snapshot'
    check_c3_placement "$SNAPSHOT_DIR/initial-state/pods.json" \
        || abort_run 'initial placement changed while waiting for stable HPA metrics'

    # Prefer a pod on node 1, matching the location of CPU Change in Kivi.
    POD=$(python3 - "$SNAPSHOT_DIR/initial-state/pods.json" <<'PYPOD'
import json, sys
pods = json.load(open(sys.argv[1], encoding='utf-8'))['items']
names = sorted(p['metadata']['name'] for p in pods
               if p.get('spec', {}).get('nodeName') == 'kind-worker')
print(names[0] if names else '')
PYPOD
    )
    [[ -n "$POD" ]] || abort_run 'no pod on kind-worker for the CPU stimulus'

    printf '%s\n' "$POD" > "$SNAPSHOT_DIR/boost-pod.txt"
    date -u +'%Y-%m-%dT%H:%M:%S.%NZ' > "$SNAPSHOT_DIR/boost-command-start-utc.txt"
    run_logged "kubectl exec $POD -- python /app/app.py boost" 'CPU Change boost' \
        kubectl exec "$POD" -- python /app/app.py boost \
        || abort_run 'CPU boost command failed'
    date -u +'%Y-%m-%dT%H:%M:%S.%NZ' > "$SNAPSHOT_DIR/boost-command-end-utc.txt"
    record_stimulus cpu_boost "$POD" || abort_run 'record CPU boost'
    echo "CPU boost applied to $POD. Observing HPA and scheduler for $OBSERVE_SECONDS seconds."
fi

# The scheduling outcome is evidence, not a prerequisite for completion.
# In particular, Pending and FailedScheduling are valid terminal observations.
sleep "$OBSERVE_SECONDS"

# Preserve the same final snapshot file layout as the previous experiment.
save_snapshot "$SNAPSHOT_DIR" || abort_run 'cannot save final snapshot'
python3 "$SCRIPT_DIR/analyze_placement.py" \
    --case-json "$SCRIPT_DIR/case.json" \
    --initial "$SNAPSHOT_DIR/initial-state" \
    --final "$SNAPSHOT_DIR" \
    --output "$SNAPSHOT_DIR/placement-analysis.json" \
    || abort_run 'cannot analyze placement snapshots'
stop_logger
sleep 10

# Cleanup only after recording the result. On an abort, retain the cluster.
run_logged 'kubectl delete deploy/h1-app' 'delete h1-app deployment' \
    kubectl delete deploy/h1-app || echo 'Warning: failed deleting Deployment' >&2
sleep 1
run_logged 'kubectl delete hpa/h1-app' 'delete hpa' \
    kubectl delete hpa/h1-app || echo 'Warning: failed deleting HPA' >&2
sleep 1

for node in kind-worker kind-worker2 kind-worker3; do
    run_logged "kubectl label nodes $node zone-" 'remove node label' \
        kubectl label --overwrite nodes "$node" zone- || true
    run_logged "kubectl label nodes $node node-" 'remove node label' \
        kubectl label --overwrite nodes "$node" node- || true
done

DURATION=$(($(date +%s) - START_TIME))
printf 'total_runtime,%s\n' "$DURATION" >> "$fn"

echo "Files generated in this run:"
ls -lah "$SNAPSHOT_DIR"

printf '%s run finished. Duration: %s s\nSnapshot: %s\nCommand log: %s\n' \
    "$VARIANT" "$DURATION" "$SNAPSHOT_DIR" "$fn"