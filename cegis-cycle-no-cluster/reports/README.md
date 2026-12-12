
# Retained analysis reports

## Historical campaigns

`results-analysis/20261202T092651390769Z/`

Ten rounds, 240 campaigns, 1,150 verification calls, 1,150 formal matches, 48,868 primary checks passed, 31 derived checks passed and zero reported issues.

## Reproduction

`reproduced-results-analysis/20261202T092640400178Z/`

Rounds 01–03, 72 campaigns, 351 verification calls, 351 formal matches, 14,902 primary checks passed, 31 derived checks passed and zero reported issues. Both analyses used the full 216-configuration formal reference.

Each directory contains `analysis.json`, `artifact-audit/`, `extracted/` and `extracted.zip`. The extracted directory includes the derived audit JSON.

## Extended reproduction

`reproduced-check/`

Rounds 01–04, 96 campaigns, 462 verification calls,
462 formal matches, 19,629 primary checks passed
and zero reported issues.

This extends the initial three-round reproduction
without replacing its retained analysis.

## Comparison

`reproduction-comparison/` contains the completed comparison for the three common rounds:

| Measure | Result |
|---|---:|
| Reference verdicts and model hashes matching | 216/216 |
| Campaigns paired | 72 |
| Identical candidate sequences | 50/72 |
| Identical histories | 50/72 |
| Identical optimized sequences | 36/36 |
| Globally minimal reproduced optimized repairs | 36/36 |
| Identical nonoptimized sequences | 14/36 |
| Different nonoptimized sequences | 22/36 |

The comparator writes `campaigns.csv`, `by_treatment.csv`, `by_case_treatment.csv`, `contrasts.csv`, `summary.json` and its own `README.md`. The seven remaining historical rounds have no reproduced counterparts. To regenerate the comparison from the experiment root without overwriting the existing report:

```sh
python3 scripts/compare_reproductions.py \
    reports/results-analysis/20261202T092651390769Z/extracted \
    reports/reproduced-results-analysis/20261202T092640400178Z/extracted \
    --output reports/reproduction-comparison-rerun
```

## Interpretation of the observed differences

All 22 differences in candidate sequences occurred in treatments without an optimization objective. The 36 campaigns with optimization reproduced their original candidate sequences and reached globally minimal repairs. All 72 reproduced campaigns returned valid repairs, and every verification result matched the corresponding configuration in the exhaustive formal reference.

The differences observed in the nonoptimized treatments are consistent with the explanation provided by Leonardo de Moura, coauthor of the original Z3 paper [1], in a discussion concerning repeated satisfiability queries [2]. Z3 assigns internal identifiers to expressions and uses these identifiers to resolve ties in some of its search heuristics. The creation and deletion of expressions during successive queries can therefore affect which satisfying assignment is returned, even when the problem remains unchanged. This concerns the selection of a satisfying model rather than the satisfiability of the formula itself.

## Z3 context diagnostics

The `z3-diagnostic/` directory contains the results of additional experiments conducted to examine this behavior. The experiments used Z3 5.3.1.0, with both `smt.random_seed` and `sat.random_seed` retaining their default value of zero.

The same satisfiability problem was solved 30 times under each of three conditions:

| Condition | Queries | Distinct satisfying assignments |
|---|---:|---:|
| Shared context, reconstructed expressions | 30 | 10 |
| Shared context, reused expressions | 30 | 10 |
| Independent context per query | 30 | 1 |

Each query constructed a new `Optimize` instance. The two shared-context conditions produced identical sequences of assignments, while the independent-context condition returned the same assignment in every repetition. The input formula and its expression identifiers remained unchanged.

These results establish that constructing a new `Optimize` instance does not eliminate the observed dependence on the shared Z3 context. They also show that changes to the identifiers of the input expressions are not necessary for this behavior to occur.

The inspected Z3 source contains context-level mechanisms for assigning and recycling expression identifiers, generating auxiliary symbols, and ordering expressions during internal transformations. These mechanisms provide a possible explanation consistent with de Moura's account. The particular internal transformation or heuristic responsible for the observed differences was not isolated.

## Preservation of the original synthesis procedure

The original synthesis procedure was retained to preserve the distinction between the experimental treatments. In T00 and T10, the synthesis problem specifies which assignments are admissible without establishing a preference among them. In T01 and T11, the optimization objective establishes a preference based on repair cost, followed by lexicographic tie-breaking.

Introducing lexicographic tie-breaking into the nonoptimized treatments would impose an additional preference over satisfying assignments. Although such a preference could produce repeatable candidate sequences, it would also influence the order in which the repair space is explored and consequently affect the number of verification calls. The resulting treatments would no longer represent the original unrestricted selection of satisfying assignments.

Creating an independent Z3 context for every synthesis query was also considered. While this eliminated the observed variability in the isolated diagnostic, it would change the original execution procedure and would not establish a general guarantee of canonical model selection.

For these reasons, the implementation and experimental treatments were preserved. Reproduction of the nonoptimized treatments is assessed through the validity of the returned repairs, correspondence with the exhaustive verification results, and descriptive comparison of repair costs and search effort. Exact candidate-sequence correspondence is reported but is not required for these treatments.

The repeated campaigns characterize the observed variability under the execution procedure used in the experiment. They are not treated as independent random samples of the repair space.

## References

[1] L. de Moura and N. Bjørner. *Z3: An Efficient SMT Solver*. Tools and Algorithms for the Construction and Analysis of Systems (TACAS), LNCS 4963, pp. 337–340, 2008. https://doi.org/10.1007/978-3-540-78800-3_24

[2] L. de Moura. Answer to *Randomness in Z3 Results*. Stack Overflow, March 31, 2013. https://stackoverflow.com/questions/15731179/randomness-in-z3-results