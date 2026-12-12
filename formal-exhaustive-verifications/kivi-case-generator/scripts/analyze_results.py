#!/usr/bin/env python3
"""Summarize archived Kivi case-generator executions (standard library only)."""
import argparse
import ast
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ('c3', *(f'c3-b{k}' for k in range(2, 7)))
KEYS = [(case, h, z) for case in FAMILIES for h in range(1, 7) for z in range(1, 7)]
PML = ('config.pml', 'event.pml', 'intentsCheck.pml', 'main.pml')
FIELDS = ('case', 'h', 'z', 'expected', 'observed', 'result', 'violated_intent',
          'failure_count', 'elapsed_seconds', 'generator_sha256', 'generator_matches_base',
          'archive', 'error')


def expected(case, h, z):
    k = 2 if case == 'c3' else int(case[-1])
    if h == 1 and z < k:
        return 'S'
    return 'B' if case != 'c3' and h >= 2 else 'PASS'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def generator_signature(data):
    """Read the two active literals; normalize only these in the AST."""
    tree = ast.parse(data)
    func, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'generate_S3']
    values, pending = {}, None
    for stmt in func.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        t = stmt.targets[0]
        if not (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name)
                and t.value.id == 'ptcon' and isinstance(t.slice, ast.Constant)):
            continue
        if t.slice.value == 'maxSkew':
            if pending is not None or not isinstance(stmt.value, ast.Constant) or type(stmt.value.value) is not int:
                raise ValueError('invalid maxSkew literal')
            pending = stmt.value
        elif t.slice.value == 'topologyKey':
            key = ast.literal_eval(stmt.value)
            if pending is None or key not in ('hostname', 'zone') or key in values:
                raise ValueError('invalid topologyKey pairing')
            values[key] = pending.value
            pending.value = 1
            pending = None
    if pending is not None or set(values) != {'hostname', 'zone'}:
        raise ValueError('missing spread constraints')
    return values, ast.dump(tree)


def parse_trace(text, case):
    head, sep, summary = text.partition('Summary:')
    if not sep or 'Summary:' in summary:
        raise ValueError('missing or duplicate trace summary')
    checked = re.findall(r'^Working on the intents:\s*([^\n]+)', head, re.M)
    intents = {'pod_always_schedulable'}
    if case != 'c3':
        intents.add('pod_balance_across_node')
    if len(checked) != 1 or set(checked[0].split()) != intents:
        raise ValueError('unexpected checked intents')
    times = re.findall(r'^\s*Elapsed time:\s*([0-9.]+) seconds\s*$', summary, re.M)
    if len(times) != 1:
        raise ValueError('missing elapsed time')
    if re.search(r'^\s*No failure is found!\s*$', summary, re.M):
        if 'Counterexample:' in head or 'Violating intent(s):' in summary or re.search(r'\d+ failure\(s\) found!', summary):
            raise ValueError('contradictory PASS summary')
        return 'PASS', '', 0, float(times[0])
    count = re.findall(r'^\s*(\d+) failure\(s\) found!\s*$', summary, re.M)
    violated = re.findall(r'^\s*Violating intent\(s\):\s*([^\n]+)', summary, re.M)
    if count != ['1'] or len(violated) != 1 or 'Counterexample:' not in head:
        raise ValueError('unrecognized violation summary')
    intent = violated[0].strip()
    if intent not in intents:
        raise ValueError('unexpected violated intent')
    return ('S' if intent == 'pod_always_schedulable' else 'B'), intent, 1, float(times[0])


