#!/usr/bin/env python3
"""Compare observed Kind endpoints with the two exhaustive formal result tables."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import sys

from analyze_results import ROOT, ORIGINALS, output_dir, require

FAMILIES = {f.lower(): f for f in ORIGINALS}
FAMILIES.update({'c3': 'C3_pure', **{f'c3-b{k}': f'C3_B{k}' for k in range(2, 7)}})
SLOTS = {(family, h, z) for family in ORIGINALS for h in range(1, 7) for z in range(1, 7)}


def records(path):
    with path.open(newline='', encoding='utf-8') as stream:
        yield from csv.DictReader(stream)


def formal(path):
    result = {}
    for row in records(path):
        key = FAMILIES[row['case'].lower()], int(row['h']), int(row['z'])
        require(key in SLOTS and key not in result, f'Invalid or duplicate formal slot: {key}')
        require(row['result'] == 'MATCH' and row['observed'] in {'PASS', 'S', 'B'},
                f'Invalid formal verdict: {path}: {key}')
        result[key] = row['observed']
    require(result.keys() == SLOTS, f'Formal table must cover all 216 assignments: {path}')
    return result


def endpoint(row):
    if not all(row[key] == 'True' for key in ('initial_admissible', 'scale_up_observed', 'one_additional_pod')):
        return 'INCONCLUSIVE'
    s, b = row['schedulability'], row['balance']
    pure = row['family'] == 'C3_pure'
    if s == 'violation_observed' and b == ('not_applicable' if pure else 'not_exercised_full_placement'):
        return 'S'
    if s == 'no_violation_at_endpoint':
        if b == ('not_applicable' if pure else 'no_violation_at_endpoint'):
            return 'PASS'
        if not pure and b == 'violation_observed':
            return 'B'
    return 'INCONCLUSIVE'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', nargs='+', type=Path, help='Kind runs.csv files from analyze_results.py')
    parent = ROOT.parent / 'formal-exhaustive-verifications'
    parser.add_argument('--native', type=Path, default=parent / 'kivi-case-generator/reports/originals/summary.csv')
    parser.add_argument('--yaml', type=Path, default=parent / 'yaml-input/results/summary.csv')
    parser.add_argument('--require-complete', action='store_true', help='Require every assignment to have a Kind observation')
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/formal-correspondence')
    args = parser.parse_args()
    native, yaml = formal(args.native), formal(args.yaml)
    rows, selected, seen = [], set(), set()
    for path in args.reports:
        for row in records(path):
            match = re.fullmatch(r'h([1-6])z([1-6])', row['case'])
            require(match is not None, f'Invalid assignment: {row["case"]}')
            key = row['family'], int(match[1]), int(match[2])
            require(key in SLOTS, f'Invalid Kind slot: {key}')
            run = key + (row['campaign_id'], row['repetition'], row['run_id'])
            require(run not in seen, f'Duplicate Kind run: {run}')
            seen.add(run)
            selected.add(key)
            verdict = endpoint(row)
            status = ('INCONCLUSIVE' if verdict == 'INCONCLUSIVE' else
                      'MATCH' if native[key] == yaml[key] == verdict else 'DIFFERENCE')
            rows.append(dict(family=key[0], h=key[1], z=key[2], campaign_id=row['campaign_id'],
                             repetition=row['repetition'], run_id=row['run_id'], native=native[key],
                             yaml=yaml[key], kind=verdict, status=status, notes=row['notes']))
    missing = SLOTS - selected
    if args.require_complete:
        for family, h, z in sorted(missing):
            key = family, h, z
            rows.append(dict(family=family, h=h, z=z, campaign_id='', repetition='', run_id='',
                             native=native[key], yaml=yaml[key], kind='', status='MISSING', notes=''))
    rows.sort(key=lambda r: (r['family'], r['h'], r['z'], r['campaign_id'], r['repetition']))
    out = output_dir(args.output)
    with (out / 'correspondence.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=['family','h','z','campaign_id','repetition','run_id','native','yaml','kind','status','notes'])
        writer.writeheader()
        writer.writerows(rows)
    counts = Counter(r['status'] for r in rows)
    lines = ['Kind endpoint correspondence with formal verdicts',
             f'Native: {args.native}', f'YAML: {args.yaml}',
             *(f'Kind: {p}' for p in args.reports),
             f'Assignments covered: {len(selected)}/216', f'Observed runs: {len(seen)}',
             f'Native/YAML verdict disagreements: {sum(native[k] != yaml[k] for k in SLOTS)}',
             '', 'Family     Runs  PASS    S    B  Match  Difference  Inconclusive  Missing']
    for family in ORIGINALS:
        subset = [r for r in rows if r['family'] == family]
        v, s = Counter(r['kind'] for r in subset), Counter(r['status'] for r in subset)
        lines.append(f'{family:10} {len(subset)-s["MISSING"]:4} {v["PASS"]:5} {v["S"]:4} {v["B"]:4} {s["MATCH"]:6} {s["DIFFERENCE"]:11} {s["INCONCLUSIVE"]:13} {s["MISSING"]:8}')
    lines += ['', *(f'{s}: {counts[s]}' for s in ('MATCH','DIFFERENCE','INCONCLUSIVE','MISSING')),
              '', 'Nonmatching rows:']
    lines += [f'{r["family"]}/h{r["h"]}z{r["z"]} {r["campaign_id"]} {r["run_id"]}: {r["status"]} ({r["native"]}/{r["yaml"]}/{r["kind"]})' for r in rows if r['status'] != 'MATCH'] or ['None']
    lines += ['', 'Derived endpoint classifications, not a proof of equivalent Kubernetes executions.']
    text = '\n'.join(lines) + '\n'
    (out / 'correspondence.txt').write_text(text, encoding='utf-8')
    print(text, end='')
    return int(not seen or any(r['status'] != 'MATCH' for r in rows) or native != yaml)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f'Comparison failed: {exc}')
