#!/usr/bin/env python3
"""Compare two Kind campaigns by configuration and repetition."""
import argparse
from collections import Counter
import csv
import json
import re
from pathlib import Path
import sys

from analyze_results import ROOT, campaign, campaign_family, output_dir, require

KEYS = ('deployment_replicas', 'hpa_desired', 'pods', 'ready', 'unassigned', 'placement', 'skew')


def state_signature(state, symmetric=False):
    result = {key: state[key] for key in KEYS}
    if symmetric:
        p = result['placement']
        result['placement'] = sorted(p[:2]) + p[2:]
    return result


def slots(coverage):
    manifest = coverage['manifest']
    return {(case, rep) for case in manifest['cases']
            for rep in range(1, manifest['repetitions'] + 1)}


def image_identity(row):
    images = row['initial']['image_ids']
    if (not images or '(missing)' in images
            or sum(images.values()) != row['initial']['pods']):
        return None
    digests = Counter()
    for image_id, count in images.items():
        # Kind may assign a different repository name when importing an image.
        # Compare the recorded SHA-256 identity, never the repository prefix.
        match = re.search(r'(?:^|@|://)sha256:([0-9a-fA-F]{64})$', image_id)
        if match is None:
            return None
        digests['sha256:' + match.group(1).lower()] += count
    return dict(sorted(digests.items()))


def describe(row):
    if row is None:
        return None
    return {'run_id': row['run_id'], 'snapshot': row['snapshot'],
            'initial': state_signature(row['initial']),
            'final': state_signature(row['final']),
            'schedulability': row['schedulability'], 'balance': row['balance'],
            'stimulus': row['stimulus']['mode'],
            'initial_image_ids': sorted(row['initial']['image_ids']),
            'initial_image_digests': image_identity(row),
            'notes': row['notes']}


def compare(a, b, protocol):
    images_a, images_b = image_identity(a), image_identity(b)
    checks = {
        **protocol,
        'input_yaml': (Path(a['snapshot']) / 'deploy_h1-app.yaml').read_bytes()
                      == (Path(b['snapshot']) / 'deploy_h1-app.yaml').read_bytes(),
        'initial_image_identity': images_a is not None and images_a == images_b,
        'stimulus_mode': a['stimulus']['mode'] == b['stimulus']['mode'],
        'initial_state_zone_symmetric': state_signature(a['initial'], True) == state_signature(b['initial'], True),
        'final_state_exact': state_signature(a['final']) == state_signature(b['final']),
        'schedulability': a['schedulability'] == b['schedulability'] and a['schedulability'] != 'inconclusive',
        'balance': a['balance'] == b['balance'] and a['balance'] != 'inconclusive',
        'initial_admissible': a['initial_admissible'] and b['initial_admissible'],
        'scale_up_observed': a['scale_up_observed'] and b['scale_up_observed'],
        'one_additional_pod': a['one_additional_pod'] and b['one_additional_pod'],
    }
    inconclusive = (any(r[key] == 'inconclusive' for r in (a, b) for key in ('schedulability', 'balance'))
                    or images_a is None or images_b is None)
    status = 'MATCH' if all(checks.values()) else ('INCONCLUSIVE' if inconclusive else 'DIFFERENCE')
    return checks, status


def compare_campaigns(ca, rows_a, cb, rows_b):
    require(ca['family'] == cb['family'], 'Campaigns must belong to the same experimental family')
    sa, sb = slots(ca), slots(cb)
    size_a = (len(ca['manifest']['cases']), len(sa))
    size_b = (len(cb['manifest']['cases']), len(sb))
    # Use declared slots rather than completed counts so failures cannot shrink coverage.
    if size_a < size_b:
        selected, scope = sa, 'A'
    elif size_b < size_a:
        selected, scope = sb, 'B'
    else:
        selected, scope = sa | sb, 'union (equal campaign sizes)'
    ma, mb = ca['manifest'], cb['manifest']
    protocol = {key: bool(ma.get(field)) and ma.get(field) == mb.get(field)
                for key, field in [('reference_hashes', 'source_hashes'),
                                   ('runner_environment', 'runner_environment')]}
    a = {(r['case'], r['repetition']): r for r in rows_a}
    b = {(r['case'], r['repetition']): r for r in rows_b}
    rows = []
    for case, rep in sorted(selected):
        slot = (case, rep)
        ra, rb = a.get(slot), b.get(slot)
        missing = [label for label, r, declared in [('A', ra, sa), ('B', rb, sb)] if r is None]
        if missing:
            status, checks = 'MISSING', {}
            reasons = {label: ('not_completed' if slot in declared else 'not_declared')
                       for label, declared in [('A', sa), ('B', sb)] if label in missing}
        else:
            checks, status = compare(ra, rb, protocol)
            reasons = {}
        rows.append({'family': ca['family'], 'case': case, 'repetition': rep,
                     'status': status, 'match': status == 'MATCH', 'missing': reasons,
                     'a': describe(ra), 'b': describe(rb), 'checks': checks})
    return {'campaign_a': ca, 'campaign_b': cb, 'scope': scope,
            'ignored_a': sorted(sa - selected), 'ignored_b': sorted(sb - selected),
            'protocol_checks': protocol, 'rows': rows,
            'counts': dict(Counter(r['status'] for r in rows))}


