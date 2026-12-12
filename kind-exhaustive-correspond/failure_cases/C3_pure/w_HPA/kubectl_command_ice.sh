#!/usr/bin/env bash
# C3: five ready pods -> CPU boost in one pod -> HPA 5-to-6 -> scheduling result.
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
if [[ ! -f "$SCRIPT_DIR/deploy_h1-app.yaml" ]]; then
    echo "Missing $SCRIPT_DIR/deploy_h1-app.yaml" >&2
    exit 1
fi

source "$LOG_DIR/bin/time_function.sh"
START_TIME=$(date +%s)
RUN_ID=$(date -u +%Y%m%dT%H%M%SZ)
SNAPSHOT_DIR="$SCRIPT_DIR/final-snapshots/$RUN_ID"
mkdir -p "$SNAPSHOT_DIR"

cp -- "$SCRIPT_DIR/deploy_h1-app.yaml" \
      "$SNAPSHOT_DIR/deploy_h1-app.yaml" || exit 1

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
    echo "C3 preparation/experiment aborted: $reason" >&2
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
   kubectl get hpa h1-app >/dev/null 2>&1; then
    abort_run 'h1-app Deployment or HPA already exists; clean up the previous run first'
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

# deploy_h1-app.yaml must contain only the Deployment, not a second HPA.
run_logged 'kubectl apply -f deploy_h1-app.yaml' 'apply h1-app deployment' \
    kubectl apply -f deploy_h1-app.yaml || abort_run 'apply Deployment'
sleep 5
run_logged 'kubectl autoscale deployment h1-app --cpu-percent=91 --min=5 --max=6' 'deploy autoscaler' \
    kubectl autoscale deployment h1-app --cpu-percent=91 --min=5 --max=6 || abort_run 'create HPA'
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

# 1. Five ready replicas must be created before the stimulus.
run_logged "kubectl rollout status deployment/h1-app --timeout=${READY_TIMEOUT_SECONDS}s" 'wait initial readiness' \
    kubectl rollout status deployment/h1-app --timeout="${READY_TIMEOUT_SECONDS}s" \
    || abort_run 'five pods did not become ready before timeout'

# 2. Ensure a comparable initial topology (node1/node2 may swap counts).
#    Save the baseline at the end of the HPA warmup, but check the pod topology now.
kubectl get pods -l run=h1-app -o json > "$SNAPSHOT_DIR/check-initial-pods.json" \
    || abort_run 'cannot inspect initial pods'
check_c3_placement() {
    python3 - "$1" <<'PY'
import collections, json, sys
pods = json.load(open(sys.argv[1], encoding='utf-8'))['items']
counts = collections.Counter(p.get('spec', {}).get('nodeName', '') for p in pods)
expected_nodes = ('kind-worker', 'kind-worker2', 'kind-worker3')
ready = lambda p: p.get('status', {}).get('phase') == 'Running' and any(
    c.get('type') == 'Ready' and c.get('status') == 'True'
    for c in p.get('status', {}).get('conditions', []))
valid = (len(pods) == 5 and all(ready(p) for p in pods)
         and sorted((counts[expected_nodes[0]], counts[expected_nodes[1]])) == [1, 2]
         and counts[expected_nodes[2]] == 2
         and not any(name not in expected_nodes for name in counts))
print('Initial pod placement:', dict(counts), '| valid for C3:', valid)
sys.exit(0 if valid else 1)
PY
}
check_c3_placement "$SNAPSHOT_DIR/check-initial-pods.json" \
    || abort_run 'initial state is not equivalent to (2,1,2)'

