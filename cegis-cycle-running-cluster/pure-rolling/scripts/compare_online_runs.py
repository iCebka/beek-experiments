#!/usr/bin/env python3
"""Compare audited online-run reports by case, not by run ID or repetition."""
import argparse
import csv
import json
from collections import defaultdict, Counter
from pathlib import Path

CASES = ['C3'] + [f'C3_B{k}' for k in range(2, 7)]
EXPECTED = {'C3': 5, **{c: 1 for c in CASES[1:]}}


def load_report(path):
    summary = json.loads((path / 'summary.json').read_text())
    if summary['mode'] != 'pure-rolling':
        raise ValueError(f'{path}: expected pure-rolling report')
    if summary['errors'] or summary['formal_matches'] != summary['formal_iterations']:
        raise ValueError(f'{path}: audit errors or failed formal correspondence; inspect issues.csv')
    with (path / 'runs.csv').open(newline='') as f:
        rows = list(csv.DictReader(f))
    if len(rows) != summary['runs'] or len({r['run_id'] for r in rows}) != len(rows):
        raise ValueError(f'{path}: inconsistent run count or IDs')
    if len(rows) != summary['discovered_completed']:
        raise ValueError(f'{path}: not all completed runs were analyzed')
    if any(r['case'] not in CASES or r['mode'] != 'pure-rolling' for r in rows):
        raise ValueError(f'{path}: unexpected case or mode')
    hist = defaultdict(list)
    with (path / 'formal_iterations.csv').open(newline='') as f:
        for r in csv.DictReader(f):
            if r['match'] != 'True':
                raise ValueError(f'{path}: formal iteration did not match')
            hist[r['run_id']].append(r)
    if sum(map(len, hist.values())) != summary['formal_iterations'] or set(hist) != {r['run_id'] for r in rows}:
        raise ValueError(f'{path}: inconsistent formal iteration coverage')
    for r in rows:
        seq = sorted(hist[r['run_id']], key=lambda x: int(x['iteration']))
        if len(seq) != int(r['formal_calls']) or [int(x['iteration']) for x in seq] != list(range(len(seq))) or any(x['case'] != r['case'] for x in seq):
            raise ValueError(f'{path}: inconsistent formal sequence for {r["run_id"]}')
        r['sequence'] = tuple((int(x['h']), int(x['z']), x['reference'], x['model_sha256']) for x in seq)
        r['candidate'] = tuple(json.loads(r['candidate']))
        r['final_counts'] = json.loads(r['final_counts'])
    return summary, rows


def outcome(r):
    return (r['verdict'], r['recorded_schedulability_recovery'], r['recorded_balance_recovery'], r['final_schedulability'], r['final_balance'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('historical', type=Path, help='directory produced by analyze_online_runs.py for the ten originals')
    p.add_argument('reproduced', type=Path, help='directory produced by analyze_online_runs.py for new runs')
    p.add_argument('--output', type=Path, required=True, help='new output directory')
    a = p.parse_args()
    try:
        hs, historical = load_report(a.historical)
        ns, new = load_report(a.reproduced)
        if Counter(r['case'] for r in historical) != EXPECTED or hs['pending']:
            raise ValueError('historical report must cover the ten completed original runs (5 C3, 1 per B case)')
        if not new:
            raise ValueError('no completed reproduced runs')
        if {r['run_id'] for r in historical} & {r['run_id'] for r in new}:
            raise ValueError('historical and reproduced reports share run IDs')
        if any(a.output.resolve() == x.resolve() or x.resolve() in a.output.resolve().parents for x in (a.historical, a.reproduced)):
            raise ValueError('output must be outside both input reports')
        a.output.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError, KeyError, TypeError) as e:
        p.error(str(e))
    by_case = defaultdict(list)
    for r in historical:
        by_case[r['case']].append(r)
    rows = []
    for r in new:
        refs = by_case[r['case']]
        row = {'case': r['case'], 'run_id': r['run_id'], 'historical_run_ids': [x['run_id'] for x in refs],
               'formal_pass': r['formal_status'] == 'PASS',
               'candidate': list(r['candidate']), 'candidate_matches': any(r['candidate'] == x['candidate'] for x in refs),
               'formal_sequence_matches': any(r['sequence'] == x['sequence'] for x in refs),
               'formal_calls': int(r['formal_calls']), 'historical_formal_calls': sorted({int(x['formal_calls']) for x in refs}),
               'verdict': r['verdict'], 'historical_verdicts': sorted({x['verdict'] for x in refs}),
               'operational_outcome_matches': any(outcome(r) == outcome(x) for x in refs),
               'final_counts': r['final_counts'], 'historical_final_counts': [x['final_counts'] for x in refs],
               'placement_matches': any(r['final_counts'] == x['final_counts'] for x in refs),
               'final_skew': int(r['final_skew']), 'historical_final_skews': sorted({int(x['final_skew']) for x in refs})}
        for key in ('formal_time_s', 'patch_to_rollout_s', 'patch_to_summary_s'):
            vals = [float(x[key]) for x in refs if x[key] != '']
            row[key] = float(r[key]) if r[key] != '' else None
            row[key + '_historical_range'] = [min(vals), max(vals)] if vals else None
        row['status'] = ('MATCH' if row['formal_pass'] and row['candidate_matches'] and row['formal_sequence_matches'] and row['operational_outcome_matches'] else 'DIFFERENCE')
        rows.append(row)
    counts = Counter(r['case'] for r in rows)
    summary = {'historical': str(a.historical), 'reproduced': str(a.reproduced),
               'same_formal_reference_file': hs['formal_reference_sha256'] == ns['formal_reference_sha256'],
               'historical_runs': len(historical), 'reproduced_runs': len(rows), 'pending': ns['pending'],
               'coverage': {c: {'historical': EXPECTED[c], 'reproduced': counts[c]} for c in CASES},
               'statuses': dict(Counter(r['status'] for r in rows)), 'comparisons': rows}
    (a.output / 'comparison.json').write_text(json.dumps(summary, indent=2) + '\n')
    with (a.output / 'comparison.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader()
        w.writerows({k: json.dumps(v, sort_keys=True) if isinstance(v, (list, dict)) else v for k,v in r.items()} for r in rows)
    print(f'Compared {len(rows)} new runs: {summary["statuses"]}')
    for c in CASES:
        print(f'{c}: {counts[c]} new / {EXPECTED[c]} historical')
    if ns['pending']:
        print('Pending or incomplete directories:', *ns['pending'], sep='\n  ')
    if not summary['same_formal_reference_file']:
        print('NOTE: formal reference CSV file hashes differ; inspect reference provenance. Each report was audited separately.')
    print('Reports:', a.output)
    return int(any(r['status'] != 'MATCH' for r in rows) or bool(ns['pending']))


if __name__ == '__main__':
    raise SystemExit(main())
