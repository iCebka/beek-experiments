#!/usr/bin/env python3
"""Compare YAML verification archives by (case, h, z), including partial reproductions."""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from compare_with_native import KEYS, yaml_verdict

PML = ('config.pml', 'event.pml', 'intentsCheck.pml', 'main.pml')


def slot(root, key):
    case, h, z = key
    return root / case / f'h{h}z{z}'


def populated(root, key):
    p = slot(root, key)
    return p.exists() and (not p.is_dir() or any(p.iterdir()))


def archive(root, key):
    p = slot(root, key)
    record = json.loads((p / 'result.json').read_text())
    if (record['case'], record['h'], record['z']) != key:
        raise ValueError('result metadata does not match directory')
    verdict = yaml_verdict(record)
    model = json.loads((p / 'model.json').read_text())
    digest = hashlib.sha256(json.dumps(model, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if digest != record['model_sha256']:
        raise ValueError('model hash mismatch')
    spread = model['setup']['podTemplates'][0]['topoSpreadConstraints']
    if {c['topologyKey']: c['maxSkew'] for c in spread} != {'hostname': key[1], 'zone': key[2]}:
        raise ValueError('model maxSkew mismatch')
    processes = json.loads((p / 'subprocesses.json').read_text())
    stages = {}
    for i, proc in enumerate(processes, 1):
        stage = proc['stage']
        if stage in stages:
            raise ValueError('unexpected duplicate subprocess stage')
        stdout = (p / f'{i:02d}_{stage}.stdout.txt').read_text()
        stderr = (p / f'{i:02d}_{stage}.stderr.txt').read_text()
        stages[stage] = (proc['success'], stdout, stderr)
    for stage in ('spin', 'gcc', 'pan_search'):
        if stage not in stages or not stages[stage][0]:
            raise ValueError(f'unsuccessful or missing {stage}')
    search = stages['pan_search']
    counts = re.findall(r'\berrors\s*:\s*(\d+)\b', search[1], re.I)
    if not counts or int(counts[-1]) != int(record['pan_errors']):
        raise ValueError('PAN error count mismatch')
    trace_path = p / 'counterexample.txt'
    trace = trace_path.read_text() if trace_path.is_file() else ''
    if verdict == 'PASS':
        if trace or re.search(r'max search depth too small|VECTORSZ too small|out of memory|search (?:was )?truncated|search not completed', search[1]+'\n'+search[2], re.I):
            raise ValueError('PASS has a counterexample or incomplete search')
    else:
        marker = '[Scheduler - no_feasible_node]' if verdict == 'S' else '[checkBalanceNode]'
        if marker not in trace or not stages.get('pan_replay', (False,))[0]:
            raise ValueError('missing counterexample or successful replay')
    pml = {}
    for name in PML:
        value = (p / name).read_text()
        if not value.strip():
            raise ValueError(f'empty {name}')
        pml[name] = re.sub(r'(?m)^(\s*#include\s+")[^"\n]*/kivi/templates/include\.pml("\s*)$', r'\1<KIVI>/kivi/templates/include.pml\2', value)
    return verdict, digest, pml, trace, int(record['pan_errors'])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('historical', type=Path)
    ap.add_argument('reproduced', type=Path)
    ap.add_argument('--output', type=Path, default=Path('reports/comparison-new'))
    ap.add_argument('--require-complete', action='store_true')
    a = ap.parse_args()
    old, new, out = (p.resolve() for p in (a.historical, a.reproduced, a.output))
    if not old.is_dir() or not new.is_dir():
        ap.error('Both source directories must exist')
    if old == new or any(out == p or p in out.parents for p in (old, new)):
        ap.error('Use distinct source directories and a separate report directory')
    old_keys = {k for k in KEYS if populated(old, k)}
    new_keys = {k for k in KEYS if populated(new, k)}
    rows = []
    for key in KEYS:
        if key not in new_keys:
            continue
        row = dict(zip(('case', 'h', 'z'), key), historical='', reproduced='', status='', model_equal='', promela_equal='', trace_equal='', pan_errors_equal='', notes='')
        try:
            b = archive(new, key)
            row['reproduced'] = b[0]
            if key not in old_keys:
                row['status'] = 'MISSING'
            else:
                x = archive(old, key)
                row.update(historical=x[0], model_equal=x[1]==b[1], promela_equal=x[2]==b[2], trace_equal=x[3]==b[3], pan_errors_equal=x[4]==b[4])
                row['status'] = 'MATCH' if x[0]==b[0] and x[1:3]==b[1:3] else 'DIFFERENCE'
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            row.update(status='INVALID', notes=str(exc))
        rows.append(row)
    counts = Counter(r['status'] for r in rows)
    lines = [f'Historical archives: {len(old_keys)}/216', f'Reproduced archives: {len(new_keys)}/216', f'Historical-only slots: {len(old_keys-new_keys)}']
    lines += [f'{s}: {counts[s]}' for s in ('MATCH', 'DIFFERENCE', 'INVALID', 'MISSING')]
    lines += [f'Trace differences among matches: {sum(r["status"]=="MATCH" and not r["trace_equal"] for r in rows)}', '', 'Discrepancies:']
    lines += [f'{r["case"]}/h{r["h"]}z{r["z"]}: {r["status"]} {r["notes"]}' for r in rows if r['status']!='MATCH'] or ['None']
    if a.require_complete and (len(old_keys)!=216 or len(new_keys)!=216):
        lines.append('Complete coverage required: failed')
    report = '\n'.join(lines)+'\n'
    out.mkdir(parents=True, exist_ok=True)
    fields = ['case','h','z','historical','reproduced','status','model_equal','promela_equal','trace_equal','pan_errors_equal','notes']
    with (out/'comparison.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    (out/'comparison.txt').write_text(report)
    print(report, end='')
    return int(not rows or counts['MATCH']!=len(rows) or (a.require_complete and (len(old_keys)!=216 or len(new_keys)!=216)))


if __name__ == '__main__':
    raise SystemExit(main())
