# CEGIS without a running cluster

This experiment evaluates Beek's counterexample-guided search over the six C3-family cases. It examines the effect of learned constraints and repair-cost optimization on the validity and cost of repairs, the remaining search space, verifier calls and execution time. The [exhaustive YAML-based verification](../formal-exhaustive-verifications/yaml-input/) provides the reference verdicts and model hashes for all 216 configurations.

## Experimental design

Every campaign starts at `(h,z) = (1,1)`, with both `maxSkew` domains ranging from 1 to 6. Rejected candidates are blocked in every treatment. The two experimental factors are the use of Vault's counterexample-conditioned rules and the repair-cost objective.

| Treatment | Reasoning | Objective |
|---|---|---|
| T00 | none | none |
| T10 | vault | none |
| T01 | none | min_changes_then_distance |
| T11 | vault | min_changes_then_distance |

Repair cost is the lexicographic pair (number of changed fields, sum of absolute changes from the original assignment). Optimization also uses lexicographic parameter tie-breaking. A campaign permits up to 35 new candidate verifications, in addition to the initial verification. One round runs all 24 case/treatment combinations in the notebook's original order. The study used ten rounds (240 campaigns); three reproduced rounds (72 campaigns) were used in the initial reproduction comparison. The distributed reproduction archive also contains a fourth round.

## Repository contents

| Path | Contents |
|---|---|
| `Beek/` | Experimental version of the eleven Beek modules. |
| `Kivi/` | Local verifier, PROMELA templates and SPIN. |
| `beek_c3_family/` | Six case directories, shared cluster and events, repair specification. |
| `experiments/c3_suite.ipynb` | Original experiment notebook. |
| `experiments/c3_suite_reproduction.ipynb` | Notebook with portable paths and a separate reproduction output. |
| `results/` | Historical rounds 01–10, distributed through GitHub Releases. |
| `reproduced-results/` | Reference reproduction rounds 01–04, distributed through GitHub Releases, and subsequent executions. |
| `scripts/` | Artifact audit, extraction, derived audit, constraint audit and comparison. |
| `reports/` | Historical and reproduced exports, comparison and Z3 diagnostics. |

### Historical data

The historical results and reference reproductions are distributed
through GitHub Releases as separate archives.

From this directory, restore both datasets with:

```bash
../scripts/download_artifacts.sh cegis-cycle-no-cluster
```

The installer verifies SHA-256 checksums and restores the original
directory structure:

- `results/round-01/` through `results/round-10/`: historical campaigns.
- `reproduced-results/round-01/` through `reproduced-results/round-04/`:
  reference reproductions.

Existing directories are not overwritten. Restore the reference
reproductions before starting new rounds if you intend to use them.

The derived exports under `reports/` can be analyzed without
downloading the raw CEGIS archives.

The bundled SPIN executable and sources are included in the repository.

## Historical results

| Treatment | Campaigns PASS | Minimum-cost repairs | Verifier calls | Mean wall time (s) |
|---|---:|---:|---:|---:|
| T00 | 60/60 | 25/60 | 503 | 10.39 |
| T10 | 60/60 | 38/60 | 167 | 3.29 |
| T01 | 60/60 | 60/60 | 320 | 6.47 |
| T11 | 60/60 | 60/60 | 160 | 3.16 |

All 1,150 verification calls match the exhaustive reference. With reasoning enabled, the number of verifier calls decreases by 66.8% without optimization and 50% with optimization. The optimized treatments always reach a bounded minimum-cost repair. These are aggregate results for the historical campaigns.

## Reproduction

Run from `cegis-cycle-no-cluster/` on Linux. Use the included copies of Beek and Kivi. No Kubernetes cluster is required.

| Component | Version |
|---|---|
| Python | 3.14.10 |
| Kivi | `81e6c253` |
| SPIN | 6.5.3 |
| PyYAML | 6.0.3 |
| Z3 (`z3-solver`) | 5.3.1.0 |
| pandas | 3.1.2 |
| Jupyter Notebook | 7.6.6 |
| ipykernel | 7.4.0 |
| Git | 2.56.1 |
| GCC | 16.2.1 |
| GNU Make | 4.4.1 |
| GNU Bison | 3.8.2 |

### Step 1. Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate

