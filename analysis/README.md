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

The generated CSV tables are written to `analysis/generated/`.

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

The analysis is descriptive. Comparisons between CEGIS treatments use
all within-case pairs rather than pairing runs by round number. The
online update strategies are separate experimental samples.
