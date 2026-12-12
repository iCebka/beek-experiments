# Manuscript tables and figure data

This supplementary, read-only analysis reconstructs the nine numbered tables
and the numerical content of the five figures in Chapters 6 and 7 of the Beek
thesis (`testmanuscrito_v06.pdf`), as well as the search maps in Appendix A.
It uses the historical experimental records; it does not run Beek, Kivi or
Kubernetes or change the experiment implementation or archived results.

## Run

From the repository root, use the Python environment described in
[`analysis/README.md`](../README.md):

```bash
python3 -m venv analysis/.venv
source analysis/.venv/bin/activate
pip install pandas==3.1.2
python analysis/manuscript/generate_tables.py
python analysis/manuscript/generate_figure_data.py
```

The scripts do not require the output of `analysis/reproduce.py` or downloaded
release assets. They read the retained historical exports directly and write
only to `analysis/generated/manuscript/`. Outputs are nine CSV tables, nine
corresponding LaTeX `tabular` fragments (requiring `booktabs`), five figure-data
CSVs, and one Appendix A data CSV. The table fragments preserve the numerical
contents and row/column order, not the manuscript's typesetting, captions or
labels. Values are rounded only for display; figure data retain the underlying
numerical precision. Running the scripts again replaces these generated files.

## Sources and calculations

The following names denote inputs relative to the repository root:

- **CEGIS**: `cegis-cycle-no-cluster/reports/results-analysis/20261202T092651390769Z/extracted/`.
  Use the historical exports, not the reproduced campaigns. The component README
  describes how to regenerate these exports from the original archives.
- **Kind**: `analysis/chapter7/runtime_runs.csv`.
- **Online**: `analysis/chapter7/online_repair_runs.csv`.
- **Samples**: `analysis/manuscript/online_runtime_samples.csv` (see provenance below).

| Output | Inputs | Calculation / selection |
| --- | --- | --- |
| `table_6_1` | CEGIS `formal_audit.csv` | Count observed PASS/S/B and observed = expected, by case and overall. |
| `table_6_2` | CEGIS `cegis_campaigns.csv` | Verification count per campaign, grouped by case and treatment; mean and range if variable, total across the 60 campaigns in a treatment. |
| `table_6_3` | CEGIS `formal_audit.csv`, `cegis_campaigns.csv` | Enumerate PASS assignments, minimize lexicographic cost (number of changed fields, total absolute distance from (1,1)), count accepted minimum-cost repairs; cross-check recorded minimality. |
| `table_6_4` | CEGIS `cegis_campaigns.csv` | Difference of treatment means and totals; no pairing by round. |
| `table_6_5` | CEGIS `cegis_iteration_metrics.csv`, `cegis_campaigns.csv` | Sum incremental additional exclusions beyond blocking clauses within each campaign; cross-check campaign totals and report distinct values within each condition. |
| `table_6_6` | CEGIS `cegis_campaigns.csv` | Wall-time mean, sample SD (ddof=1), median, min/max and sum. |
| `table_6_7` | CEGIS `cegis_iteration_metrics.csv`, `cegis_campaigns.csv` | Sum stage and subprocess measurements; shares use unrounded total wall time. See timing notes below. |
| `table_7_1` | Kind | Historical C3_B6 assignments (1,1), (1,6), (2,6); HPA desired counts, final worker distribution, Ready / requested, verdict. |
| `table_7_2` | Online | Historical extended-case recovery counts by strategy, using `recovery_recomputed`; C3 excluded because balance does not apply. |
| `figure_6_1.csv` | CEGIS `formal_audit.csv` | 216 observed verdicts keyed by case, h, z. |
| `figure_6_2.csv` | CEGIS `cegis_candidate_history.csv`, `cegis_constraints.csv`, `cegis_iteration_metrics.csv`, `cegis_campaigns.csv`, `formal_audit.csv` | First-round C3_B5/T01 and T11: 72 grid cells, verification order, exhaustive verdict and exclusions beyond blocking clauses. Evaluate the recorded cumulative learned constraints on the finite domain and check the incremental exclusion counts. |
| `appendix_A_1.csv` | Same as Figure 6.2 | All 24 first-round case/treatment maps, 864 cells. |
| `figure_6_3.csv` | CEGIS `cegis_iteration_metrics.csv`, `cegis_campaigns.csv` | First-round C3_B5/T01 and T11, sum SPIN/GCC/PAN search/replay; rest = total minus these four. Synthesis is part of rest. |
| `figure_7_1.csv` | Online | Final counts of workers 1, 2, 3 for each extended case and strategy. Collapse runs only when all observed distributions coincide. |
| `figure_7_2.csv` | Samples, Online | Two historical C3_B6 runs; sample time relative to patch, assigned Pod counts and max-minus-min skew. Use `in_plot_window=True` for the plotted points; the full selected histories are exported to retain the evidence for the final annotation. |

For Figure 7.2 the historical run IDs are:

- Direct: `20261120T012017015219Z-404cef`.
- Revision-scoped: `20261119T233210972785Z-26bee4`.

The display window is -10 to 70 seconds after the patch. The direct series has
13 points in this window and the scoped series has 11. The last archived direct
sample is at 432.592 seconds (rounded to 433 in the figure). These are sampled
observations, not a continuous trace or a proof that an intent always held.
The plotting offsets and annotation placement in the original TikZ drawings
are editorial; this export preserves the measured values, not those offsets.

## Provenance of retained samples

`online_runtime_samples.csv` is the unchanged derived export from the original
Chapter 7 scientific audit. It contains 1,221 samples for the 35 historical
online runs. It is retained here because the other analysis CSVs do not contain
the time series needed for Figure 7.2. The generator checks run identities
against the retained online outcomes and recomputes assigned Pod counts and skew.
`source_archive` and `source_path` identify the earlier evidence layout, not
additional archives required to run these scripts. Each row's `source_line`
locates its underlying JSONL record. In the published release layout the
corresponding raw file is:

- Direct: `cegis-cycle-running-cluster/pure-rolling/results/<case>/<run_id>/runtime-samples.jsonl`.
- Scoped: `cegis-cycle-running-cluster/rolling-with-revision/results/<case>/<run_id>/runtime-samples.jsonl`.

The figure export includes `published_source_path` to facilitate inspection
once the original online artifacts have been restored. The historical sample
export is not regenerated from raw logs by these scripts. Follow the online
experiment READMEs to restore and audit the original runs.

## Timing and interpretation notes

- Campaign timings exclude the construction of the initial model, as in Chapter 6.
- The verification time includes its four measured subprocesses. The row called
  `Saving of records` in Table 6.7 is the **residual** of verification and artifact
  time after subtracting SPIN, GCC, PAN search and replay. It is not a separately
  instrumented measurement of file writing. The generated row identifies it as
  such. `Other steps` is the residual of total campaign wall time after subtracting
  verification, reconstruction, materialization, synthesis and reasoning.
- Shares are computed from full-precision historical times. The SPIN share is
  approximately 5.59454%, which was round to 5.60% printed in manuscript.
- Table 7.2 reconstructs recorded endpoint recovery classifications. The retained
  asynchronous runtime samples do not independently cover the entire 30-second
  decision window in every historical run. The scripts do not claim to reconstruct
  missing decision samples or to verify continuous stability.
- New executions may vary in timing, unoptimized solver choices and operational
  rollout outcomes. Reproduction of the historical tables is distinct from running
  new experiments. The scripts do not replace the experimental analysis/audit
  procedures and do not generate the manuscript's prose, mathematical arguments,
  conceptual diagrams or final typesetting.
