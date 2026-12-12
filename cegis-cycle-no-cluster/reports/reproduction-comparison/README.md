# CEGIS reproduction comparison

Common rounds: round-01, round-02, round-03. Matched campaigns: 72.
Formal reference: 216 matching configuration verdicts and model hashes.

| Treatment | Sequence matches | Final matches | Historical calls | Reproduced calls | Historical minimal | Reproduced minimal |
|---|---:|---:|---:|---:|---:|---:|
| T00 | 7/18 | 11/18 | 161 | 156 | 6/18 | 8/18 |
| T01 | 18/18 | 18/18 | 96 | 96 | 18/18 | 18/18 |
| T10 | 7/18 | 13/18 | 51 | 51 | 11/18 | 10/18 |
| T11 | 18/18 | 18/18 | 48 | 48 | 18/18 | 18/18 |

| Contrast | Historical mean calls saved | Reproduced mean calls saved |
|---|---:|---:|
| Rules without optimization | 6.111 | 5.833 |
| Rules with optimization | 2.667 | 2.667 |
| Optimization without rules | 3.611 | 3.333 |
| Optimization with rules | 0.167 | 0.167 |

Only common rounds are paired by case and treatment, not by campaign ID. Differences in nonoptimized sequences are reported, not treated as audit failures. Optimized sequence differences, if any, must be investigated. Timings and contrasts are descriptive; this is not a statistical equivalence test or a new verification.
