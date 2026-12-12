#!/usr/bin/env python3
"""Check learned constraints and search-space counts against the exhaustive reference."""
import argparse
import csv
import json
import operator
from collections import defaultdict
from itertools import product
from pathlib import Path

CASES = ('C3', *(f'C3_B{k}' for k in range(2, 7)))
DOMAIN = set(product(range(1, 7), repeat=2))
PARAMS = ('hostname_skew', 'zone_skew')
OPS = dict(eq=operator.eq, ne=operator.ne, lt=operator.lt,
           le=operator.le, gt=operator.gt, ge=operator.ge)


def read(root, name):
    with (root / name).open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def evaluate(expr, pair):
    op = expr['op']
    if op in OPS:
        return OPS[op](pair[PARAMS.index(expr['parameter'])], expr['value'])
    if op in ('and', 'or') and expr['args']:
        return (all if op == 'and' else any)(evaluate(e, pair) for e in expr['args'])
    if op == 'not':
        return not evaluate(expr['arg'], pair)
    raise ValueError(f'Unsupported expression: {expr}')


def candidate(raw):
    d = json.loads(raw)
    p = tuple(d[k] for k in PARAMS)
    if set(d) != set(PARAMS) or any(type(v) is not int for v in p) or p not in DOMAIN:
        raise ValueError(f'Invalid assignment: {raw}')
    return p


def cost(p):
    return sum(v != 1 for v in p), sum(abs(v - 1) for v in p)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('export', type=Path, help='Audited extracted/ directory')
    p.add_argument('--output', type=Path, required=True, help='JSON report path')
    a = p.parse_args()
    root = a.export
    errors = []
    def check(ok, message):
        if not ok:
            errors.append(message)
    try:
        audit = json.loads((root / 'derived_audit.json').read_text())
        if audit['errors'] != []:
            raise ValueError('Derived audit failed')
        formal = read(root, 'formal_audit.csv')
        keys = [(r['case'], int(r['h']), int(r['z'])) for r in formal]
        if len(keys) != 216 or set(keys) != {(c,*v) for c in CASES for v in DOMAIN} or any(r['result'] != 'MATCH' or r['observed'] not in ('PASS','S','B') for r in formal):
            raise ValueError('Incomplete or invalid formal reference')
        valid = {c: {(int(r['h']),int(r['z'])) for r in formal if r['case']==c and r['observed']=='PASS'} for c in CASES}
        campaigns = read(root, 'cegis_campaigns.csv')
        history, constraints = defaultdict(list), defaultdict(list)
        for r in read(root, 'cegis_candidate_history.csv'):
            history[r['campaign_id']].append(r)
        for r in read(root, 'cegis_constraints.csv'):
            constraints[r['campaign_id'], int(r['iteration'])].append(r)
        metrics = {}
        for r in read(root, 'cegis_iteration_metrics.csv'):
            key = r['campaign_id'], int(r['iteration'])
            if key in metrics:
                raise ValueError(f'Duplicate metric row: {key}')
            metrics[key] = r
        steps = learned = optimized = excluded_valid = 0
        consumed = set()
        for c in campaigns:
            cid, case, treatment = c['campaign_id'], c['case'], c['treatment']
            rows = sorted(history[cid], key=lambda r: int(r['iteration']))
            if len(rows) != int(c['total_verifications']) or not rows:
                raise ValueError(f'Incomplete history: {cid}')
            blocked, before = set(), []
            for j, r in enumerate(rows):
                key = cid, j
                tag = f'{cid}/iteration-{j:03d}'
                m = metrics[key]
                check(int(r['iteration']) == j, f'{tag}: iteration index')
                x = candidate(r['candidate'])
                check(x not in blocked and all(evaluate(e,x) for e in before), f'{tag}: inadmissible candidate')
                check((r['verification_status']=='PASS') == (x in valid[case]), f'{tag}: reference verdict')
                if r['verification_status']=='PASS':
                    check(j == len(rows)-1 and key not in constraints, f'{tag}: unexpected PASS or constraints')
                    if treatment in ('T01','T11'):
                        optimized += 1
                        check(cost(x)==min(map(cost,valid[case])), f'{tag}: nonminimal optimized repair')
                    continue
                steps += 1
                blocked.add(x)
                group = sorted(constraints.get(key, []), key=lambda r: int(r['constraint_ordinal']))
                if group:
                    consumed.add(key)
                check([int(e['constraint_ordinal']) for e in group]==list(range(len(group))), f'{tag}: constraint ordinal')
                after = [json.loads(e['expression']) for e in group]
                check(after[:len(before)] == before, f'{tag}: noncumulative constraints')
                check(treatment in ('T10','T11') or not after, f'{tag}: unexpected learning')
                learned += max(0,len(after)-len(before))
                lost = {v for v in valid[case] if not all(evaluate(e,v) for e in after)}
                excluded_valid += len(lost)
                check(not lost, f'{tag}: excluded valid assignments {sorted(lost)}')
                remaining = DOMAIN-blocked
                n0 = sum(all(evaluate(e,v) for e in before) for v in remaining)
                n1 = sum(all(evaluate(e,v) for e in after) for v in remaining)
                check(m['search_space_status']=='EXACT' and (int(m['remaining_before']),int(m['remaining_after']),int(m['additional_candidates_eliminated']),int(m['already_blocked']))==(n0,n1,n0-n1,len(blocked)), f'{tag}: search-space counts')
                check(int(m['constraints_accepted'] or 0)==len(after)-len(before), f'{tag}: accepted count')
                before = after
            check(rows[-1]['verification_status']=='PASS', f'{cid}: no final PASS')
        check(consumed==set(constraints), 'Unmatched constraint rows')
        check(learned==sum(int(c['constraints_accepted']) for c in campaigns), 'Aggregate learned count')
        report = dict(campaigns=len(campaigns), synthesis_steps=steps, constraints_accepted=learned,
                      optimized_repairs_checked=optimized, excluded_valid_assignments=excluded_valid, errors=errors)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        p.error(str(e))
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return int(bool(errors))

if __name__=='__main__':
    raise SystemExit(main())
