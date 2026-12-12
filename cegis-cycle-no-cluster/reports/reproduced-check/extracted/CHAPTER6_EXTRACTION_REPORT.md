# Beek chapter 6 — extracted evidence (automated; audit before publication)

This report is generated read-only from the user-provided campaign and formal directories.
It **does not** rerun Kivi/SPIN, establish semantic correctness of rules, or prove equivalence with Kivi's native C3.

## Coverage

- Finalized rounds included: **4**.
- CEGIS campaign records: **96**; PASS: **96**.
- Detailed candidate-history rows: **462**; iteration metric records: **462**.
- Formal verification records, if --formal supplied: **216**.
- Copied files in C3_B5/T11/round-01 representative: **43**.
- Audit issues/warnings: **0**. Inspect `audit_issues.csv`.

**Important replication:** round-01 is generally the source of the original 24-campaign example; do not count it twice without checking IDs.

## By treatment (successful campaigns only for timing/verification statistics)

| Treatment | Total | PASS | Minimal PASS | Calls total | Calls mean ± sample sd | Wall mean ± sample sd (s) |
|---|---:|---:|---:|---:|---:|---:|
| T00 | 24 | 24 | 9 | 202 | 8.42 ± 7.63 | 10.459 ± 9.658 |
| T10 | 24 | 24 | 14 | 68 | 2.83 ± 0.38 | 3.412 ± 0.549 |
| T01 | 24 | 24 | 24 | 128 | 5.33 ± 3.05 | 6.579 ± 4.000 |
| T11 | 24 | 24 | 24 | 64 | 2.67 ± 0.48 | 3.223 ± 0.692 |

## Formal verdicts (observed, not independently rechecked unless raw artifacts provided)

| Case | PASS | S | B | MATCH |
|---|---:|---:|---:|---:|
| C3 | 35 | 1 | 0 | 36 / 36 |
| C3_B2 | 5 | 1 | 30 | 36 / 36 |
| C3_B3 | 4 | 2 | 30 | 36 / 36 |
| C3_B4 | 3 | 3 | 30 | 36 / 36 |
| C3_B5 | 2 | 4 | 30 | 36 / 36 |
| C3_B6 | 1 | 5 | 30 | 36 / 36 |

## Critical interpretation limits

- `S` and `B` denote the first reported violation in these runs, not necessarily every violation possible.
- A `PASS` requires completed pan search with zero errors; a violation trace may stop the search early.
- `additional_candidates_eliminated` measures incremental exclusions beyond already-blocked assignments at fixed blockers. Do not sum across iterations as distinct assignments.
- The reasoning rules are manually established and narrowly conditioned on observed C3-family model/trace structures; this is not general-purpose semantic learning.
- The lexicographic objective is relative to each current solver query; compare final repairs with the exhaustive bounded minimum to assess outcomes.
- Report variability within *the same case and treatment*. Sequential fixed-order rounds may share environmental or order effects.
- Campaign wall time excludes initial Kivi model construction, per Beek instrumentation.
- The Beek `raw-trail.txt` is a reconstructed runner-compatible trace. Prefer original native verifier logs for primary evidence.
- `round-01` and the 24-campaign consolidated JSON may describe the *same* runs; deduplicate by campaign ID.

## Transfer to manuscript writer

Use this as an evidence index, **not** as final manuscript prose. Cite filenames/rows, inspect exceptions in `audit_issues.csv`,
and explicitly distinguish source data, arithmetic derived from source, and interpretation.
