#!/usr/bin/env python3
"""Diagnostic for the exact initial C3_B6/T00 formula, independent of Beek/Kivi.
Uses three modes; no objectives, seed changes or new constraints.
Run in the environment used for the historical reproduction.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import sys

import z3


def build(ctx):
    h = z3.Int('hostname_skew', ctx=ctx)
    z = z3.Int('zone_skew', ctx=ctx)
    return (h, z), [z3.Or(*[v == k for k in range(1, 7)]) for v in (h, z)] + [z3.Or(h != 1, z != 1)]


def solve(ctx, built):
    variables, assertions = built
    opt = z3.Optimize(ctx=ctx)
    opt.set(priority='lex')
    for a in assertions:
        opt.add(a)
    formula = opt.sexpr()
    # Keep the original order and record internal IDs before check().
    def tree(e):
        return {'id': e.get_id(), 'children': [tree(c) for c in e.children()]}
    ids = [tree(a) for a in assertions]
    status = opt.check()
    candidate = None
    if status == z3.sat:
        model = opt.model()
        candidate = [model.eval(v).as_long() for v in variables]
        assert all(1 <= x <= 6 for x in candidate) and candidate != [1, 1]
    stats = opt.statistics()
    return {'status': str(status), 'candidate': candidate,
            'formula_sha256': hashlib.sha256(formula.encode()).hexdigest(),
            'formula': formula, 'assertion_ast_ids': ids,
            'statistics': {k: stats.get_key_value(k) for k in stats.keys()}}


def summarize(rows):
    counts = Counter(str(r['candidate']) for r in rows)
    return {'calls': len(rows), 'distinct_candidates': len(counts),
            'frequencies': dict(counts),
            'distinct_formula_hashes': len({r['formula_sha256'] for r in rows}),
            'distinct_ast_id_trees': len({json.dumps(r['assertion_ast_ids'], sort_keys=True) for r in rows}),
            'rows': rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', required=True, choices=['shared_rebuild', 'fresh_context', 'shared_reuse'])
    p.add_argument('--repetitions', type=int, default=30)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.repetitions < 1 or args.output.exists():
        p.error('Use positive repetitions and a new output path')
    rows = []
    if args.mode == 'shared_rebuild':
        ctx = z3.Context()
        for _ in range(args.repetitions):
            rows.append(solve(ctx, build(ctx)))
    elif args.mode == 'fresh_context':
        for _ in range(args.repetitions):
            ctx = z3.Context()
            rows.append(solve(ctx, build(ctx)))
    else:
        ctx = z3.Context()
        built = build(ctx)
        for _ in range(args.repetitions):
            rows.append(solve(ctx, built))
    report = {'mode': args.mode, 'environment': {'python': sys.version, 'platform': platform.platform(),
               'z3': z3.get_full_version(), 'z3_module': z3.__file__,
               'smt.random_seed': z3.get_param('smt.random_seed'), 'sat.random_seed': z3.get_param('sat.random_seed')},
              **summarize(rows)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, indent=2))


if __name__ == '__main__':
    main()
