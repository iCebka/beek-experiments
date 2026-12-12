#!/usr/bin/env python3
"""Compare the input dictionaries produced by the two model construction paths.

Run from yaml-input/ with the same Python environment as the YAML sweep.
No verifier, compiler, or PAN search is invoked. The native generator is
reconstructed from each archived source; the YAML model is rebuilt using the
original experiment's construct() function and checked against its archive.
"""
import argparse
import ast
import csv
import hashlib
import importlib
import json
import symtable
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

CASES = ('C3', *(f'C3_B{k}' for k in range(2, 7)))
KEYS = [(c, h, z) for c in CASES for h in range(1, 7) for z in range(1, 7)]


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(model):
    return hashlib.sha256(json.dumps(model, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def execute_generator(source, filename):
    """Execute the exact archived generate_S3 body, not a reimplementation.

    The archived samples use only int, range and deepcopy from outside the
    function. Refuse other dependencies instead of guessing their behavior.
    This avoids Kivi's import-time CLI and logging initialization.
    """
    module = ast.parse(source, filename=filename)
    funcs = [n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == 'generate_S3']
    if len(funcs) != 1 or funcs[0].decorator_list:
        raise ValueError('Expected one undecorated generate_S3 function')
    node = funcs[0]
    isolated = ast.Module(body=[node], type_ignores=[])
    # Compile the exact original AST; the unparse is only for scope inspection.
    symbols = symtable.symtable(ast.unparse(isolated), filename, 'exec')
    scope = symbols.get_children()[0]
    globals_used = {s.get_name() for s in scope.get_symbols() if s.is_global() and s.is_referenced()}
    allowed = {'int', 'range', 'deepcopy'}
    if not globals_used <= allowed or scope.get_children():
        raise ValueError(f'Generator has unreviewed external dependencies: {sorted(globals_used - allowed)} or nested scopes')
    ns = {'__builtins__': {'int': int, 'range': range}, 'deepcopy': deepcopy}
    exec(compile(isolated, filename, 'exec'), ns)
    model = ns['generate_S3'](3)
    if not isinstance(model, dict):
        raise ValueError('generate_S3 did not return a dictionary')
    return model


def native_model(root, case, h, z):
    group = case.lower().replace('_', '-')
    archive = root / group / f'h{h}z{z}'
    path = archive / 'case_generator.py'
    source = path.read_bytes()
    metadata = read_json(archive / 'experiment.json')
    expected = dict(kivi_case='c3', results_group=group, hostname_maxSkew=h, zone_maxSkew=z, runner_exit_code=0)
    for key, value in expected.items():
        if metadata.get(key) != value:
            raise ValueError(f'Native archive metadata mismatch: {key}')
    if metadata.get('case_generator_sha256') != hashlib.sha256(source).hexdigest():
        raise ValueError('Native generator SHA-256 mismatch')
    if not (archive / 'temp' / 's3' / '3' / 'main.pml').is_file():
        raise FileNotFoundError('Missing native scale-3 PROMELA archive')
    model = execute_generator(source.decode('utf-8'), str(path))
    if len(model['setup']['nodes']) != 3:
        raise ValueError('Native generator returned a different node count')
    spread = model['setup']['podTemplates'][0]['topoSpreadConstraints']
    if len(spread) != 2 or {r['topologyKey']: r['maxSkew'] for r in spread} != {'hostname': h, 'zone': z}:
        raise ValueError('Native generator returned different maxSkew values')
    return model


def differences(native, yaml, path=''):
    """Ignore dictionary key order only. Preserve list order and value types."""
    if type(native) is not type(yaml):
        yield dict(path=path or '/', kind='TYPE', native=native, yaml=yaml)
    elif isinstance(native, dict):
        for key in sorted(native.keys() | yaml.keys()):
            child = path + '/' + str(key).replace('~', '~0').replace('/', '~1')
            if key not in native:
                yield dict(path=child, kind='ONLY_YAML', yaml=yaml[key])
            elif key not in yaml:
                yield dict(path=child, kind='ONLY_NATIVE', native=native[key])
            else:
                yield from differences(native[key], yaml[key], child)
    elif isinstance(native, list):
        if len(native) != len(yaml):
            yield dict(path=path or '/', kind='LENGTH', native=len(native), yaml=len(yaml))
        for i, (a, b) in enumerate(zip(native, yaml)):
            yield from differences(a, b, path + '/' + str(i))
        for i in range(min(len(native), len(yaml)), max(len(native), len(yaml))):
            if i >= len(native):
                yield dict(path=path + '/' + str(i), kind='ONLY_YAML', yaml=yaml[i])
            else:
                yield dict(path=path + '/' + str(i), kind='ONLY_NATIVE', native=native[i])
    elif native != yaml:
        yield dict(path=path or '/', kind='VALUE', native=native, yaml=yaml)



def compare_models(native, yaml):
    """Report strict equality and a single, explicit workload-label renaming.

    No generic label normalization is performed. Only the native singleton
    {"name": "app"} may be renamed to {"run": "h1-app"}, at the active
    Pods, the single Pod template, and its two topology-spread selectors.
    The renaming must occur consistently at every one of those positions.
    All other fields, types, list order and labels are compared strictly.
    """
    raw = list(differences(native, yaml))
    if not raw:
        return 'MATCH', raw, [], []
    old, new = {'name': 'app'}, {'run': 'h1-app'}
    candidate = deepcopy(native)
    locations = []
    try:
        a, b = candidate['setup'], yaml['setup']
        if len(a['podTemplates']) != 1 or len(b['podTemplates']) != 1:
            return 'DIFFERENCE', raw, raw, []
        if len(a['pods']) != len(b['pods']):
            return 'DIFFERENCE', raw, raw, []
        # Do not accept a renaming if it could collide with an existing
        # workload label on another node, inactive Pod or affinity rule.
        if any(set(node.get('labels', {})) & {'name', 'run'}
               for setup in (a, b) for node in setup['nodes']):
            return 'DIFFERENCE', raw, raw, []
        pa, pb = a['podTemplates'][0], b['podTemplates'][0]
        if any(set(rule.get('labels', {})) & {'name', 'run'}
               for template in (pa, pb) for rule in template.get('affinityRules', [])):
            return 'DIFFERENCE', raw, raw, []
        targets = [(pa, pb, '/setup/podTemplates/0/labels')]
        sa, sb = pa['topoSpreadConstraints'], pb['topoSpreadConstraints']
        if len(sa) != 2 or len(sb) != 2 or {r['topologyKey'] for r in sa} != {'hostname', 'zone'}:
            return 'DIFFERENCE', raw, raw, []
        targets.extend((x, y, f'/setup/podTemplates/0/topoSpreadConstraints/{i}/labels')
                       for i, (x, y) in enumerate(zip(sa, sb)))
        for i, (x, y) in enumerate(zip(a['pods'], b['pods'])):
            if x['status'] == y['status'] == 1:
                targets.append((x, y, f'/setup/pods/{i}/labels'))
            elif x['status'] != y['status'] or any(set(p.get('labels', {})) & {'name', 'run'} for p in (x, y)):
                return 'DIFFERENCE', raw, raw, []
        if not all(x.get('labels') == old and y.get('labels') == new for x, y, _ in targets):
            return 'DIFFERENCE', raw, raw, []
        for x, _, path in targets:
            x['labels'] = deepcopy(new)
            locations.append(path)
    except (KeyError, TypeError, AttributeError):
        return 'DIFFERENCE', raw, raw, []
    residual = list(differences(candidate, yaml))
    return ('MATCH_LABEL_RENAMED' if not residual else 'DIFFERENCE'), raw, residual, locations


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('yaml_results', type=Path)
    ap.add_argument('native_results', type=Path)
    ap.add_argument('--base', type=Path, default=Path('beek_c3_family'))
    ap.add_argument('--beek-root', type=Path, default=Path('Beek'))
    ap.add_argument('--output', type=Path, default=Path('reports/input-models'))
    ap.add_argument('--case', choices=CASES, action='append', help='Limit to selected families')
    ap.add_argument('--pair', nargs=2, type=int, action='append', metavar=('H','Z'), help='Limit to selected pairs')
    args = ap.parse_args()
    sys.path.insert(0, str(args.beek_root.resolve()))
    builder = importlib.import_module('beek_model_builder')
    from regression_c3_oracle_corrected import construct
    if Path(builder.__file__).resolve() != (args.beek_root / 'beek_model_builder.py').resolve():
        raise RuntimeError('Imported an unexpected Beek model builder')
    rows, details = [], []
    if args.pair and any(not (1 <= h <= 6 and 1 <= z <= 6) for h, z in args.pair):
        ap.error('H and Z must be in 1..6')
    keys = [(c,h,z) for c,h,z in KEYS if (not args.case or c in args.case) and (not args.pair or [h,z] in args.pair)]
    for case, h, z in keys:
        label = f'{case}/h{h}z{z}'
        row = dict(case=case, h=h, z=z, yaml_archive='', comparison='', native_sha256='', yaml_sha256='', differences='', residual_differences='', label_renaming_locations='', detail='')
        try:
            archive = args.yaml_results / case / f'h{h}z{z}'
            rebuilt = construct(args.base.resolve(), case, h, z, builder)
            saved = read_json(archive / 'model.json')
            record = read_json(archive / 'result.json')
            if (record.get('case'), record.get('h'), record.get('z')) != (case, h, z):
                raise ValueError('YAML result metadata mismatch')
            row['yaml_sha256'] = digest(rebuilt)
            archive_diff = list(differences(saved, rebuilt))
            row['yaml_archive'] = 'MATCH' if not archive_diff and record.get('model_sha256') == digest(saved) else 'DIFFERENCE'
            native = native_model(args.native_results, case, h, z)
            row['native_sha256'] = digest(native)
            status, changes, residual, locations = compare_models(native, rebuilt)
            row['differences'] = len(changes)
            row['residual_differences'] = len(residual)
            row['label_renaming_locations'] = len(locations)
            row['comparison'] = status
            if archive_diff or row['yaml_archive'] != 'MATCH' or changes:
                details.append(dict(configuration=label, native_vs_yaml=changes, residual_after_label_renaming=residual,
                                    label_renaming_locations=locations, saved_vs_rebuilt=archive_diff,
                                    recorded_yaml_hash=record.get('model_sha256'), yaml_archive=row['yaml_archive']))
        except (OSError, ValueError, KeyError, TypeError, NameError, ImportError, AssertionError, SyntaxError) as exc:
            row['comparison'] = 'MISSING' if isinstance(exc, FileNotFoundError) else 'ERROR'
            row['detail'] = f'{type(exc).__name__}: {exc}'
        rows.append(row)
    lines = ['Input dictionaries: native generate_S3(3) vs Beek YAML model builder',
             'Dictionary key order ignored; list order, field presence and types preserved.',
             'Native model reconstructed from the hash-checked archived generator; YAML model rebuilt and checked against saved model.json.',
             'MATCH_LABEL_RENAMED: equality after only the explicit, consistent workload-label renaming name=app -> run=h1-app.',
             '', 'Case       N   Exact  Label renamed  Difference  Missing  Error  YAML archive match']
    for case in (*(c for c in CASES if not args.case or c in args.case), 'Total'):
        selected = rows if case == 'Total' else [r for r in rows if r['case'] == case]
        counts = Counter(r['comparison'] for r in selected)
        archived = sum(r['yaml_archive'] == 'MATCH' for r in selected)
        lines.append(f'{case:<10} {len(selected):>3} {counts["MATCH"]:>6} {counts["MATCH_LABEL_RENAMED"]:>14} {counts["DIFFERENCE"]:>11} {counts["MISSING"]:>8} {counts["ERROR"]:>6} {archived:>19}')
    lines += ['', 'Raw differences by field path (full per-configuration details in differences.json):']
    patterns = Counter((d['kind'], d['path']) for item in details for d in item['native_vs_yaml'])
    lines += [f'{count:>3}  {kind:<12} {path}' for (kind, path), count in sorted(patterns.items())] or ['None']
    lines += ['', 'Residual differences after the permitted label renaming:']
    patterns = Counter((d['kind'], d['path']) for item in details for d in item['residual_after_label_renaming'])
    lines += [f'{count:>3}  {kind:<12} {path}' for (kind, path), count in sorted(patterns.items())] or ['None']
    lines += ['', 'Errors / archive inconsistencies:']
    lines += [f'{r["case"]}/h{r["h"]}z{r["z"]}: {r["comparison"]}; YAML archive={r["yaml_archive"]}; {r["detail"]}' for r in rows if r['comparison'] in ('ERROR', 'MISSING') or r['yaml_archive'] != 'MATCH'] or ['None']
    lines += ['', 'This checks the constructors before Kivi preprocessing. It does not inspect effective CLI/default intents or claim equivalence of verification executions.']
    # Preserve raw and residual differences separately.
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / 'input-models.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (args.output / 'differences.json').write_text(json.dumps(details, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    report = '\n'.join(lines) + '\n'
    (args.output / 'input-models.txt').write_text(report, encoding='utf-8')
    print(report, end='')
    return 0 if all(r['comparison'] in ('MATCH', 'MATCH_LABEL_RENAMED') and r['yaml_archive'] == 'MATCH' for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
