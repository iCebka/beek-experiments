# Manuscript analysis

This directory contains supplementary derived evidence and a script for
recalculating the main quantitative results used in Chapters 6 and 7
of the Beek thesis.

## Reproduce the quantitative analysis

From the repository root:

```bash
python3 -m venv analysis/.venv
source analysis/.venv/bin/activate
pip install pandas==3.1.2
python analysis/reproduce.py
```

The 23 generated CSV tables are written to `analysis/generated/`.

The script uses the historical CEGIS reports, the retained operational
evidence in `chapter7/`, and the final online experiment reports.
It recalculates campaign statistics, repair-cost distributions,
verification counts, execution times, exhaustive verdict matrices,
formal/operational correspondence and online recovery statistics.
It also checks the C3 scheduling symmetry over the 36 assignments.

`chapter6/` retains two reference tables from the manuscript analysis.
`chapter7/` contains the derived Kind and online evidence and the
[C3 symmetry note](chapter7/C3_SYMMETRY.md).
Source-path fields in the retained CSVs refer to the original evidence
layout; the case and run identifiers identify the corresponding records
in the published experimental artifacts. Online timing summaries are
calculated from the final experiment reports, not the earlier timing
fields in `online_repair_runs.csv`.

No release assets are needed for this analysis. To reconstruct and audit
the underlying evidence from raw results, follow the READMEs of the
corresponding experiments.

## Evidence mapping

The retained tables are derived evidence, not a replacement for the raw
experiment archives. Paths below are relative to the repository root.

| Analysis input | Source and reconciliation |
| --- | --- |
| `cegis_campaigns.csv`, `formal_audit.csv` | `cegis-cycle-no-cluster/reports/results-analysis/20261202T092651390769Z/extracted/`; regenerate the CEGIS reports with the component's `scripts/analyze_runs.py`. Campaigns are identified by round, case and treatment; formal verdicts by `(case,h,z)`. |
| `analysis/chapter7/runtime_runs.csv` | Kind historical observations: `kind-exhaustive-correspond/reports/originals/runs.csv`. Regenerate them with `scripts/analyze_results.py originals` in the Kind directory. Match by case, assignment and run ID (`C3_pure` is `C3` in this analysis). Inspect `initial-state/`, `pods.json`, `hpa.json`, `deployment.json` and `events.json` in the corresponding raw snapshots. |
| `analysis/chapter7/C3_symmetry_matrix.csv` | The 36 C3 assignments, their initial worker counts and the two spread limits. The [symmetry note](chapter7/C3_SYMMETRY.md) defines the permutation; `reproduce.py` independently enumerates both eligible-worker sets and checks the verdicts. |
| `analysis/chapter7/online_repair_runs.csv` | Historical direct and revision-scoped runs. Use each online component's `scripts/analyze_online_runs.py` and match by strategy, case and run ID. Recovery observations are traceable to `summary.json`, the fault and final runtime snapshots, and the run timeline. |
| Online timing inputs | `cegis-cycle-running-cluster/pure-rolling/reports/results-analysis/20261202T113340770569Z/runs.csv` and `cegis-cycle-running-cluster/rolling-with-revision/reports/results-analysis/20261202T113347633448Z/runs.csv`. These reports provide the five timing quantities used by `reproduce.py`. |

The component READMEs give the raw restoration and analysis commands.
There is no single command that rebuilds all the retained Chapter 7
intermediate CSVs from the raw archives.

The analysis is descriptive. Comparisons between CEGIS treatments use
all within-case pairs rather than pairing runs by round number. The
online update strategies are separate experimental samples.

## Manuscript tables and figure data

See [manuscript/README.md](manuscript/README.md) for scripts that generate the
nine numbered tables, the numerical data underlying the five result figures,
and the first-round search maps of Appendix A directly from the retained
historical evidence. These are supplementary presentation-level exports and
require no new experimental executions or release downloads.