def read_run(path, key, bases):
    case, h, z = key
    row = dict.fromkeys(FIELDS, '')
    row.update(case=case, h=h, z=z, expected=expected(*key), archive=str(path))
    try:
        info = json.loads((path / 'experiment.json').read_text())
        for field, value in dict(kivi_case='c3', results_group=case, hostname_maxSkew=h,
                                 zone_maxSkew=z, runner_exit_code=0).items():
            if info.get(field) != value:
                raise ValueError(f'{field}: expected {value!r}, got {info.get(field)!r}')
        data = (path / 'case_generator.py').read_bytes()
        row['generator_sha256'] = sha(data)
        if info.get('case_generator_sha256') != row['generator_sha256']:
            raise ValueError('generator hash mismatch')
        values, sig = generator_signature(data)
        if values != {'hostname': h, 'zone': z}:
            raise ValueError('generator parameters do not match directory')
        row['generator_matches_base'] = sig == bases[case]
        if not row['generator_matches_base']:
            raise ValueError('generator differs from base beyond the two maxSkew literals')
        if not (path / 'kivi-run.log').is_file():
            raise ValueError('missing runner log')
        for name in PML:
            if not (path / 'temp/s3/3' / name).stat().st_size:
                raise ValueError(f'empty {name}')
        verdict, intent, count, seconds = parse_trace((path / 'bin/raw-trail.txt').read_text(), case)
        row.update(observed=verdict, violated_intent=intent, failure_count=count,
                   elapsed_seconds=seconds, result='MATCH' if verdict == row['expected'] else 'DIFFERENCE')
    except (OSError, ValueError, TypeError, KeyError, SyntaxError) as exc:
        row.update(result='INVALID', error=str(exc))
    return row


def collect(directory, bases_root=ROOT / 'cases'):
    if not directory.is_dir():
        raise ValueError(f'not a directory: {directory}')
    bases = {case: generator_signature((bases_root / case / 'case_generator.py').read_bytes())[1]
             for case in FAMILIES}
    rows = {}
    for key in KEYS:
        case, h, z = key
        path = directory / case / f'h{h}z{z}'
        # Sweeps pre-create empty slots; these are not executed configurations.
        if path.is_dir() and any(path.iterdir()):
            rows[key] = read_run(path, key, bases)
        elif path.exists() and not path.is_dir():
            raise ValueError(f'not an archive directory: {path}')
    for family in directory.iterdir():
        if not family.is_dir():
            continue
        if family.name not in FAMILIES:
            raise ValueError(f'unknown case directory: {family}')
        for slot in family.iterdir():
            if slot.is_dir() and not re.fullmatch(r'h[1-6]z[1-6]', slot.name):
                raise ValueError(f'unknown configuration directory: {slot}')
    return rows


def write_csv(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def report(rows, output):
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / 'summary.csv', FIELDS, rows.values())
    lines = ['Kivi case-generator archive analysis', 'case       present  PASS    S    B  invalid  matches  absent']
    for case in (*FAMILIES, 'TOTAL'):
        selected = [r for r in rows.values() if case == 'TOTAL' or r['case'] == case]
        c = Counter(r['observed'] for r in selected)
        s = Counter(r['result'] for r in selected)
        total = 216 if case == 'TOTAL' else 36
        lines.append(f'{case:10} {len(selected):7} {c["PASS"]:5} {c["S"]:4} {c["B"]:4} '
                     f'{s["INVALID"]:8} {s["MATCH"]:8} {total-len(selected):7}')
    lines += ['\nDifferences / invalid archives:'] + [f'{r["case"]}/h{r["h"]}z{r["z"]}: {r["result"]} '
             f'expected={r["expected"]} observed={r["observed"]} {r["error"]}'
             for r in rows.values() if r['result'] != 'MATCH']
    text = '\n'.join(lines) + '\n'
    (output / 'summary.txt').write_text(text)
    print(text, end='')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-complete', action='store_true', help='require all 216 archives')
    args = parser.parse_args()
    try:
        rows = collect(args.directory)
        report(rows, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'{exc}\n')
    return int(not rows or any(r['result'] != 'MATCH' for r in rows.values())
               or (args.require_complete and len(rows) != len(KEYS)))


if __name__ == '__main__':
    raise SystemExit(main())
