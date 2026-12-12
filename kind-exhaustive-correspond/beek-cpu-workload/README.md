# Beek CPU workload — C3 smoke test

A minimal Python container for the CPU-change part of the Kivi C3 counterexample.
Each pod runs one independent process. By default it tries to use **97 millicores**
continuously. `boost` changes **one pod** to **125 millicores** until `normal` is
requested. These are **process CPU-time targets**, *not* guarantees of the CPU
metrics seen by Metrics Server. The program **never** edits replica counts or the
HPA. No NumPy/OpenBLAS, HTTP server, special Linux capabilities, or new Docker Hub
image is required.

## A. Build and test the container without Kubernetes

From this directory:

```bash
docker build -t beek-cpu-workload:0.1.0 .
docker run -d --name beek-cpu-test beek-cpu-workload:0.1.0
sleep 15
docker logs beek-cpu-test --tail 10
docker exec beek-cpu-test python /app/app.py status
docker exec beek-cpu-test python /app/app.py boost
sleep 15
docker exec beek-cpu-test python /app/app.py status
docker logs beek-cpu-test --tail 10
docker exec beek-cpu-test python /app/app.py normal
sleep 5
docker exec beek-cpu-test python /app/app.py status
docker rm -f beek-cpu-test
```

Expect the `status` output to change from `normal` to `boost`, and the measured
process CPU rate to rise approximately from `97m` to `125m`. You may also use
`docker stats beek-cpu-test`; Docker percentages are percentages of **one CPU**,
not percentages of a Kubernetes CPU request. No container/image build can be
performed by ChatGPT on your machine: the commands above perform that test locally.

## B. Load into kind and run one C3 experiment

This manifest is a **standalone trial**; do not run your old `kubectl_command_ice.sh`
unchanged alongside it, because that script applies a different Deployment/HPA.
Use your existing kind cluster, Metrics Server and logging procedures.

```bash
kind load docker-image beek-cpu-workload:0.1.0 --name kind

kubectl label nodes kind-worker zone=A node=1 --overwrite
kubectl label nodes kind-worker2 zone=A node=2 --overwrite
kubectl label nodes kind-worker3 zone=B node=3 --overwrite

kubectl apply -f deployment-c3.yaml
kubectl rollout status deployment/h1-app --timeout=180s
kubectl get pods -l run=h1-app -o wide
kubectl get hpa h1-app
kubectl top pods -l run=h1-app
```

Verify **five Running/Ready pods**, an initial distribution equivalent to
`2-1-2` (nodes 1 and 2 may be swapped), an HPA target of **91%**, and that the
HPA remains at **five** desired replicas before proceeding. If five Ready pods
or working CPU metrics cannot be obtained, record the preparation failure: don't
activate the CPU stimulus yet.

Trigger a change in **only one already-running pod**:

```bash
POD=$(kubectl get pods -l run=h1-app -o jsonpath='{.items[0].metadata.name}')
printf 'CPU stimulus pod: %s\n' "$POD"
kubectl exec "$POD" -- python /app/app.py status
kubectl exec "$POD" -- python /app/app.py boost
kubectl exec "$POD" -- python /app/app.py status
```

Monitor the HPA and the scheduling result (in another terminal):

```bash
kubectl get hpa h1-app -w
kubectl get deployment h1-app
kubectl get pods -l run=h1-app -o wide
kubectl describe hpa h1-app
kubectl get events --sort-by=.lastTimestamp
kubectl logs "$POD" --tail=30
```

The intended causal sequence is: stable five pods -> one pod consumes more CPU ->
HPA autonomously asks for six replicas -> scheduler attempts to place pod six.
No `kubectl scale` command is used. A successful smoke test has HPA `5 -> 6` and
sixth pod Pending with a topology-spread scheduling reason; it is **not yet a
formal equivalence proof** with Kivi.

To restore normal CPU consumption in the selected pod:

```bash
kubectl exec "$POD" -- python /app/app.py normal
```

To clean up **only** this standalone experiment after saving your logs:

```bash
kubectl delete -f deployment-c3.yaml
```

## C. Calibration and reuse for C3-B

The shipped defaults are deliberately a **first trial**, not calibrated values.
With five pods requesting `100m` each, if the actual process utilization is
97m for four pods and 125m for the boosted pod, the average is `(4*97+125)/5
=102.6m`, or about **102.6% of request**. The default HPA tolerance of 10%
around a target of 91% places its approximate scale-up threshold above **100.1%**.
The HPA also accounts for missing / not-yet-ready metrics, so measure rather than
assume the transition.

The relative Kivi example (8 to 10 units on one pod) is a 25% increase. For an
exact 25% workload change from 97m, change `BOOST_CPU_MILLICORES` to `121.25`.
The default `125` is slightly higher to leave more room for measurement noise.

For C3-B with 8, 11, 14 or 17 initial pods, a single 25% boost will be diluted
across a larger population. The same image can be reused by changing the
`BOOST_CPU_MILLICORES` environment value or stimulating multiple pods as justified
by the model, **not** by modifying Kubernetes replicas directly. The workload
contains no node-specific or affinity logic.

For a final paper/reproduction package, record the image ID/digest, env vars,
container resources, manifest, HPA status, CPU metrics, event time and full logs.
Pin the base image by digest after verifying a version in your local environment.

**Important**: This is a CPU workload for experiment instrumentation. It does not
model Kivi's CPU arithmetic literally, and HPA 91% equivalence needs checking
against the Kivi source and real observed metrics. Existing Kivi/cluster logging
is intentionally left unchanged.