python -m pip install \
    PyYAML==6.0.3 \
    z3-solver==5.3.1.0 \
    pandas==3.1.2 \
    notebook==7.6.6 \
    ipykernel==7.4.0

chmod +x Kivi/libs/Spin/Src/spin
mkdir -p Kivi/{results,temp}
```

Verify the installation:

```bash
python -c 'import yaml,z3,pandas; print(yaml.__version__, z3.get_full_version(), pandas.__version__)'
Kivi/libs/Spin/Src/spin -V
```

Changes in the Z3 version may affect candidate selection in treatments without optimization.

### Step 2. Run a round

```bash
BEEK_ROUND=round-05 jupyter notebook experiments/c3_suite_reproduction.ipynb
```

Select the Python kernel from `.venv` and run all cells in order. `BEEK_ROUND` supplies the round name in the setup cell (the notebook otherwise defaults to `round-03`). The notebook refuses to reuse an existing output directory. The last cell should print `Validation OK: 24/24 campaigns have PASS and are in the characterized valid region.`

After restoring the four reference rounds, use `round-05` through `round-10` to extend the reproduction. To reproduce all ten rounds from scratch, move any existing `reproduced-results/` directory to a backup location, then run rounds 01–10. Record the kernel restart policy; the historical restart schedule is unknown. Run sequentially because Kivi uses shared working files. Do not change the campaign order, treatment definitions or solver seeds within a round.

Illustrative output from a previous round:

```
CASE     ENGINE OBJECTIVE                   STATUS  VERIFS  TOTAL(s)  LEARNED  VALID
C3       none   none                        PASS         2     2.383        0  OK
C3       vault  none                        PASS         2     2.253        1  OK
C3       none   min_changes_then_distance   PASS         2     2.136        0  OK
C3       vault  min_changes_then_distance   PASS         2     2.211        1  OK
C3_B2    none   none                        PASS         2     2.311        0  OK
C3_B2    vault  none                        PASS         3     3.460        2  OK
C3_B2    none   min_changes_then_distance   PASS         2     2.293        0  OK
C3_B2    vault  min_changes_then_distance   PASS         2     2.311        1  OK
C3_B3    none   none                        PASS         4     4.818        0  OK
C3_B3    vault  none                        PASS         3     3.625        2  OK
C3_B3    none   min_changes_then_distance   PASS         4     4.647        0  OK
C3_B3    vault  min_changes_then_distance   PASS         3     3.601        2  OK
C3_B4    none   none                        PASS         4     4.897        0  OK
C3_B4    vault  none                        PASS         3     3.660        2  OK
C3_B4    none   min_changes_then_distance   PASS         6     7.434        0  OK
C3_B4    vault  min_changes_then_distance   PASS         3     3.637        2  OK
C3_B5    none   none                        PASS        25    30.843        0  OK
C3_B5    vault  none                        PASS         3     3.473        2  OK
C3_B5    none   min_changes_then_distance   PASS         8     9.684        0  OK
C3_B5    vault  min_changes_then_distance   PASS         3     3.723        2  OK
C3_B6    none   none                        PASS         9    11.616        0  OK
C3_B6    vault  none                        PASS         3     3.803        2  OK
C3_B6    none   min_changes_then_distance   PASS        10    12.691        0  OK
C3_B6    vault  min_changes_then_distance   PASS         3     3.711        2  OK

