# Online repair analysis

Mode: rolling-with-revision
Completed runs: 1; pending directories: 0.
Formal matches: 3/3.
Errors: 0; evidence notes: 0.

| Case | Runs | Formal calls | Recorded schedulability recovery | Recorded balance recovery | Final node skews |
|---|---:|---:|---:|---:|---|
| C3_B3 | 1 | 3 | 1 | 1 | [0] |

The balance outcome is not applicable to C3. A nonconfirmed balance is an experimental outcome, not an audit error. The recorder samples are asynchronous with the notebook recovery polling. Consecutive successful sample spans provide additional evidence, not proof of continuous stability. See issues.csv for limitations. Revision-scoped actuation and HPA demand control are not formally synthesized repairs.
