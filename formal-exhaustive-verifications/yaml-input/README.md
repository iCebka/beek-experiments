# Exhaustive formal verification: YAML input

Part of *Counterexample-Guided Inductive Synthesis for Cluster Management*. The [previous experiment](../kivi-case-generator/) constructs models using Kivi's native case generator. This experiment reconstructs the same 216 configurations from YAML using Beek's model builder and compares the resulting models and verification verdicts.

Only Beek's model builder and event adapter are used. Neither the CEGIS loop nor Z3 is required.

## Contents

- [Cases and results](#cases-and-results)
- [Repository contents](#repository-contents)
- [Reproduction](#reproduction)
- [Reading the results](#reading-the-results)
- [Reports and comparison](#reports-and-comparison)

## Cases and results

The experiment uses the C3 family from the previous sweep, varying the hostname and zone `maxSkew` values (`h`, `z`) from 1 to 6. Each model is built from six YAML documents. The regression checks the initial state, resources, HPA, affinity, intents and events, and confirms that only the two skew limits change between assignments of a case. The manual verdict is used after verification, not as input to Kivi.

| Case | PASS | S | B | Agreement with native Kivi |
|---|---:|---:|---:|---:|
| C3 | 35 | 1 | 0 | 36/36 |
| C3_B2 | 5 | 1 | 30 | 36/36 |
| C3_B3 | 4 | 2 | 30 | 36/36 |
| C3_B4 | 3 | 3 | 30 | 36/36 |
| C3_B5 | 2 | 4 | 30 | 36/36 |
| C3_B6 | 1 | 5 | 30 | 36/36 |
| **Total** | **50** | **16** | **150** | **216/216** |

All 216 verdicts agree with the manual deductions and the native sweep. All 216 input dictionaries agree after consistently renaming the workload label `name: app` (native) to `run: h1-app` (YAML) in the active Pods, Pod template and spread selectors. No other structural differences remain. This establishes the correspondence of the two construction paths for the cases studied.

## Repository contents

| Path | Contents |
|---|---|
| `Beek/` | Experimental Beek source snapshot. |
| `Kivi/` | Kivi source, PROMELA templates and SPIN. |
| `beek_c3_family/` | Six case specifications and shared YAMLs. |
| `regression_c3_oracle_corrected.py` | Model construction, audit and verification sweep. |
| `results/` | All 216 historical archives, including `summary.csv` and `matrices.txt`. |
| `compare_input_models.py` | Structural comparison with the native generators. |
| `compare_with_native.py` | Verdict comparison with the native sweep. |
| `compare_results.py` | Comparison of new YAML runs with historical YAML runs. |
| `reports/` | Historical cross-constructor reports. |

The original YAML and native Kivi results are distributed through GitHub Releases. From the repository root, run `./scripts/download_artifacts.sh formal-exhaustive-verifications` to restore both datasets. Cross-constructor comparisons also require `../kivi-case-generator/results/`.

Each case directory contains `deployment.yaml`, `initial_state.yaml`, `hpa.yaml` and `intents.yaml`. The cluster topology (`three_node_cluster.yaml`) and events (`events.yaml`) are shared under `beek_c3_family/common/`. The repair specifications in that directory are retained for CEGIS and are not consumed by this experiment. The builder maps the YAML topology key `node` to Kivi's `hostname` key.

The archived source snapshots are based on Beek (https://github.com/icebka/beek) and [Kivi commit `81e6c253`](https://github.com/bingzheliu/Kivi/commit/81e6c253573b0cc41727885948c1240892d1a6e2), with the local Kivi generator adaptations retained. The YAML construction does not invoke the native generator.

## Reproduction

Run from `formal-exhaustive-verifications/yaml-input/` in Bash on Linux.

### Step 1. Prepare the environment

Install Python 3 with `venv` and `pip`, and GCC. Use the bundled Beek, Kivi and SPIN rather than cloning new revisions or running `Kivi/install.sh`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install PyYAML==6.0.3

chmod +x Kivi/libs/Spin/Src/spin
mkdir -p Kivi/{results,temp}
python --version
python -c 'import yaml; print(yaml.__version__)'
gcc --version
Kivi/libs/Spin/Src/spin -V
```

Original execution was done with Fedora 44, Python 3.14.10, GCC 16.2.1 and SPIN 6.5.3. A later check used Python 3.13.5, PyYAML 6.0.3 and GCC 14.2.0 with that binary. Record the actual versions used. If SPIN cannot run, install Make and Bison (providing `yacc`) and rebuild from the bundled sources (`make -C Kivi/libs/Spin/Src clean`, then `make -C Kivi/libs/Spin/Src`).

### Step 2. Audit the models

```bash
python3 regression_c3_oracle_corrected.py --mode audit --output audit-results-new
```

Expected: `{'AUDIT_OK': 216}`. This does not invoke SPIN.

### Step 3. Verify one configuration

```bash
python3 regression_c3_oracle_corrected.py --mode full --case C3 \
    --pair 1 1 --output single-result-new
cat single-result-new/C3/h1z1/counterexample.txt
```

Expected: `S` (no feasible node). Repeat `--case` and `--pair H Z` to select several cases and assignments. `--mode smoke` selects three representative assignments per case (18 total).

Selective invocations into the same output directory retain the existing
per-assignment archives, but regenerate `summary.csv` and `matrices.txt`
for the current selection only. `--resume` also applies to the selected
assignments; it does not merge the aggregate reports. Use distinct output
directories for separate selections or include all required assignments
in a single invocation when a combined summary is needed.

### Step 4. Run the exhaustive sweep

```bash
set -o pipefail
python3 -u regression_c3_oracle_corrected.py --mode full \
    --output reproduced-results-new 2>&1 | tee reproduction-new.log
```

Expected: `{'MATCH': 216}`. Run sequentially against the same Kivi checkout. Use fresh output directories for independent runs and keep `results/` unchanged. To resume an interrupted full sweep, repeat the command with `--resume`; this skips stored `MATCH` results whose model hash and expected verdict still agree. Do not mix audit and verification outputs.

## Reading the results

Each archive is stored under `<output>/<case>/h<h>z<z>/`, for example `results/C3_B6/h1z6/`.

| File | Contents |
|---|---|
| `model.json` | Model submitted to Kivi. |
| `result.json` | Parameters, expected and observed verdicts, PAN errors and canonical model hash. |
| `*.pml` | Four generated PROMELA files. |
| `subprocesses.json`, `*.stdout.txt`, `*.stderr.txt` | Commands, success flags and SPIN/GCC/PAN logs. |
| `counterexample.txt`, `failure_details.txt` | Violation evidence, when present. |
| `exception.txt` | Diagnostic traceback on exception. |

`PASS` means a completed zero-error PAN search without a Kivi violation. `S` and `B` identify confirmed schedulability and balance violations, respectively. `INCOMPLETE` and `ERROR` do not establish a verdict. `MATCH` in the sweep report means agreement with the manual verdict, not necessarily `PASS`.
## Reports and comparison

The sweep generates `summary.csv` with the verdict of each assignment and `matrices.txt` with the expected and observed verdicts, arranged by `h` and `z`.

The previous experiment constructs the cases directly through Kivi's case generator. Since Beek operates on YAML documents, we must establish that both construction methods produce equivalent inputs to Kivi and that verifying those inputs yields the same results. Model comparison checks the initial state, parameter values, controllers, events and intents. Verdict comparison checks the outcome of each verification independently of the manual deductions.

### Historical YAML vs native Kivi

Compare the original YAML-based models and verdicts with those of the previous experiment:

```bash
python3 compare_input_models.py results ../kivi-case-generator/results \
    --output reports/input-models
python3 compare_with_native.py results ../kivi-case-generator/results \
    --output reports
```

The first script reconstructs both models, checks the archived model hashes and compares the model dictionaries before Kivi preprocessing. The only expected difference is the workload label (`name: app` vs `run: h1-app`), renamed consistently across objects and selectors. The second script compares the recorded verification verdicts.

Expected: 216 `MATCH_LABEL_RENAMED` model comparisons and 216 matching verdicts.

Reports: `input-models.csv`, `input-models.txt` and `differences.json` under `reports/input-models/`; `correspondence.csv` and `correspondence.txt` under `reports/`.

### New YAML vs historical YAML

Check whether the reproduced experiment generates the same models and verification outcomes as the original YAML-based experiment:

```bash
python3 compare_results.py results reproduced-results-new \
    --require-complete --output reports/comparison-new
```

The comparator matches assignments by `(case,h,z)`, checks model hashes and verification evidence, and compares verdicts and the four PROMELA files after normalizing absolute Kivi include paths. Counterexample and PAN error-count differences are reported separately.

Expected: 216 `MATCH`, with no `DIFFERENCE`, `INVALID` or `MISSING`. Reports: `comparison.csv` and `comparison.txt`. For partial reproductions, omit `--require-complete` and specify the corresponding results directory.

### New YAML vs native Kivi

Repeat the model and verdict correspondence checks using the newly reproduced YAML results:

```bash
python3 compare_input_models.py reproduced-results-new ../kivi-case-generator/results \
    --output reports/input-models-new
python3 compare_with_native.py reproduced-results-new ../kivi-case-generator/results \
    --output reports/native-new
```

Both comparisons should match all 216 assignments. The native verdict comparator requires the complete sweep; the structural comparator supports `--case` and `--pair` for selected configurations.

Compiler and SPIN versions may affect timings, search statistics and the first counterexample reported. Z3 is not involved.

The agreement between the two construction methods establishes the reference used to evaluate Beek's repairs. Correspondence with Kubernetes behavior is examined in the [Kind sweep](../../kind-exhaustive-correspond/).
