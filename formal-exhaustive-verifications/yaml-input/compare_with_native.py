#!/usr/bin/env python3
"""Compare observed verdicts from the YAML and native Kivi exhaustive sweeps."""
import argparse
import csv
import re
from collections import Counter
from pathlib import Path

CASES = ('C3', *(f'C3_B{k}' for k in range(2, 7)))
KEYS = [(c, h, z) for c in CASES for h in range(1, 7) for z in range(1, 7)]
VERDICTS = ('PASS', 'S', 'B')


def read_yaml_results(root):
    index = {}
    with (root / 'summary.csv').open(newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            key = (row['case'], int(row['h']), int(row['z']))
            if key not in KEYS or key in index:
                raise ValueError(f'Unexpected or duplicate YAML configuration: {key}')
            index[key] = row
    return index


def yaml_verdict(row):
    # Use the observed classification, never the expected verdict or MATCH label.
    observed = row['observed']
    if observed not in VERDICTS or row['result'] not in ('MATCH', 'MISMATCH'):
        raise ValueError('No conclusive YAML verification verdict')
    errors = int(row['pan_errors'])
    if (observed == 'PASS' and errors != 0) or (observed != 'PASS' and errors <= 0):
        raise ValueError('Inconsistent PAN error count')
    return observed


def native_verdict(text):
    if 'Summary:' not in text:
        raise ValueError('Missing native Kivi summary')
    tail = text.rsplit('Summary:', 1)[1]
    good = re.findall(r'^\s*No failure is found![ \t]*$', tail, re.M)
    failed = re.findall(r'^\s*(\d+) failure\(s\) found![ \t]*$', tail, re.M)
    intents = re.findall(r'^[ \t]*Violating intent\(s\):[ \t]*([^\r\n]+)', tail, re.M)
    if len(good) == 1 and not failed and not intents:
        return 'PASS'
    if not good and len(failed) == len(intents) == 1 and int(failed[0]) > 0:
        verdict = {'pod_always_schedulable': 'S', 'pod_balance_across_node': 'B'}.get(intents[0].strip())
        if verdict:
            return verdict
    raise ValueError('Unrecognized or inconclusive native Kivi summary')


def compare(yaml_root, native_root):
    index = read_yaml_results(yaml_root)
    rows = []
    for case, h, z in KEYS:
        row = dict(case=case, h=h, z=z, yaml_verdict='', native_verdict='', correspondence='', detail='')
        errors = []
        missing = False
        key = (case, h, z)
        if key not in index:
            missing = True
            errors.append('Missing YAML summary row')
        else:
            try:
                row['yaml_verdict'] = yaml_verdict(index[key])
            except (ValueError, KeyError) as exc:
                errors.append(f'YAML: {exc}')
        path = native_root / case.lower().replace('_', '-') / f'h{h}z{z}' / 'bin' / 'raw-trail.txt'
        try:
            row['native_verdict'] = native_verdict(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            missing = True
            errors.append(f'Missing native trace: {path}')
        except (OSError, ValueError) as exc:
            errors.append(f'Native: {exc}')
        row['correspondence'] = ('MISSING' if missing else 'INCONCLUSIVE' if errors else
                                 'MATCH' if row['yaml_verdict'] == row['native_verdict'] else 'MISMATCH')
        row['detail'] = '; '.join(errors)
        rows.append(row)
    return rows


def report(rows):
    lines = ['Observed verdict correspondence: YAML input vs native Kivi',
             'PASS = no reported violation; S = schedulability; B = node balance',
             '', 'Case       N   YAML(P/S/B)   Native(P/S/B)   Match  Mismatch  Missing  Inconclusive']
    for case in (*CASES, 'Total'):
        selected = rows if case == 'Total' else [r for r in rows if r['case'] == case]
        a = Counter(r['yaml_verdict'] for r in selected)
        b = Counter(r['native_verdict'] for r in selected)
        c = Counter(r['correspondence'] for r in selected)
        va = '/'.join(str(a[v]) for v in VERDICTS)
        vb = '/'.join(str(b[v]) for v in VERDICTS)
        lines.append(f'{case:<10} {len(selected):>3}   {va:<13} {vb:<15} {c["MATCH"]:>5} {c["MISMATCH"]:>9} {c["MISSING"]:>8} {c["INCONCLUSIVE"]:>13}')
    n = sum(r['correspondence'] == 'MATCH' for r in rows)
    lines += ['', f'Correspondence: {n}/{len(rows)} ({100*n/len(rows):.2f}%)', '', 'Discrepancies:']
    lines += [f'{r["case"]}/h{r["h"]}z{r["z"]}: {r["correspondence"]}; YAML={r["yaml_verdict"]}, native={r["native_verdict"]}; {r["detail"]}' for r in rows if r['correspondence'] != 'MATCH'] or ['None']
    lines += ['', 'This compares observed verdicts in the tested domain, not model equivalence.']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('yaml_results', type=Path)
    ap.add_argument('native_results', type=Path)
    ap.add_argument('--output', type=Path, default=Path('reports'))
    args = ap.parse_args()
    sources = (args.yaml_results.resolve(), args.native_results.resolve())
    out = args.output.resolve()
    if sources[0] == sources[1] or any(out == p or p in out.parents for p in sources):
        ap.error('Use distinct source directories and a separate output directory')
    try:
        rows = compare(*sources)
    except (OSError, ValueError, KeyError) as exc:
        ap.exit(1, f'Error: {exc}\n')
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'correspondence.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    text = report(rows)
    (out / 'correspondence.txt').write_text(text, encoding='utf-8')
    print(text, end='')
    return 0 if all(r['correspondence'] == 'MATCH' for r in rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
