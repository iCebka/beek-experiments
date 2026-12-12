#!/usr/bin/env python3
"""Consolidate Beek C3-family chapter-6 experiments, read only, stdlib only.

Usage:
    python3 collect_beek_chapter6.py \
      --runs ~/icebka/usfq/thesis/code/beek-v010/beek_runs \
      --formal ~/icebka/usfq/thesis/code/last-beek/beek_regression_final \
      --output ~/beek_chapter6_export

No verification is re-executed. No Beek/Kivi files are modified.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import statistics as stats
import sys
import zipfile
from round_selection import select_rounds

CASES = ("C3", "C3_B2", "C3_B3", "C3_B4", "C3_B5", "C3_B6")
TREATMENTS = ("T00", "T10", "T01", "T11")
ATTR = {"T00": ("none", "none"), "T10": ("vault", "none"),
        "T01": ("none", "min_changes_then_distance"),
        "T11": ("vault", "min_changes_then_distance")}
FIELDS = [
    "round", "case", "treatment", "experiment", "engine", "objective", "campaign_id",
    "status", "verified_h", "verified_z", "reference_valid", "matches_reference_recorded",
    "cost_changes", "cost_distance", "globally_minimal", "total_verifications",
    "z3_check_count", "constraints_generated", "constraints_accepted",
    "additional_candidates_eliminated", "total_wall_time_s", "verification_wall_time_s",
    "reasoning_wall_time_s", "synthesis_wall_time_s", "verification_share",
    "primary_summary_file", "campaign_summary_file", "campaign_summary_found"
]


def load_json(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def csv_write(path: Path, rows, fieldnames=None):
    rows = list(rows)
    if fieldnames is None:
        fieldnames = list(dict.fromkeys(k for row in rows for k in row.keys()))
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: encode_cell(row.get(k)) for k in fieldnames})


def encode_cell(x):
    if x is None:
        return ""
    if isinstance(x, (dict, list)):
        return json.dumps(x, sort_keys=True, ensure_ascii=False)
    return x


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def oracle(case, h, z):
    if case == "C3":
        return "S" if (h, z) == (1, 1) else "PASS"
    k = int(case.rsplit("B", 1)[1])
    return "B" if h >= 2 else "S" if z < k else "PASS"


def cost(h, z):
    return (int(h != 1) + int(z != 1), abs(h - 1) + abs(z - 1))


MINIMUMS = {
    case: min(cost(h, z) for h in range(1, 7) for z in range(1, 7)
              if oracle(case, h, z) == "PASS") for case in CASES
}


def treatment(e):
    pair = (e.get("engine"), e.get("objective"))
    for label, settings in ATTR.items():
        if pair == settings:
            return label
    return "UNKNOWN"


def metric_summary(nums):
    nums = [float(x) for x in nums if x is not None]
    if not nums:
        return {"n": 0, "mean": None, "median": None, "stdev": None, "min": None, "max": None}
    return {"n": len(nums), "mean": stats.mean(nums), "median": stats.median(nums),
            "stdev": stats.stdev(nums) if len(nums) >= 2 else None,
            "min": min(nums), "max": max(nums)}


def summarize_group(rows, group):
    good = [r for r in rows if r["status"] == "PASS"]
    v = metric_summary([r["total_verifications"] for r in good])
    t = metric_summary([r["total_wall_time_s"] for r in good])
    p = metric_summary([r["verification_share"] for r in good])
    return {**group, "campaigns": len(rows), "pass": len(good),
            "nonpass": len(rows)-len(good),
            "globally_minimal_pass": sum(r["globally_minimal"] is True for r in good),
            "verifications_sum": sum(r["total_verifications"] for r in good),
            "total_wall_time_sum_s": sum(r["total_wall_time_s"] for r in good),
            **{f"verifications_{k}": val for k, val in v.items()},
            **{f"wall_s_{k}": val for k, val in t.items()},
            **{f"verification_share_{k}": val for k, val in p.items()}}


def nested_value(d, *ks):
    for k in ks:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def extract_campaign(round_dir, e, out, issues, provenance, history, iterations, constraints):
    case = e.get("case")
    raw_cp = e.get("campaign_dir") or ""
    campaign_id = Path(raw_cp).name if raw_cp else ""
    campaign_path = round_dir / str(case) / campaign_id / "campaign-summary.json"
    if not campaign_path.exists() and campaign_id:
        found = list((round_dir / str(case)).glob(f"*/campaign-summary.json"))
        found = [p for p in found if p.parent.name == campaign_id]
        if len(found) == 1:
            campaign_path = found[0]
    exists = campaign_path.is_file()
    label = treatment(e)
    cand = e.get("verified_candidate")
    h = cand.get("hostname_skew") if isinstance(cand, dict) else None
    z = cand.get("zone_skew") if isinstance(cand, dict) else None
    valid = oracle(case, h, z) == "PASS" if case in CASES and isinstance(h, int) and isinstance(z, int) else None
    c = cost(h, z) if isinstance(h, int) and isinstance(z, int) else (None, None)
    minimal = c == MINIMUMS[case] if c[0] is not None and case in MINIMUMS else None
    total = e.get("total_wall_time_s")
    ver = e.get("verification_wall_time_s")
    record = {
        "round": round_dir.name, "case": case, "treatment": label,
        "experiment": e.get("experiment"), "engine": e.get("engine"),
        "objective": e.get("objective"), "campaign_id": campaign_id,
        "status": e.get("status"), "verified_h": h, "verified_z": z,
        "reference_valid": valid, "matches_reference_recorded": e.get("matches_reference"),
        "cost_changes": c[0], "cost_distance": c[1], "globally_minimal": minimal,
        "total_verifications": e.get("total_verifications"), "z3_check_count": e.get("z3_check_count"),
        "constraints_generated": e.get("constraints_generated"), "constraints_accepted": e.get("constraints_accepted"),
        "additional_candidates_eliminated": e.get("additional_candidates_eliminated"),
        "total_wall_time_s": total, "verification_wall_time_s": ver,
        "reasoning_wall_time_s": e.get("reasoning_wall_time_s"),
        "synthesis_wall_time_s": e.get("synthesis_wall_time_s"),
        "verification_share": ver / total if isinstance(total, (int,float)) and total > 0 and isinstance(ver, (int,float)) else None,
        "primary_summary_file": str(round_dir / "c3_family_experiment_summary.json"),
        "campaign_summary_file": str(campaign_path) if exists else "",
        "campaign_summary_found": exists,
    }
    if label == "UNKNOWN":
        issues.append({"severity":"ERROR", "unit":f"{round_dir.name}/{case}/{campaign_id}","issue":"Unknown treatment settings"})
    if valid is False and e.get("status") == "PASS":
        issues.append({"severity":"ERROR", "unit":f"{round_dir.name}/{case}/{campaign_id}","issue":"PASS candidate invalid under reference matrix"})
    if exists:
        provenance.append({"source_file":str(campaign_path),"sha256":sha256(campaign_path)})
        try:
            raw = load_json(campaign_path)
        except (OSError, ValueError) as ex:
            issues.append({"severity":"ERROR", "unit":str(campaign_path),"issue":f"Unreadable: {ex}"})
            return record
        for k in ("status", "case", "total_verifications", "verified_candidate"):
            if raw.get(k) != e.get(k):
                issues.append({"severity":"ERROR", "unit":str(campaign_path),"issue":f"Mismatch versus round summary: {k}"})
        rows = raw.get("history") or []
        if len(rows) != raw.get("total_verifications"):
            issues.append({"severity":"ERROR", "unit":str(campaign_path),"issue":"History length differs from verifier calls"})
        for entry in rows:
            hist = {"round":round_dir.name,"case":case,"treatment":label,
                    "campaign_id":campaign_id,"iteration":entry.get("iteration"),
                    "candidate":entry.get("candidate"),
                    "verification_status":entry.get("verification_status"),
                    "violated_intents":entry.get("violated_intents"),
                    "proposed_next_candidate":entry.get("proposed_next_candidate"),
                    "verification_result_path_original":entry.get("verification_result_path"),
                    "source_campaign_summary":str(campaign_path)}
            history.append(hist)
        iter_dirs = sorted(campaign_path.parent.glob("iteration-*"))
        if len(iter_dirs) != len(rows):
            issues.append({"severity":"WARNING", "unit":str(campaign_path),"issue":f"Iteration directories {len(iter_dirs)} != history entries {len(rows)}"})
        for it_dir in iter_dirs:
            mp = it_dir / "metrics.json"
            if not mp.is_file():
                issues.append({"severity":"WARNING", "unit":str(it_dir),"issue":"Missing metrics.json"})
                continue
            try:
                metric = load_json(mp)
            except (OSError, ValueError) as ex:
                issues.append({"severity":"ERROR", "unit":str(mp),"issue":f"Unreadable: {ex}"})
                continue
            stg = metric.get("timings_s") or {}
            search = metric.get("search_space") or {}
            reason = metric.get("reasoning") or {}
            z3 = metric.get("z3") or {}
            rec = {"round":round_dir.name,"case":case,"treatment":label,
                "campaign_id":campaign_id,"iteration":metric.get("iteration"),
                "verification_status":metric.get("verification_status"),
                "metric_path":str(mp),"stage_timings_s":stg,
                "subprocess_timings_s":metric.get("subprocess_wall_time_s_by_stage") or {},
                "verification_and_artifacts_s":stg.get("verification_and_artifacts"),
                "reasoning_s":stg.get("reasoning"),"synthesis_s":stg.get("synthesis"),
                "materialization_s":stg.get("materialization"),
                "reconstruction_s":stg.get("reconstruction_and_validation"),
                "search_space_status":search.get("status"),
                "remaining_before":search.get("remaining_before"),
                "remaining_after":search.get("remaining_after"),
                "additional_candidates_eliminated":search.get("additional_candidates_eliminated"),
                "already_blocked":search.get("blocked_candidates"),
                "constraints_generated":reason.get("constraints_generated"),
                "constraints_accepted":reason.get("constraints_accepted"),
                "rules_examined":reason.get("rules_examined"),
                "rules_executed":reason.get("rules_executed"),
                "z3_checks":z3.get("check_calls"),"warnings":metric.get("warnings") or []}
            iterations.append(rec)
            prob_path = it_dir / "verification" / "repair-problem.json"
            if prob_path.is_file():
                try:
                    prob = load_json(prob_path)
                    for idx, c in enumerate(prob.get("constraints") or []):
                        constraints.append({"round":round_dir.name,"case":case,
                            "treatment":label,"campaign_id":campaign_id,
                            "iteration":rec["iteration"],"constraint_ordinal":idx,
                            "constraint_id":c.get("id"),"source_intent":c.get("source_intent"),
                            "expression":c.get("expression"),"origin_file":str(prob_path)})
                except (OSError, ValueError) as ex:
                    issues.append({"severity":"WARNING","unit":str(prob_path),"issue":f"Cannot parse constraints: {ex}"})
        if raw.get("metrics"):
            ag = raw["metrics"]
            for name, key in (("total_wall_time_s","total_wall_time_s"),
                              ("total_verifications","total_verifications")):
                if key in ag and isinstance(ag[key], (int,float)) and isinstance(e.get(name),(int,float)):
                    if abs(ag[key] - e[name]) > 1e-5:
                        issues.append({"severity":"WARNING","unit":str(campaign_path),"issue":f"Campaign metric differs: {name}"})
    else:
        issues.append({"severity":"WARNING", "unit":f"{round_dir.name}/{case}/{campaign_id}",
                       "issue":"No detailed campaign-summary.json at expected location; round-level metrics still included"})
    return record


def collect_rounds(round_dirs, out: Path, issues, provenance):
    rows, history, iterations, constraints = [], [], [], []
    for r in round_dirs:
        primary = r / "c3_family_experiment_summary.json"
        if not primary.is_file():
            issues.append({"severity":"ERROR","unit":r.name,"issue":"Missing round aggregate JSON"})
            continue
        provenance.append({"source_file":str(primary),"sha256":sha256(primary)})
        try:
            contents = load_json(primary)
        except (OSError, ValueError) as ex:
            issues.append({"severity":"ERROR","unit":str(primary),"issue":f"Unreadable aggregate JSON: {ex}"})
            continue
        exps = contents.get("experiments") or []
        if len(exps) != 24:
            issues.append({"severity":"ERROR","unit":r.name,"issue":f"{len(exps)} experiments, expected 24"})
        seen = Counter((e.get("case"), treatment(e)) for e in exps)
        for case in CASES:
            for t in TREATMENTS:
                if seen[(case, t)] != 1:
                    issues.append({"severity":"ERROR","unit":r.name,"issue":f"{case}/{t} occurs {seen[(case,t)]} times (expected 1)"})
        for e in exps:
            rows.append(extract_campaign(r, e, out, issues, provenance, history, iterations, constraints))
    csv_write(out / "cegis_campaigns.csv", rows, FIELDS)
    csv_write(out / "cegis_candidate_history.csv", history,
              ["round","case","treatment","campaign_id","iteration","candidate",
               "verification_status","violated_intents","proposed_next_candidate",
               "verification_result_path_original","source_campaign_summary"])
    csv_write(out / "cegis_iteration_metrics.csv", iterations,
              ["round","case","treatment","campaign_id","iteration","verification_status",
               "metric_path","stage_timings_s","subprocess_timings_s",
               "verification_and_artifacts_s","reasoning_s","synthesis_s","materialization_s",
               "reconstruction_s","search_space_status","remaining_before","remaining_after",
               "additional_candidates_eliminated","already_blocked","constraints_generated",
               "constraints_accepted","rules_examined","rules_executed","z3_checks","warnings"])
    csv_write(out / "cegis_constraints.csv", constraints,
              ["round","case","treatment","campaign_id","iteration","constraint_ordinal",
               "constraint_id","source_intent","expression","origin_file"])
    by_case = defaultdict(list)
    by_treatment = defaultdict(list)
    for row in rows:
        by_case[(row["case"],row["treatment"])].append(row)
        by_treatment[row["treatment"]].append(row)
    case_aggregates = [summarize_group(items,{"case":key[0],"treatment":key[1]})
                       for key,items in sorted(by_case.items())]
    treatment_aggregates = [summarize_group(items,{"treatment":t})
                            for t,items in sorted(by_treatment.items())]
    csv_write(out / "cegis_by_case_treatment.csv",case_aggregates)
    csv_write(out / "cegis_by_treatment.csv",treatment_aggregates)
    by_key = {(r["round"],r["case"],r["treatment"]):r for r in rows}
    pairs = []
    contrasts = (("T00","T10","Rule effect without optimization"),
                 ("T01","T11","Rule effect with optimization"),
                 ("T00","T01","Optimization effect without rules"),
                 ("T10","T11","Optimization effect with rules"))
    for rnd in round_dirs:
        for case in CASES:
            for left,right,name in contrasts:
                a,b=by_key.get((rnd.name,case,left)),by_key.get((rnd.name,case,right))
                if a and b and a["status"] == b["status"] == "PASS":
                    pairs.append({"round":rnd.name,"case":case,"contrast":name,
                                  "left":left,"right":right,
                                  "left_verifications":a["total_verifications"],
                                  "right_verifications":b["total_verifications"],
                                  "verifications_saved_left_minus_right":a["total_verifications"]-b["total_verifications"],
                                  "left_time_s":a["total_wall_time_s"],
                                  "right_time_s":b["total_wall_time_s"],
                                  "time_saved_s_left_minus_right":a["total_wall_time_s"]-b["total_wall_time_s"]})
    csv_write(out / "cegis_paired_contrasts.csv",pairs, ["round","case","contrast","left","right","left_verifications","right_verifications","verifications_saved_left_minus_right","left_time_s","right_time_s","time_saved_s_left_minus_right"])
    return rows, history, iterations, constraints, case_aggregates, treatment_aggregates, pairs


def collect_formal(root: Path, out: Path, issues, provenance):
    path = root / "summary.csv"
    if not path.is_file():
        issues.append({"severity":"ERROR","unit":str(root),"issue":"Missing formal summary.csv"})
        return []
    provenance.append({"source_file":str(path),"sha256":sha256(path)})
    with path.open(newline="", encoding="utf-8") as f:
        summary=list(csv.DictReader(f))
    records=[]
    seen=set()
    for r in summary:
        case,h,z=r["case"],int(r["h"]),int(r["z"])
        key=(case,h,z)
        if key in seen:
            issues.append({"severity":"ERROR","unit":str(key),"issue":"Duplicate formal case key"})
        seen.add(key)
        d=root/case/f"h{h}z{z}"
        rp=d/"result.json"
        pan=d/"03_pan_search.stdout.txt"
        matches_summary=None
        reported_errors=None
        pan_complete=None
        native_ce=(d/"counterexample.txt").is_file()
        if rp.is_file():
            try:
                found=load_json(rp)
                matches_summary=all(str(found.get(k,""))==str(r.get(k,"")) for k in ("case","h","z","expected","observed","result","model_sha256"))
                if not matches_summary:
                    issues.append({"severity":"ERROR","unit":str(rp),"issue":"result.json differs from summary.csv"})
            except (OSError,ValueError) as ex:
                issues.append({"severity":"ERROR","unit":str(rp),"issue":f"Cannot read result.json: {ex}"})
        else:
            issues.append({"severity":"WARNING","unit":str(rp),"issue":"Missing per-case result.json"})
        if pan.is_file():
            txt=pan.read_text(encoding="utf-8", errors="replace")
            errs=re.findall(r"\berrors\s*:\s*(\d+)\b", txt,flags=re.I)
            reported_errors=int(errs[-1]) if errs else None
            pan_complete=not bool(re.search(r"search not completed|search (?:was )?truncated|out of memory|max search depth too small|VECTORSZ too small",txt,flags=re.I))
            if reported_errors is None:
                issues.append({"severity":"ERROR","unit":str(pan),"issue":"No pan errors count"})
            elif r["observed"]=="PASS" and (reported_errors!=0 or not pan_complete):
                issues.append({"severity":"ERROR","unit":str(pan),"issue":"PASS not supported by completed zero-error pan search"})
            elif r["observed"] in ("S","B") and (reported_errors==0 or not native_ce):
                issues.append({"severity":"ERROR","unit":str(pan),"issue":"Violation missing positive pan error or saved counterexample"})
        else:
            issues.append({"severity":"WARNING","unit":str(pan),"issue":"Missing pan search stdout"})
        if case in CASES and r["expected"]!=oracle(case,h,z):
            issues.append({"severity":"ERROR","unit":str(key),"issue":"Expected label differs from declared reference oracle"})
        records.append({**r,"artifact_dir":str(d),"per_case_result_found":rp.is_file(),
                        "per_case_consistent":matches_summary,
                        "pan_search_found":pan.is_file(),"pan_reported_errors":reported_errors,
                        "pan_search_completed":pan_complete,"counterexample_saved":native_ce,
                        "oracle_formula_verdict":oracle(case,h,z) if case in CASES else None})
    if len(records)!=216:
        issues.append({"severity":"ERROR","unit":str(path),"issue":f"{len(records)} formal rows (expected 216)"})
    csv_write(out/"formal_audit.csv",records)
    return records


def copy_representative(root: Path, rows, out: Path, issues):
    r=next((x for x in rows if x["round"]=="round-01" and x["case"]=="C3_B5" and x["treatment"]=="T11"),None)
    if not any(x["round"] == "round-01" for x in rows):
        return 0
    if not r or not r["campaign_summary_found"]:
        issues.append({"severity":"WARNING","unit":"representative C3_B5/T11/round-01", "issue":"Campaign details absent; representative not exported"})
        return 0
    source=Path(r["campaign_summary_file"]).parent
    dest=out/"representative_C3_B5_T11_round01"
    allow={"campaign-summary.json","metrics.json","verification-result.json",
           "verification.json","counterexample.parsed.json","counterexample.native.txt",
           "raw-trail.txt","reasoning.json","repair-problem.json","synthesis.json",
           "materialization.json","failures.json"}
    n=0
    for p in source.rglob("*"):
        if not p.is_file():
            continue
        if p.name in allow or ("inputs" in p.relative_to(source).parts and p.suffix in (".yaml",".yml",".json")):
            rel=p.relative_to(source)
            target=dest/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(p,target)
            n+=1
    return n


def fmt(v,d=3):
    return "—" if v is None else f"{v:,.{d}f}"


def write_report(out,rows,history,iterations,case_aggs,t_aggs,formal,issues,rep_count):
    passing=[r for r in rows if r["status"]=="PASS"]
    text=["# Beek chapter 6 — extracted evidence (automated; audit before publication)","",
          "This report is generated read-only from the user-provided campaign and formal directories.",
          "It **does not** rerun Kivi/SPIN, establish semantic correctness of rules, or prove equivalence with Kivi's native C3.","",
          "## Coverage", "",
          f"- Finalized rounds included: **{len({r['round'] for r in rows})}**.",
          f"- CEGIS campaign records: **{len(rows)}**; PASS: **{len(passing)}**.",
          f"- Detailed candidate-history rows: **{len(history)}**; iteration metric records: **{len(iterations)}**.",
          f"- Formal verification records, if --formal supplied: **{len(formal)}**.",
          f"- Copied files in C3_B5/T11/round-01 representative: **{rep_count}**.",
          f"- Audit issues/warnings: **{len(issues)}**. Inspect `audit_issues.csv`.","",
          "**Important replication:** round-01 is generally the source of the original 24-campaign example; do not count it twice without checking IDs.",
          "", "## By treatment (successful campaigns only for timing/verification statistics)","",
          "| Treatment | Total | PASS | Minimal PASS | Calls total | Calls mean ± sample sd | Wall mean ± sample sd (s) |", 
          "|---|---:|---:|---:|---:|---:|---:|" ]
    for t in TREATMENTS:
        found=next((x for x in t_aggs if x["treatment"]==t),None)
        if found:
            text.append(f"| {t} | {found['campaigns']} | {found['pass']} | {found['globally_minimal_pass']} | {found['verifications_sum']} | {fmt(found['verifications_mean'],2)} ± {fmt(found['verifications_stdev'],2)} | {fmt(found['wall_s_mean'],3)} ± {fmt(found['wall_s_stdev'],3)} |")
    text.extend(["","## Formal verdicts (observed, not independently rechecked unless raw artifacts provided)","",
                 "| Case | PASS | S | B | MATCH |", "|---|---:|---:|---:|---:|"])
    for case in CASES:
        r=[x for x in formal if x["case"]==case]
        if r:
            ct=Counter(x["observed"] for x in r)
            text.append(f"| {case} | {ct['PASS']} | {ct['S']} | {ct['B']} | {sum(x['result']=='MATCH' for x in r)} / {len(r)} |")
    text.extend(["","## Critical interpretation limits","",
                "- `S` and `B` denote the first reported violation in these runs, not necessarily every violation possible.",
                "- A `PASS` requires completed pan search with zero errors; a violation trace may stop the search early.",
                "- `additional_candidates_eliminated` measures incremental exclusions beyond already-blocked assignments at fixed blockers. Do not sum across iterations as distinct assignments.",
                "- The reasoning rules are manually established and narrowly conditioned on observed C3-family model/trace structures; this is not general-purpose semantic learning.",
                "- The lexicographic objective is relative to each current solver query; compare final repairs with the exhaustive bounded minimum to assess outcomes.",
                "- Report variability within *the same case and treatment*. Sequential fixed-order rounds may share environmental or order effects.",
                "- Campaign wall time excludes initial Kivi model construction, per Beek instrumentation.",
                "- The Beek `raw-trail.txt` is a reconstructed runner-compatible trace. Prefer original native verifier logs for primary evidence.",
                "- `round-01` and the 24-campaign consolidated JSON may describe the *same* runs; deduplicate by campaign ID.",
                "", "## Transfer to manuscript writer", "",
                "Use this as an evidence index, **not** as final manuscript prose. Cite filenames/rows, inspect exceptions in `audit_issues.csv`,",
                "and explicitly distinguish source data, arithmetic derived from source, and interpretation."
               ])
    (out/"CHAPTER6_EXTRACTION_REPORT.md").write_text("\n".join(text)+"\n",encoding="utf-8")


def main():
    p=argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--runs",type=Path, required=True,help="Directory containing finalized round-NN directories")
    p.add_argument("--formal",type=Path,default=None,help="Directory containing formal summary.csv and C3*/hNzM/ artifacts")
    p.add_argument("--output",type=Path,required=True,help="New or existing evidence export directory outside the inputs")
    p.add_argument("--round", type=int, choices=range(1,100), action="append", help="Select finalized rounds; default: all available")
    args=p.parse_args()
    runs=args.runs.expanduser().resolve()
    formal=args.formal.expanduser().resolve() if args.formal else None
    out=args.output.expanduser().resolve()
    if not runs.is_dir():
        p.error(f"Not a directory: {runs}")
    if formal and not formal.is_dir():
        p.error(f"Not a formal directory: {formal}")
    if out==runs or runs in out.parents or (formal and (out==formal or formal in out.parents)):
        p.error("--output must be outside the input directories")
    try:
        rounds, pending = select_rounds(runs, args.round)
    except ValueError as exc:
        p.error(str(exc))
    out.mkdir(parents=True,exist_ok=True)
    issues=[]; provenance=[]
    rows,history,iterations,constraints,case_aggs,t_aggs,pairs=collect_rounds(rounds,out,issues,provenance)
    (out / "round_selection.json").write_text(json.dumps({"rounds": [r.name for r in rounds], "pending_rounds": [r.name for r in pending], "expected_campaigns": 24 * len(rounds)}, indent=2)+"\n", encoding="utf-8")
    records=collect_formal(formal,out,issues,provenance) if formal else []
    rep_count=copy_representative(runs,rows,out,issues)
    csv_write(out/"audit_issues.csv",issues,["severity","unit","issue"])
    csv_write(out/"source_hashes.csv",provenance,["source_file","sha256"])
    write_report(out,rows,history,iterations,case_aggs,t_aggs,records,issues,rep_count)
    bundle=out.with_name(out.name + ".zip")
    with zipfile.ZipFile(bundle,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for source in sorted(out.rglob("*")):
            if source.is_file():
                z.write(source,arcname=source.relative_to(out))
    print("Exported:",out)
    print("ZIP:",bundle)
    print(f"CEGIS={len(rows)}, PASS={sum(r['status']=='PASS' for r in rows)}, formal={len(records)}, issue_count={len(issues)}")
    print("Issues by severity:",dict(Counter(x["severity"] for x in issues)))
    if issues:
        print("Please read audit_issues.csv before using the outputs in the thesis.")
    return 0 if not any(x["severity"]=="ERROR" for x in issues) else 2


if __name__=="__main__":
    sys.exit(main())
