# Online repair analysis

Mode: rolling-with-revision
Completed runs: 25; pending directories: 0.
Formal matches: 70/70.
Errors: 0; evidence notes: 4.

| Case | Runs | Formal calls | Recorded schedulability recovery | Recorded balance recovery | Final node skews |
|---|---:|---:|---:|---:|---|
| C3_B2 | 5 | 10 | 5 | 5 | [0, 0, 0, 0, 0] |
| C3_B3 | 5 | 15 | 5 | 5 | [0, 0, 0, 0, 0] |
| C3_B4 | 5 | 15 | 5 | 5 | [0, 0, 0, 0, 0] |
| C3_B5 | 5 | 15 | 5 | 5 | [0, 0, 0, 0, 0] |
| C3_B6 | 5 | 15 | 5 | 5 | [0, 0, 0, 0, 0] |

The balance outcome is not applicable to C3. A nonconfirmed balance is an experimental outcome, not an audit error. The recorder samples are asynchronous with the notebook recovery polling. Consecutive successful sample spans provide additional evidence, not proof of continuous stability. See issues.csv for limitations. Revision-scoped actuation and HPA demand control are not formally synthesized repairs.
