# CEGIS reproduction comparison

Common rounds: round-01, round-02, round-03, round-04. Matched campaigns: 96.
Formal reference: 216 matching configuration verdicts and model hashes.

| Treatment | Sequence matches | Final matches | Historical calls | Reproduced calls | Historical minimal | Reproduced minimal |
|---|---:|---:|---:|---:|---:|---:|
| T00 | 7/24 | 14/24 | 202 | 202 | 9/24 | 9/24 |
| T01 | 24/24 | 24/24 | 128 | 128 | 24/24 | 24/24 |
| T10 | 8/24 | 16/24 | 68 | 68 | 14/24 | 14/24 |
| T11 | 24/24 | 24/24 | 64 | 64 | 24/24 | 24/24 |

| Contrast | Historical mean calls saved | Reproduced mean calls saved |
|---|---:|---:|
| Rules without optimization | 5.583 | 5.583 |
| Rules with optimization | 2.667 | 2.667 |
| Optimization without rules | 3.083 | 3.083 |
| Optimization with rules | 0.167 | 0.167 |

Only common rounds are paired by case and treatment, not by campaign ID. Differences in nonoptimized sequences are reported, not treated as audit failures. Optimized sequence differences, if any, must be investigated. Timings and contrasts are descriptive; this is not a statistical equivalence test or a new verification.
