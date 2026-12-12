# Online repair analysis

Mode: pure-rolling
Completed runs: 10; pending directories: 0.
Formal matches: 24/24.
Errors: 0; evidence notes: 1.

| Case | Runs | Formal calls | Recorded schedulability recovery | Recorded balance recovery | Final node skews |
|---|---:|---:|---:|---:|---|
| C3 | 5 | 10 | 5 | N/A | [2, 2, 2, 2, 2] |
| C3_B2 | 1 | 2 | 1 | 0 | [2] |
| C3_B3 | 1 | 3 | 1 | 0 | [2] |
| C3_B4 | 1 | 3 | 1 | 1 | [0] |
| C3_B5 | 1 | 3 | 1 | 1 | [0] |
| C3_B6 | 1 | 3 | 1 | 0 | [2] |

The balance outcome is not applicable to C3. A nonconfirmed balance is an experimental outcome, not an audit error. The recorder samples are asynchronous with the notebook recovery polling. Consecutive successful sample spans provide additional evidence, not proof of continuous stability. See issues.csv for limitations. Revision-scoped actuation and HPA demand control are not formally synthesized repairs.