def write_report(report, out):
    ca, cb = report['campaign_a'], report['campaign_b']
    out = output_dir(out, [Path(c['campaign_directory']).parent.parent for c in (ca, cb)])
    rows = report['rows']
    (out / 'comparison.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    keys = sorted({key for r in rows for key in r['checks']})
    with (out / 'comparison.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=['family', 'case', 'repetition', 'status', 'match', 'run_a', 'run_b', 'missing_a', 'missing_b'] + keys)
        writer.writeheader()
        for r in rows:
            writer.writerow({**{k: r[k] for k in ('family', 'case', 'repetition', 'status', 'match')},
                             'run_a': (r['a'] or {}).get('run_id'), 'run_b': (r['b'] or {}).get('run_id'),
                             'missing_a': r['missing'].get('A'), 'missing_b': r['missing'].get('B'), **r['checks']})
    lines = ['Kind campaign comparison',
             f"A: {ca['campaign_directory']} ({ca['completed']}/{ca['expected']} completed)",
             f"B: {cb['campaign_directory']} ({cb['completed']}/{cb['expected']} completed)",
             f"Scope: {report['scope']}; {len(rows)} selected slots",
             f"Extra slots outside scope: A={len(report['ignored_a'])}, B={len(report['ignored_b'])}",
             'Initial placement accepts zone-A symmetry; final worker counts are compared exactly.',
             'Image identity compares recorded SHA-256 digests and container counts, not repository prefixes.',
             'Comparison concerns saved endpoints and protocol inputs, not all transient states.', '']
    for r in rows:
        lines.append(f"{r['family']}/{r['case']} repetition {r['repetition']}: {r['status']}")
        for label in ('a', 'b'):
            s = r[label]
            if s is None:
                lines.append(f"  {label.upper()}: {r['missing'][label.upper()]}")
                continue
            lines.extend([f"  {label.upper()}: {s['snapshot']}",
                          f"    Initial: {s['initial']}", f"    Final: {s['final']}",
                          f"    Outcomes: {s['schedulability']}, {s['balance']}; stimulus={s['stimulus']}",
                          f"    Image IDs: {s['initial_image_ids']}",
                          f"    Image digests: {s['initial_image_digests']}"])
        lines.extend(f"  {key}: {'OK' if value else 'NOT MATCHED'}" for key, value in r['checks'].items())
    lines.extend(['', f"Matches: {report['counts'].get('MATCH', 0)}/{len(rows)}",
                  f"Statuses: {report['counts']}"])
    (out / 'comparison.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{lines[-2]}; {lines[-1]}; reports in {out}')
    return 0 if rows and all(r['match'] for r in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory_a', type=Path, help='Family directory or its campaigns/ directory')
    parser.add_argument('campaign_id_a')
    parser.add_argument('directory_b', type=Path, help='Family directory or its campaigns/ directory')
    parser.add_argument('campaign_id_b')
    parser.add_argument('--output', type=Path, help='Report directory')
    args = parser.parse_args()
    fa, fb = campaign_family(args.directory_a), campaign_family(args.directory_b)
    require(fa.name == fb.name, 'Campaigns must belong to the same experimental family')
    ca, a = campaign(fa, args.campaign_id_a)
    cb, b = campaign(fb, args.campaign_id_b)
    report = compare_campaigns(ca, a, cb, b)
    out = args.output or (ROOT / 'reports' / 'comparison' / fa.name /
                          f'{fa.parent.name}-{args.campaign_id_a}__vs__{fb.parent.name}-{args.campaign_id_b}')
    return write_report(report, out)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f'Comparison failed: {exc}')