Consolidated summary: <repository>/cegis-cycle-no-cluster/reproduced-results/round-05/c3_family_experiment_summary.json
Validation OK: 24/24 campaigns have PASS and are in the characterized valid region.
```

## Reading the results

Each round contains `c3_family_experiment_summary.json` with one entry per campaign. Within each case, campaign IDs identify executions rather than treatments. `campaign-summary.json` records the treatment's objective, final status, accepted assignment, rejected assignments, learned constraints, history and aggregate metrics.

| Path within a campaign | Evidence |
|---|---|
| `iteration-NNN/verification/model.json` | Model submitted to Kivi. |
| `verification-result.json` and `verification.json` (inside `verification/`) | Verdict, violated intents, PAN errors and model hash. |
| `counterexample.parsed.json`, `reasoning.json` | Counterexample and rule diagnostics, when applicable. |
| `repair-problem.json`, `synthesis.json` | Cumulative constraints, blocked assignments and proposed candidate. |
| `iteration-NNN/inputs/` | Materialized YAMLs for a synthesized candidate. |
| `iteration-NNN/metrics.json` | Stage timings, space counts and solver calls. |

The four files in the third and fourth rows are inside `iteration-NNN/verification/`. Iteration 000 verifies the original assignment; later iterations verify synthesized candidates. A final PASS needs no subsequent reasoning or synthesis artifacts.

## Reports and comparison

The analysis checks whether each candidate was verified against the same model and verdict as the exhaustive YAML experiment, whether the materialized inputs and recorded history agree, and whether the final repair belongs to the valid region. It then calculates repair cost, minimum-cost attainment, search effort and timing summaries by case and treatment.

### Generate reports

Restore the exhaustive formal reference before running the raw-artifact
audits:

```bash
../scripts/download_artifacts.sh formal-exhaustive-verifications
```

Use fresh output directories to preserve the distributed reports.

```bash
python3 scripts/analyze_runs.py reproduced-results --output reports/reproduced-local-check
# Requires the historical CEGIS artifacts:
python3 scripts/analyze_runs.py results --output reports/originals-local-check
```

The default formal reference is `../formal-exhaustive-verifications/yaml-input/results/`, including its per-configuration artifacts. Use `--formal` to select another complete equivalent reference directory. The analysis uses finalized rounds only; incomplete rounds are reported and excluded. Output paths must be new directories.

Each report contains `artifact-audit/summary.json` and `issues.csv`, and `extracted/` with `cegis_campaigns.csv`, `cegis_candidate_history.csv`, `cegis_iteration_metrics.csv`, `cegis_constraints.csv`, treatment summaries, paired contrasts and `derived_audit.json`. The historical audit should cover 240 campaigns and 1,150 verifier calls with no issues. The initial reproduction analysis covered three rounds, 72 campaigns and 351 calls. The distributed raw reproduction archive also contains round 04.

### Validate learned constraints

For every synthesis step, independently enumerate all 36 assignments and check that accumulated constraints preserve every PASS assignment from the formal reference. Recalculate the remaining space before and after learning with the same blocked assignments, and verify the cost minimum of optimized repairs.

```bash
python3 scripts/audit_constraints.py reports/reproduced-local-check/extracted \
    --output reports/constraint-audit-reproduced-check.json
python3 scripts/audit_constraints.py reports/originals-local-check/extracted \
    --output reports/constraint-audit-originals-check.json
```

Expected: zero excluded valid assignments and no errors. Without the historical raw artifacts, use the retained historical export `reports/results-analysis/20261202T092651390769Z/extracted` instead of `reports/originals-local-check/extracted`. This checks the recorded constraints within the studied finite domains; it is not a new model-checking run.

### Compare reproductions

```bash
python3 scripts/compare_reproductions.py \
    reports/results-analysis/20261202T092651390769Z/extracted \
    reports/reproduced-local-check/extracted \
    --output reports/comparison-local-check
```

The comparator matches common rounds by `(round,case,treatment)`, checks the shared formal reference and reports differences in candidate sequences, costs, verifier calls and wall times. Use `reports/originals-local-check/extracted` as the first input to compare against the regenerated historical export. Reports are `campaigns.csv`, `by_treatment.csv`, `by_case_treatment.csv`, `contrasts.csv` and `summary.json`.

The retained comparison for rounds 01–03 has 72/72 valid reproduced repairs, 36/36 minimum-cost optimized repairs and 50/72 identical candidate sequences (36/36 optimized; 14/36 nonoptimized). See [reports/README.md](reports/README.md) for the detailed comparison and Z3 diagnostics.

### Variability

Without an objective, Z3 may return different satisfying assignments for the same constraints. The retained diagnostics show ten distinct assignments over 30 queries with a shared context, and one with independent contexts, even though a new Optimize instance is constructed for each query. The original synthesis procedure is retained because adding tie-breaking to T00 and T10 would change their search policy.

Compare valid repairs, costs, remaining search spaces and verifier calls; exact trajectories are not required for nonoptimized treatments. Optimized repairs must attain the exhaustive minimum, and sequence differences should be investigated. Execution times depend on the environment. The comparisons are descriptive and do not establish statistical equivalence.
