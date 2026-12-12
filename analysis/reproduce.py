from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "analysis/generated"
OUT.mkdir(exist_ok=True)

CH6 = ROOT / (
    "cegis-cycle-no-cluster/reports/results-analysis/"
    "20261202T092651390769Z/extracted"
)

CH7 = ROOT / "analysis/chapter7"


def save(name, table):
    table.to_csv(OUT / f"{name}.csv")
    print(f"\n=== {name} ===")
    print(table.to_string())


# Chapter 6: CEGIS campaigns

c = pd.read_csv(CH6 / "cegis_campaigns.csv")
f = pd.read_csv(CH6 / "formal_audit.csv")

assert len(c) == 240
assert len(f) == 216

for keys, name in [
    (["treatment"], "ch6_by_treatment"),
    (["case", "treatment"], "ch6_by_case_treatment"),
]:
    summary = c.groupby(keys).agg(
        campaigns=("campaign_id", "size"),
        minimum_cost=("globally_minimal", "sum"),
        verifications=("total_verifications", "sum"),
        calls_mean=("total_verifications", "mean"),
        calls_median=("total_verifications", "median"),
        calls_sd=("total_verifications", "std"),
        calls_min=("total_verifications", "min"),
        calls_max=("total_verifications", "max"),
        time_mean_s=("total_wall_time_s", "mean"),
        time_median_s=("total_wall_time_s", "median"),
        time_sd_s=("total_wall_time_s", "std"),
    )

    save(name, summary)


# Repair cost distribution

save(
    "ch6_repair_cost_distribution",
    c.groupby(
        ["case", "treatment", "cost_changes", "cost_distance"]
    ).size().rename("campaigns")
)


# Verification-count distribution

save(
    "ch6_verification_distribution",
    pd.crosstab(c.total_verifications, c.treatment)
)


# Execution time decomposition

columns = [
    "total_wall_time_s",
    "verification_wall_time_s",
    "reasoning_wall_time_s",
    "synthesis_wall_time_s",
]

timing = c.groupby("treatment")[columns].sum()

timing["verification_share"] = (
    timing.verification_wall_time_s /
    timing.total_wall_time_s
)

save("ch6_time_decomposition", timing)

print(
    "\nOverall verification share:",
    c.verification_wall_time_s.sum() /
    c.total_wall_time_s.sum()
)


# Distribution comparison: no arbitrary round pairing

a = c[c.treatment == "T00"]
b = c[c.treatment == "T10"]

pairs = a.merge(b, on="case", suffixes=("_00", "_10"))

delta = (
    pairs.total_verifications_00 -
    pairs.total_verifications_10
)

save(
    "ch6_vault_comparison",
    pd.Series({
        "comparisons": len(delta),
        "vault_fewer": int((delta > 0).sum()),
        "equal": int((delta == 0).sum()),
        "vault_more": int((delta < 0).sum()),
    }, name="count")
)


# Exhaustive formal verdicts

save(
    "formal_verdict_counts",
    pd.crosstab(f.case, f.observed)
)

for case, group in f.groupby("case"):
    save(
        f"formal_matrix_{case}",
        group.pivot(index="h", columns="z", values="observed")
    )


# Chapter 7: operational correspondence

k = pd.read_csv(CH7 / "runtime_runs.csv")

assert len(k) == 216

save(
    "ch7_kind_verdict_counts",
    pd.crosstab(k.case, k.runtime_class)
)

save(
    "ch7_formal_runtime_correspondence",
    pd.crosstab(k.case, k.correspondence)
)

for case, group in k.groupby("case"):
    save(
        f"kind_matrix_{case}",
        group.pivot(
            index="h",
            columns="z",
            values="runtime_class"
        )
    )


# Cross-check the formal and operational verdicts by assignment.

comparison = f[["case", "h", "z", "observed"]].merge(
    k[["case", "h", "z", "formal_class", "runtime_class"]],
    on=["case", "h", "z"],
    validate="one_to_one",
)
assert len(comparison) == 216
assert comparison.observed.eq(comparison.formal_class).all()
assert comparison.observed.eq(comparison.runtime_class).all()


# C3: enumerate eligible workers under the two topology-spread constraints.

def eligible_workers(counts, h, z):
    zones = (counts[0] + counts[1], counts[2])
    return [
        i + 1
        for i, count in enumerate(counts)
        if count + 1 - min(counts) <= h
        and zones[0 if i < 2 else 1] + 1 - min(zones) <= z
    ]


symmetry = pd.read_csv(CH7 / "C3_symmetry_matrix.csv")
assert len(symmetry) == 36
assert set(zip(symmetry.h, symmetry.z)) == {
    (h, z) for h in range(1, 7) for z in range(1, 7)
}

swap = {1: 2, 2: 1, 3: 3}
c3 = comparison[comparison.case == "C3"].set_index(["h", "z"])
assert len(c3) == 36

for row in symmetry.itertuples(index=False):
    original = eligible_workers((2, 1, 2), row.h, row.z)
    observed = eligible_workers((1, 2, 2), row.h, row.z)
    assert original == json.loads(row.eligible_formal)
    assert observed == json.loads(row.eligible_kind)
    assert sorted(swap[i] for i in original) == observed
    verdict = "PASS" if original else "S"
    assert row.formal_class == row.observed_runtime_class == verdict
    assert c3.loc[(row.h, row.z), "observed"] == verdict

print("\nC3 symmetry: all 36 assignments checked.")


# Online repair outcomes

o = pd.read_csv(CH7 / "online_repair_runs.csv")

assert len(o) == 35

save(
    "ch7_online_recovery",
    o.groupby(["strategy", "case"]).agg(
        runs=("run_id", "size"),
        schedulability_recovered=(
            "final_scheduling_recovered_computed", "sum"
        ),
        full_recovery=("recovery_recomputed", "sum"),
    )
)


# Online timings from the final retained reports

ONLINE = ROOT / "cegis-cycle-running-cluster"

reports = {
    "direct": ONLINE / (
        "pure-rolling/reports/results-analysis/"
        "20261202T113340770569Z/runs.csv"
    ),
    "scoped": ONLINE / (
        "rolling-with-revision/reports/results-analysis/"
        "20261202T113347633448Z/runs.csv"
    ),
}

runs = pd.concat([
    pd.read_csv(path).assign(strategy=strategy)
    for strategy, path in reports.items()
], ignore_index=True)

assert len(runs) == 35

save(
    "ch7_online_timings",
    runs.groupby(["strategy", "case"])[[
        "formal_time_s",
        "verification_time_s",
        "fault_to_patch_s",
        "patch_to_rollout_s",
        "patch_to_summary_s",
    ]].agg(["mean", "median", "std", "min", "max"])
)

print(f"\nAnalysis generated in {OUT}")
