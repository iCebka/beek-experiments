#!/usr/bin/env python3
"""Repeat an archived repair problem with Beek, without calling Kivi.

Compare calls in one Python process with calls in independent processes.
No parameters, objectives, or input files are modified.
"""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def solve(problem, beek):
    sys.path.insert(0, str(beek))
    import z3
    import beek_synthesis as synthesis
    if Path(synthesis.__file__).resolve() != beek / 'beek_synthesis.py':
        raise RuntimeError('Unexpected Beek import location')
    result = synthesis.synthesize_repair(deepcopy(problem))
    return {'status': result['status'], 'candidate': result['candidate'],
            'z3_version': z3.get_full_version(),
            'smt.random_seed': z3.get_param('smt.random_seed'),
            'sat.random_seed': z3.get_param('sat.random_seed')}


def summarize(rows):
    counts = Counter(json.dumps({'status': r['status'], 'candidate': r['candidate']}, sort_keys=True) for r in rows)
    return {'calls': len(rows), 'distinct_results': len(counts),
            'frequencies': [{**json.loads(k), 'count': n} for k, n in counts.items()],
            'sequence': [r['candidate'] for r in rows]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('problem', type=Path)
    p.add_argument('--beek', type=Path, default=Path('Beek'))
    p.add_argument('--repetitions', type=int, default=30)
    p.add_argument('--output', type=Path)
    p.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.repetitions < 1: p.error('repetitions must be positive')
    beek = a.beek.resolve()
    path = a.problem.resolve()
    raw = path.read_bytes()
    problem = json.loads(raw)
    if a.worker:
        print(json.dumps(solve(problem, beek)))
        return
    shared = [solve(problem, beek) for _ in range(a.repetitions)]
    fresh = []
    for _ in range(a.repetitions):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(path), '--beek', str(beek), '--worker'], check=True, capture_output=True, text=True)
        fresh.append(json.loads(result.stdout))
    env = {k: shared[0][k] for k in ('z3_version', 'smt.random_seed', 'sat.random_seed')}
    if any({k:r[k] for k in env} != env for r in shared + fresh):
        raise RuntimeError('Z3 environment differs between calls')
    report = {'problem': str(path), 'problem_sha256': hashlib.sha256(raw).hexdigest(),
              'objective': problem.get('objective', 'none'), 'environment': env,
              'shared_process': summarize(shared), 'fresh_process': summarize(fresh)}
    if a.output:
        output = a.output.resolve()
        if output == path or output.exists():
            p.error('--output must be a new file')
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
