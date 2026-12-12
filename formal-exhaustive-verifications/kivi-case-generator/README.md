# Exhaustive formal verification: Kivi case generators

Part of *Counterexample-Guided Inductive Synthesis for Cluster Management*. This experiment compares Kivi's verdicts for C3 and its five extensions with the verdicts deduced from their scheduling and balance constraints. It establishes the reference repair spaces for the subsequent experiments.

The models are constructed by adapting Kivi's `generate_S3()` function. Beek, Z3 and Kubernetes are not required.

## Contents

- [Cases and results](#cases-and-results)
- [Repository contents](#repository-contents)
- [Reproduction](#reproduction)
- [Reading the results](#reading-the-results)
- [Reports](#reports)
- [Comparison with historical results](#comparison-with-historical-results)

## Cases and results

The cases start with `(k,k-1,k)` Pods across three workers in zones `(A,A,B)`. The HPA requests one additional replica after a CPU change. The extended cases (`C3_Bk`) add preferred affinity toward zone B (weight 5) and a node-balance intent allowing a difference of at most one Pod between workers.

The hostname and zone `maxSkew` values, `h` and `z`, both range from 1 to 6. Both spread constraints use `DoNotSchedule`. The original assignment is `(1,1)`.

| Case | Initial placement | HPA replicas | PASS | S | B |
|---|---|---|---:|---:|---:|
| C3 | (2,1,2) | 5–6 | 35 | 1 | 0 |
| C3_B2 | (2,1,2) | 5–6 | 5 | 1 | 30 |
| C3_B3 | (3,2,3) | 8–9 | 4 | 2 | 30 |
| C3_B4 | (4,3,4) | 11–12 | 3 | 3 | 30 |
| C3_B5 | (5,4,5) | 14–15 | 2 | 4 | 30 |
| C3_B6 | (6,5,6) | 17–18 | 1 | 5 | 30 |
| **Total** | | | **50** | **16** | **150** |

The scheduling rule is `h >= 2 OR z >= k`. In the extended cases, the balance rule excludes `h >= 2`, since Kivi favors the worker in zone B when it is feasible. Together, the rules leave `h = 1 AND z >= k` as the valid repair space for each extended case.

| Case | S: scheduling violation | B: balance violation | PASS |
|---|---|---|---|
| C3 | `h = 1, z = 1` | N/A | All other assignments |
| C3_Bk | `h = 1, z < k` | `h >= 2` | `h = 1, z >= k` |

All 216 historical verifications agreed with these deductions. Within the six tested repair spaces, neither rule excludes a valid repair. Kivi stops at the first violation; the labels identify the reported outcome, not every potentially violated property.

## Repository contents

| Path | Contents |
|---|---|
| `Kivi/` | Kivi source, PROMELA templates, SPIN and experiment runners. |
| `cases/` | Six base generators with `h = z = 1`. |
| `results/` | All 216 historical verification archives. |
| `reproduced-results-new/` | Output directory for new reproductions (generated locally). |
| `common/combine.py` | Combines individual verification traces. |
| `scripts/` | Analysis and comparison scripts. |
| `reports/` | Derived CSV and text reports. |

The original results are distributed through GitHub Releases. From the repository root, run `./scripts/download_artifacts.sh formal-exhaustive-verifications` to restore them. Each archive is identified by its case and parameters, for example `results/c3-b6/h1z6/`.

The Kivi baseline is [commit `81e6c253`](https://github.com/bingzheliu/Kivi/commit/81e6c253573b0cc41727885948c1240892d1a6e2). The six generators adapt `generate_S3()` in `kivi/cases/case_generator.py`; the verifier is unchanged. `Kivi/bin/exp_exe.py` archives a single verification, and `Kivi/bin/sweep-exp.py` varies the two `maxSkew` values. The distributed runners use portable paths in place of the original host paths.

## Reproduction

Run the commands below from `formal-exhaustive-verifications/kivi-case-generator/` using Bash on Linux.

### Step 1. Prepare the environment

| Component | Original environment | Reproduction check |
|---|---|---|
| OS | Fedora Linux 44 | Linux |
| Python | 3.14.10 | 3.13.5 |
| PyYAML | Not recorded | 6.0.3 |
| GCC | 16.2.1 | 14.2.0 |
| SPIN | 6.5.2 | 6.5.3 |

Install Python 3 with `venv` and `pip`, and GCC. Kivi and SPIN are already included; do not clone a fresh Kivi checkout or run `Kivi/install.sh`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install PyYAML==6.0.3

chmod +x Kivi/libs/Spin/Src/spin
mkdir -p Kivi/{results,temp}
python -c 'import yaml; print(yaml.__version__)'
gcc --version
Kivi/libs/Spin/Src/spin -V
```

If the bundled SPIN binary cannot run, install GNU Make and Bison (providing `yacc`) and rebuild it with `make -C Kivi/libs/Spin/Src clean` followed by `make -C Kivi/libs/Spin/Src`. Record the versions used.

### Step 2. Prepare the output directories

```bash
export KIVI_ROOT="$PWD/Kivi"
export COLLECTION_ROOT="$PWD/reproduced-results-new"
export KIVI_CASE=c3
export PYTHONDONTWRITEBYTECODE=1

for case in c3 c3-b{2..6}; do
    for h in {1..6}; do
        for z in {1..6}; do
            mkdir -p "$COLLECTION_ROOT/$case/h${h}z${z}"
        done
    done
done
```

The runners require pre-created destinations. Use a fresh output root for an independent reproduction; `results/` must remain unchanged. `KIVI_CASE=c3` selects the generator entry point for every family, while `RESULT_GROUP` identifies the family being tested.

### Step 3. Verify one configuration

```bash
cp cases/c3/case_generator.py Kivi/kivi/cases/case_generator.py
RESULT_GROUP=c3 python3 Kivi/bin/exp_exe.py
cat "$COLLECTION_ROOT/c3/h1z1/bin/raw-trail.txt"
```

Expected: one violation of `pod_always_schedulable`, ending in `Scheduler - no_feasible_node`.

### Step 4. Run the sweeps

Preview the 216 destinations:

```bash
(
    set -e
    for case in c3 c3-b{2..6}; do
        cp "cases/$case/case_generator.py" Kivi/kivi/cases/case_generator.py
        RESULT_GROUP="$case" python3 Kivi/bin/sweep-exp.py --dry-run
    done
)
```

Run all six families:

```bash
(
    set -e
    for case in c3 c3-b{2..6}; do
        cp "cases/$case/case_generator.py" Kivi/kivi/cases/case_generator.py
        RESULT_GROUP="$case" python3 Kivi/bin/sweep-exp.py
    done
)
```

Run the sweeps sequentially: Kivi uses shared working files. Completed archives are skipped, including the C3 run from Step 3. To reproduce only one family, run its `cp` and sweep commands. To check one assignment manually, copy its base generator and edit the two active `ptcon["maxSkew"]` literals in the working `generate_S3()` before invoking `exp_exe.py` with the corresponding `RESULT_GROUP`.

If an execution fails, inspect and move the incomplete archive elsewhere, recreate its empty destination and rerun the sweep. If an interrupted sweep leaves `Kivi/.case_generator.py.sweep-backup`, ensure no other Kivi process is running, then restore it with `RESULT_GROUP=c3 python3 Kivi/bin/sweep-exp.py --restore`. Copy the correct base generator before resuming.

## Reading the results

Each assignment directory contains:

| File | Contents |
|---|---|
| `case_generator.py`, `experiment.json` | Generator used, parameters, hash and execution metadata. |
| `bin/raw-trail.txt` | Kivi verdict and counterexample, if any. |
| `kivi-run.log` | Runner output and diagnostics. |
| `temp/s3/3/` | Generated `main.pml`, `config.pml`, `event.pml` and `intentsCheck.pml`. |
| `bin/pan*` | Generated verifier sources and binary. |
| `bin/main.pml.trail` | SPIN error trail, when retained. |

Examples from the historical dataset:

```bash
cat results/c3/h1z1/bin/raw-trail.txt
cat results/c3-b6/h2z1/bin/raw-trail.txt
cat results/c3-b6/h1z6/bin/raw-trail.txt
```

The first reports `Scheduler - no_feasible_node` (S), the second reports `checkBalanceNode` with skew 2 (B), and the third reports `No failure is found!` (PASS). A zero runner exit code indicates completion, not necessarily satisfaction of the intents.

## Reports

Generate the combined text traces (optional):

```bash
for case in c3 c3-b{2..6}; do
    cp common/combine.py "$COLLECTION_ROOT/$case/"
    python3 "$COLLECTION_ROOT/$case/combine.py"
done
```

Generate structured reports for the historical and reproduced archives:

```bash
python3 scripts/analyze_results.py results \
    --require-complete --output reports/originals
python3 scripts/analyze_results.py "$COLLECTION_ROOT" \
    --require-complete --output reports/reproduced-new
```

The scripts use only the Python standard library. `summary.csv` records each assignment, its manually deduced (`expected`) and archived Kivi (`observed`) verdicts, and its integrity and comparison result. `summary.txt` contains coverage and verdict counts. The historical report should contain 216 matches and no invalid archives.

Omit `--require-complete` for a partial reproduction. Empty destinations are ignored; populated archives with missing or inconsistent evidence are marked `INVALID`. The analyzer checks the generator, metadata, generated model files and reported intents. The historical logs do not retain complete PAN search statistics, so offline analysis cannot independently establish search completion.

## Comparison with historical results

Compare the newly generated results with the historical archives:

```bash
python3 scripts/compare_results.py results "$COLLECTION_ROOT" \
    --output reports/comparison-new
```

The comparison should report 216 matches after a full reproduction. Add `--require-complete` to require all 216 assignments on both sides.

The script pairs archives by `(case,h,z)`, comparing only populated reproduction slots against their historical counterparts. It writes `comparison.csv` and `comparison.txt`:

| Status | Meaning |
|---|---|
| `MATCH` | Valid archives, same verdict and violated intent, and identical generated PROMELA after normalizing the absolute Kivi include path. |
| `DIFFERENCE` | Different verdict, violated intent or generated PROMELA. |
| `INVALID` | Incomplete or inconsistent archive. |
| `MISSING` | No historical counterpart for a reproduced assignment. |

Counterexample text, generator byte equality and execution times are recorded separately. SPIN may report a different counterexample to the same intent; elapsed times and compiled binaries can differ across environments. Neither is required to match. No Z3-related variability applies to this experiment.

The comparison returns zero if at least one assignment was compared and all selected assignments match (with full coverage when requested). Reusing an output directory replaces its reports, not the archived results.
