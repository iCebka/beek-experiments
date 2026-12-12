# Experiments and Reproducibility: Counterexample-Guided Inductive Synthesis for Cluster Management

This repository contains the experimental artifacts and results of the thesis *Counterexample-Guided Inductive Synthesis for Cluster Management*. The work introduces [Beek](https://github.com/iCebka/beek), a prototype that uses counterexamples from Kivi to guide the search for Kubernetes configuration repairs. Beek derives constraints over configurable parameters, uses Z3 to synthesize candidates, and submits each candidate to Kivi for verification.

The experiments evaluate repairs at two levels: **whether Kivi verifies the repaired configuration against the specified intents, and whether applying that configuration to a Kubernetes cluster resolves the observed failure.**

## Contents

- [Experimental cases](#experimental-cases)
- [Experimental sequence and repository structure](#experimental-sequence-and-repository-structure)
- [Main results and research questions](#main-results-and-research-questions)
- [Reproducing the experiments](#reproducing-the-experiments)

## Experimental cases

The starting point is C3, a scheduling failure described in [Kivi: Verification for Cluster Management](https://www.usenix.org/conference/atc24/presentation/liu-bingzhe) (Liu et al., 2024). The authors reported agreement between every action in the C3 counterexample and its reproduction in Kind. We extend this case to study repairs involving more than one intent and different number of pods.

C3 consists of three worker nodes distributed across two zones. The initial five Pods are placed as `(2, 1, 2)`. A change in CPU consumption causes the Horizontal Pod Autoscaler (HPA) to request a sixth Pod. Two topology spread constraints, both with `maxSkew: 1`, prevent its placement. The configurable parameters are `h` (node/hostname skew) and `z` (zone skew).

![Scheduling failure and repair in C3](figures/c3-repair.png)

*Original C3. Changing `(h,z)` from `(1,1)` to `(1,2)` allows the sixth Pod to be placed on Node 2.*

The extended cases `C3_B2` through `C3_B6` retain the topology and add a preferred node affinity toward zone B and a node-balance intent: the difference between the largest and smallest worker Pod counts must not exceed one.

| Case | Initial placement | HPA scale-up | Intents |
| --- | --- | --- | --- |
| C3 | (2, 1, 2) | 5 → 6 | Schedulability |
| C3_B2 | (2, 1, 2) | 5 → 6 | Schedulability, balance |
| C3_B3 | (3, 2, 3) | 8 → 9 | Schedulability, balance |
| C3_B4 | (4, 3, 4) | 11 → 12 | Schedulability, balance |
| C3_B5 | (5, 4, 5) | 14 → 15 | Schedulability, balance |
| C3_B6 | (6, 5, 6) | 17 → 18 | Schedulability, balance |

In the extended cases, relaxing the node constraint can resolve the scheduling failure but expose a balance violation. C3_B6 illustrates this interaction.

![Scheduling and balance failures and repair in C3_B6](figures/c3-b6-repair.png)

*C3_B6. The candidate `(2,1)` permits scheduling but leaves an unbalanced placement. The repair `(1,6)` satisfies both intents in the model.*

For each case, we consider all pairs `h,z ∈ {1,2,3,4,5,6}`: 36 assignments per case and 216 across the six cases. Before running the experiments, we derived the following constraints from the placement conditions:

- Scheduling: `h ≥ 2 OR z ≥ k`, where `k = 2` for C3 and `k` is the index of `C3_Bk`.
- Balance: `h ≤ 1` for the extended cases, under the scheduler and affinity assumptions of this family.

These deductions predict the verdict of every assignment and provide the two case-specific reasoning rules implemented in Beek.

## Experimental sequence and repository structure

The experiments were conducted in the following sequence. Each stage establishes a reference or tests an assumption needed by the subsequent stages.

| Stage | Directory | Purpose |
| --- | --- | --- |
| 1 | [`formal-exhaustive-verifications/kivi-case-generator/`](formal-exhaustive-verifications/kivi-case-generator/) | Adapt Kivi's original C3 case generator to the extended family and verify all 216 assignments against the manually derived verdicts. |
| 2 | [`formal-exhaustive-verifications/yaml-input/`](formal-exhaustive-verifications/yaml-input/) | Reconstruct the cases from YAML using Beek's model builder and repeat the 216 verifications to check agreement with the generator-based models and verdicts. |
| 3 | [`kind-exhaustive-correspond/`](kind-exhaustive-correspond/) | Execute the same 216 assignments in a cluster with Kind and compare the observed scheduling and balance outcomes with the formal and manually derived verdicts. |
| 4 | [`cegis-cycle-no-cluster/`](cegis-cycle-no-cluster/) | Run Beek from the failing YAML configuration under four search treatments. Evaluate repair validity, cost, pruning, verifier calls and execution time against the exhaustive reference. |
| 5 | [`cegis-cycle-running-cluster/pure-rolling/`](cegis-cycle-running-cluster/pure-rolling/) | Connect Beek to a running Kind cluster and apply its formally verified repair after confirming the original failure, using a direct Deployment update. |
| 6 | [`cegis-cycle-running-cluster/rolling-with-revision/`](cegis-cycle-running-cluster/rolling-with-revision/) | Repeat the online repair of the extended cases with topology spread selectors restricted to the new Pod revision. |

The first two directories establish the formal reference for the six cases. The third tests its correspondence with Kubernetes behavior. The remaining directories evaluate Beek's search and the application of its repairs to running clusters. Beek produces the repaired manifests; a separate experimental wrapper handles the live cluster updates.

## Main results and research questions

### Exhaustive characterization (RQ1, RQ2, RQ4)

The two model construction procedures produced equivalent models and identical verdicts. All 216 formal verdicts agreed with the manual deductions, and all 216 Kind executions agreed with the corresponding formal verdicts.

| Case | Valid (PASS) | Scheduling violation (S) | Balance violation (B) | Agreement | Minimum-cost repair(s) |
| --- | ---: | ---: | ---: | ---: | --- |
| C3 | 35 | 1 | 0 | 36/36 | (1,2), (2,1) |
| C3_B2 | 5 | 1 | 30 | 36/36 | (1,2) |
| C3_B3 | 4 | 2 | 30 | 36/36 | (1,3) |
| C3_B4 | 3 | 3 | 30 | 36/36 | (1,4) |
| C3_B5 | 2 | 4 | 30 | 36/36 | (1,5) |
| C3_B6 | 1 | 5 | 30 | 36/36 | (1,6) |
| **Total** | **50** | **16** | **150** | **216/216** | |

The cost of a repair is measured relative to `(1,1)`, minimizing first the number of modified parameters and then the sum of their absolute changes.

### Counterexample-guided synthesis (RQ1–RQ3)

We ran 240 Beek campaigns (six cases, four treatments, ten rounds). Every campaign started at `(1,1)`, excluded previously refuted assignments and verified every candidate with Kivi. The treatments varied the use of counterexample-informed constraints and repair-cost optimization.

| Treatment | Learned constraints | Cost objective | Valid repairs | Minimum-cost repairs | Kivi verifications | Mean time (s) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| T00 | No | No | 60/60 | 25/60 | 503 | 10.39 |
| T10 | Yes | No | 60/60 | 38/60 | 167 | 3.29 |
| T01 | No | Yes | 60/60 | 60/60 | 320 | 6.47 |
| T11 | Yes | Yes | 60/60 | 60/60 | 160 | 3.16 |

All 240 repairs were valid in the exhaustive reference. The learned constraints excluded no valid repair in the evaluated spaces and reduced the total number of verifications by 66.8% without optimization and 50% with it. No campaign using them needed more than three verifications. All 120 campaigns with the cost objective returned minimum-cost repairs, compared with 63 of 120 without it. Verification accounted for 98.28% of execution time.

### Application to running clusters (RQ4)

The online experiment applied the values synthesized and verified by Beek to a Deployment after the original failure was confirmed. Two update strategies were evaluated.

| Case(s) | Application strategy | Scheduling restored | Full recovery |
| --- | --- | ---: | ---: |
| C3 | Direct rolling update | 5/5 | 5/5 |
| C3_B2–C3_B6 | Direct rolling update | 5/5 | 2/5 |
| C3_B2–C3_B6 | Revision-scoped rolling update | 25/25 | 25/25 |


During a direct rolling update, new Pods are placed against counts that include old Pods that will later be removed. Although every update restored schedulability, three of the five extended cases ended with a balance violation. Restricting the spread selectors to the new revision resolved this in all 25 revision-scoped executions. Full recovery was assessed over a 30-second stability interval.

Kivi verified the repaired configurations from the declared initial state. The intermediate states of the rolling update, including the coexistence of old and new Pods, were observed but not separately verified. The operational changes used to control the HPA and scope the new revision were not considered by Beek. Formal verification of the transition that installs a repair remains future work.

### Answers to the research questions

| Research question | Finding |
| --- | --- |
| **RQ1.** How can information extracted from model-checking counterexamples generated by Kivi be incorporated into a constraint-based search for cluster-configuration repairs? | Case-specific rules use the counterexample and its model context to derive constraints over the editable parameters. These are accumulated in the SMT problem solved by Z3. The exhaustive reference confirms that the two rules preserve all valid repairs in the six evaluated cases. |
| **RQ2.** To what extent can counterexample-guided synthesis identify configurations that satisfy the specified verification intents, and how do the resulting repairs compare in cost with those available in the defined repair space? | All 240 campaigns found valid repairs. With cost optimization, all 120 campaigns returned a minimum-cost repair relative to the exhaustive reference. |
| **RQ3.** How do counterexample-informed constraints and repair-cost optimization affect the search space, the number of verifier calls, and the execution time required to find a repair? | The constraints prune invalid assignments before verification, reducing verifier calls and campaign times. Optimization determines the order of candidates and the cost of the returned repair. |
| **RQ4.** To what extent do formal verification outcomes correspond to behavior observed in controlled Kubernetes clusters, and what happens when formally verified repairs are applied to a running cluster? | The 216 Kind executions matched the formal verdicts. All 35 online updates restored scheduling; full recovery of the extended cases depended on the application strategy. |

## Reproducing the experiments

Each experiment has its own README with the environment requirements, inputs, execution commands, output locations and instructions for inspecting or comparing results. Follow the directories in the order listed above to reconstruct the full evaluation, or follow the README of an individual experiment to reproduce that stage independently, using its stated dependencies and reference artifacts.

The historical results are the reference for comparison with new executions. Keep new outputs separate from the original experimental records. The raw historical results and selected reference reproductions
are distributed through [GitHub Releases](https://github.com/iCebka/beek-experiments/releases/tag/v1.0.0).

### Downloading experimental artifacts

Clone the repository:

```bash
git clone https://github.com/iCebka/beek-experiments.git
cd beek-experiments
```

To restore all distributed experimental artifacts:

```bash
./scripts/download_artifacts.sh
```

Alternatively, download only the artifacts required for a particular
experiment:

| Experiment | Command |
| --- | --- |
| Both exhaustive formal experiments | `./scripts/download_artifacts.sh formal-exhaustive-verifications` |
| Exhaustive Kind correspondence | `./scripts/download_artifacts.sh kind-exhaustive-correspond` |
| CEGIS without a running cluster | `./scripts/download_artifacts.sh cegis-cycle-no-cluster` |
| Direct rolling update | `./scripts/download_artifacts.sh cegis-cycle-running-cluster/pure-rolling` |
| Revision-scoped rolling update | `./scripts/download_artifacts.sh cegis-cycle-running-cluster/rolling-with-revision` |

The installer uses `artifacts-manifest.tsv` to restore each archive to
its corresponding directory and verifies its SHA-256 checksum against
`SHA256SUMS`. Downloaded archives are cached under `.release-assets/`.

The complete release contains approximately 2.9 GiB of compressed
artifacts. Allow at least 45 GiB of available disk space for the
downloaded archives and extracted results.

The repository includes source code, input configurations, experiment
notebooks, reference binaries and derived analysis reports. The raw
archives are not required to inspect the retained reports or start
new experiments. Some analysis scripts require the exhaustive formal
reference artifacts; consult the corresponding experiment README.

Restore reference artifacts before generating new results in their
destination directories. The installer does not overwrite existing
output directories.

### Artifact distribution files

| File | Purpose |
| --- | --- |
| `scripts/download_artifacts.sh` | Download, verify and restore experimental artifacts. |
| `artifacts-manifest.tsv` | Archive-to-directory mapping. |
| `artifacts-base-url.txt` | Release download URL. |
| `SHA256SUMS` | Checksums of the distributed archives. |


### Supplementary manuscript analysis

The [`analysis/`](analysis/) directory provides scripts and derived
evidence for recalculating the principal quantitative results used
in Chapters 6 and 7 of the thesis.

To regenerate the statistical summaries, distributions, verdict matrices
and operational recovery results, follow [analysis/README.md](analysis/README.md).

This analysis operates on the retained derived evidence and does not
require downloading the raw release artifacts.
