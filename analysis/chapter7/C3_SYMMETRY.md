# C3: scheduling equivalence under worker permutation

The C3 experiment compares the schedulability of one additional Pod
requested by the Horizontal Pod Autoscaler (HPA) across the 36
assignments of the node and zone `maxSkew` parameters, denoted by `h`
and `z`. The correspondence criterion is the outcome of this scheduling
question, rather than the identity of the worker on which a Pod is placed.

## Symmetry of the initial placement

The formal reference starts with application Pod counts `(2,1,2)`,
whereas the historical Kind runs start with `(1,2,2)`. In both cases,
workers 1 and 2 belong to zone A and worker 3 belongs to zone B.
The Kind initial snapshots confirm the same reported worker capacity
and allocatable resources, no distinguishing taints, and no node
selector or node affinity for the application Pods. Both hard
topology-spread constraints select the same application Pods.

Exchanging workers 1 and 2 transforms one placement into the other
while preserving zone membership, the zone counts `(3,2)`, and the
multiset of worker counts `{1,2,2}`. The worker identities distinguish
topology domains but introduce no preference between the two zone-A
workers in the spread predicates. The experimental placement check
also admits either ordering of the counts on these two workers.

## Preservation of scheduling eligibility

Let `p[i]` be the number of matching Pods on worker `i`, and let `Z[A]`
and `Z[B]` be the corresponding zone counts. For the addition of one
matching Pod, a worker satisfies the two `DoNotSchedule` topology-spread
constraints in C3 when:

- `p[i] + 1 - min(p) <= h`;
- `Z[zone(i)] + 1 - min(Z) <= z`.

Let `E(p,h,z)` be the set of workers satisfying both predicates, and
let `pi` exchange workers 1 and 2 while fixing worker 3. Since the
permutation preserves zone membership and both minima, the skew
expressions for worker `i` before the exchange equal those for worker
`pi(i)` after the exchange. Consequently,

`E(pi(p),h,z) = pi(E(p,h,z))`.

In particular, the eligible set is empty in one placement if and only
if it is empty in the other. Thus the two placements are equivalent
with respect to the existence of a placement satisfying the spread
constraints, for every assignment in the studied parameter domain.

## Experimental confirmation

The [C3 symmetry matrix](C3_symmetry_matrix.csv) records the eligible
worker sets and observed verdicts for all 36 assignments. The analysis
script independently enumerates the sets and checks their correspondence
under the permutation, together with the formal and Kind verdicts.

| `(h,z)` | Eligible workers: formal | Eligible workers: Kind |
| --- | --- | --- |
| `(1,1)` | None | None |
| `(1,2)` | 2 | 1 |
| `(2,1)` | 3 | 3 |
| `(2,2)` | 1, 2, 3 | 1, 2, 3 |

All 36 assignments preserve eligibility under the permutation. Both
the formal reference and Kind classify `(1,1)` as a scheduling failure
and the remaining 35 assignments as schedulable. This confirms the
choice of treating the two initial placements as equivalent for the
schedulability comparison in C3.

## Scope of the correspondence

The comparison is conditioned on the HPA requesting the sixth Pod,
an event observed in all 36 Kind runs. The CPU stimulus is used to
produce this event; its precise worker association is not part of the
scheduling predicate being compared. Although the stimulus is not
itself permuted between the formal and operational executions, the
fixed Pod CPU requests (100m) and available worker capacity did not
introduce a decisive resource constraint in the observed outcomes.
The established equivalence therefore concerns the placement question
at the requested scale-up, not the entire controller trajectory.

The 180 configurations of the extended C3 cases have matching initial
worker counts and require no such permutation. Together with the 36
C3 configurations, they yield agreement in the evaluated property
outcomes for all 216 configurations. The C3 symmetry argument supplies
the justification for including its 36 configurations in that
comparison without requiring identical worker labels or a literal
replay of the formal counterexample.