# 3. Wait until the HPA has actual CPU metrics and remains at 5 replicas.
#    For 97m normal / 125m boosted / 100m request, a 95-100% CPU baseline
#    makes the 91% target + default 10% tolerance a plausible 5->6 trigger.
#    This is a calibration gate, not a substitute for observing the HPA decision.
STABLE_SAMPLES=0
METRICS_DEADLINE=$((SECONDS + METRICS_TIMEOUT_SECONDS))
while (( SECONDS < METRICS_DEADLINE )); do
    kubectl get hpa h1-app -o json > "$SNAPSHOT_DIR/check-hpa.json" \
        || abort_run 'cannot inspect HPA'
    kubectl get deployment h1-app -o json > "$SNAPSHOT_DIR/check-deployment.json" \
        || abort_run 'cannot inspect Deployment'

    METRIC_RESULT=$(python3 - "$SNAPSHOT_DIR/check-hpa.json" \
        "$SNAPSHOT_DIR/check-deployment.json" <<'PY'
import json, sys
hpa = json.load(open(sys.argv[1], encoding='utf-8'))
deploy = json.load(open(sys.argv[2], encoding='utf-8'))
# During HPA startup, Kubernetes may return currentMetrics: null.
# Null means metrics are not available yet, not a malformed response.
hpa_status = hpa.get('status') or {}
deploy_status = deploy.get('status') or {}
metrics = hpa_status.get('currentMetrics') or []
current = None
for metric in metrics:
    if not isinstance(metric, dict):
        continue
    resource = metric.get('resource') or {}
    if metric.get('type') == 'Resource' and resource.get('name') == 'cpu':
        current = (resource.get('current') or {}).get('averageUtilization')
        break
spec_replicas = (deploy.get('spec') or {}).get('replicas')
ready_replicas = deploy_status.get('readyReplicas') or 0
desired_replicas = hpa_status.get('desiredReplicas')
print(f'cpu={current} deploy={spec_replicas} ready={ready_replicas} hpa_desired={desired_replicas}', file=sys.stderr)
# status.desiredReplicas can be absent or 0 before the HPA's first
# reconciliation. That does NOT mean a request to scale down to zero.
# Check the actual desired replica count on the Deployment for changes.
if spec_replicas != 5 or desired_replicas not in (None, 0, 5):
    print('CHANGED')
elif (current is not None and 95 <= current <= 100
      and ready_replicas == 5 and desired_replicas == 5):
    print('STABLE')
else:
    print('WAIT')
PY
    ) || abort_run 'failed to parse HPA or Deployment metrics'

    if [[ "$METRIC_RESULT" == 'CHANGED' ]]; then
        abort_run 'HPA already changed the desired replicas before CPU boost'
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
if (( STABLE_SAMPLES < 3 )); then
    abort_run 'no stable HPA CPU baseline (95-100%) within timeout; inspect metrics before boosting'
fi

save_snapshot "$SNAPSHOT_DIR/initial-state" || abort_run 'cannot save initial snapshot'
check_c3_placement "$SNAPSHOT_DIR/initial-state/pods.json" \
    || abort_run 'initial placement changed while waiting for stable HPA metrics' 

# Prefer a pod on node 1, matching the location of CPU Change in the Kivi trace.
POD=$(python3 - "$SNAPSHOT_DIR/initial-state/pods.json" <<'PY'
import json, sys
pods = json.load(open(sys.argv[1], encoding='utf-8'))['items']
names = sorted(p['metadata']['name'] for p in pods
               if p.get('spec', {}).get('nodeName') == 'kind-worker')
print(names[0] if names else '')
PY
)
[[ -n "$POD" ]] || abort_run 'no pod available on kind-worker for the CPU stimulus'

printf '%s\n' "$POD" > "$SNAPSHOT_DIR/boost-pod.txt"
date -u +'%Y-%m-%dT%H:%M:%S.%NZ' > "$SNAPSHOT_DIR/boost-command-start-utc.txt"
run_logged "kubectl exec $POD -- python /app/app.py boost" 'CPU Change boost' \
    kubectl exec "$POD" -- python /app/app.py boost \
    || abort_run 'CPU boost command failed'
date -u +'%Y-%m-%dT%H:%M:%S.%NZ' > "$SNAPSHOT_DIR/boost-command-end-utc.txt"
echo "CPU Change applied to $POD. Observing HPA and scheduler for $OBSERVE_SECONDS seconds."

# No manual scaling: HPA decides whether to request the sixth replica.
sleep "$OBSERVE_SECONDS"

# Preserve the same final snapshot file layout as the previous experiment.
save_snapshot "$SNAPSHOT_DIR" || abort_run 'cannot save final snapshot'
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

printf 'C3 run finished. Duration: %s s\nSnapshot: %s\nCommand log: %s\n' \
    "$DURATION" "$SNAPSHOT_DIR" "$fn"