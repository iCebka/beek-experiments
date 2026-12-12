#!/usr/bin/env python3
"""Summarize saved Kind observations. No cluster access or changes to raw evidence."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
NODES = ('kind-worker', 'kind-worker2', 'kind-worker3')
ORIGINALS = {
    'C3_pure': '20261114T183158Z-fc3b8a',
    'C3_B2': '20261115T030922Z-e77260',
    'C3_B3': '20261120T013203Z-13b45e',
    'C3_B4': '20261115T090126Z-9131f1',
    'C3_B5': '20261115T155922Z-585dd9',
    'C3_B6': '20261115T224206Z-fa8856',
}
CASES = {f'h{h}z{z}' for h in range(1, 7) for z in range(1, 7)}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def condition(pod, name):
    return next((c for c in pod.get('status', {}).get('conditions', [])
                 if c['type'] == name), {})


def state(path):
    pods = read(path / 'pods.json')['items']
    deployment = read(path / 'deployment.json')
    hpa = read(path / 'hpa.json')
    counts = Counter(p['spec'].get('nodeName') or '' for p in pods)
    placement = [counts[n] for n in NODES]
    ready = sum(p.get('status', {}).get('phase') == 'Running'
                and condition(p, 'Ready').get('status') == 'True' for p in pods)
    return {
        'capture_time': (path / 'capture-time.txt').read_text().strip(),
        'deployment_replicas': deployment['spec']['replicas'],
        'deployment_ready': deployment.get('status', {}).get('readyReplicas', 0),
        'hpa_desired': hpa.get('status', {}).get('desiredReplicas'),
        'hpa_current': hpa.get('status', {}).get('currentReplicas'),
        'hpa_min': hpa['spec'].get('minReplicas'),
        'hpa_max': hpa['spec']['maxReplicas'],
        'hpa_uid': hpa['metadata']['uid'],
        'deployment_uid': deployment['metadata']['uid'],
        'pods': len(pods), 'ready': ready, 'unassigned': counts[''],
        'placement': placement, 'skew': max(placement) - min(placement),
        'other_nodes': {n: c for n, c in counts.items() if n and n not in NODES},
        'image_ids': dict(sorted(Counter(
            c.get('imageID') or '(missing)' for p in pods
            for c in p.get('status', {}).get('containerStatuses', [])
        ).items())),
    }, pods


def inspect_run(run):
    run = Path(run)
    meta = read(run / 'orchestrator-run.json')
    family, case = run.parent.parent.parent.name, meta['case']
    require(family in ORIGINALS and case in CASES, f'Unexpected family/case: {family}/{case}')
    require(run.parent.parent.name == case and run.name == meta['run_id'], 'Run path/metadata mismatch')
    require(meta['phase'] == 'finished' and meta['status'] == 'completed'
            and meta['exit_code'] == 0, 'Run not completed')
    k = 2 if family == 'C3_pure' else int(family[-1])
    expected = 3 * k - 1
    initial, old_pods = state(run / 'initial-state')
    final, final_pods = state(run)
    old_uids = {p['metadata']['uid'] for p in old_pods}
    final_uids = {p['metadata']['uid'] for p in final_pods}
    new = {p['metadata']['uid']: p for p in final_pods if p['metadata']['uid'] not in old_uids}
    new_pods = [{
        'uid': uid, 'name': p['metadata']['name'],
        'phase': p.get('status', {}).get('phase'),
        'node': p['spec'].get('nodeName') or None,
        'pod_scheduled': condition(p, 'PodScheduled'),
    } for uid, p in sorted(new.items())]
    events = []
    for event in read(run / 'events.json')['items']:
        obj = event.get('involvedObject', {})
        uid, reason = obj.get('uid'), event.get('reason')
        if ((uid == final['hpa_uid'] and reason == 'SuccessfulRescale')
                or (uid in new and reason in ('Scheduled', 'FailedScheduling'))):
            events.append({'first_time': event.get('firstTimestamp') or event.get('eventTime') or event.get('metadata', {}).get('creationTimestamp'),
                           'last_time': event.get('lastTimestamp'), 'reason': reason,
                           'uid': uid, 'name': obj.get('name'), 'message': event.get('message'),
                           'count': event.get('count')})
    events.sort(key=lambda e: (e['first_time'] or '', e['reason'], e['uid']))
    stimulus_file = run / 'stimulus.json'
    stimulus = read(stimulus_file) if stimulus_file.is_file() else {
        'mode': 'cpu_boost', 'boost_pod': (run / 'boost-pod.txt').read_text().strip(),
        'boost_applied': True}
    for key, filename in [('boost_start', 'boost-command-start-utc.txt'), ('boost_end', 'boost-command-end-utc.txt')]:
        if (run / filename).is_file():
            stimulus[key] = (run / filename).read_text().strip()
    issues = []
    initial_ok = (initial['deployment_replicas'] == expected and initial['pods'] == expected
                  and initial['ready'] == expected and initial['unassigned'] == 0
                  and not initial['other_nodes'] and initial['placement'][2] == k
                  and sorted(initial['placement'][:2]) == [k-1, k]
                  and initial['hpa_min'] == expected and initial['hpa_max'] == expected + 1)
    if not initial_ok:
        issues.append('Initial snapshot does not match the expected prepared state.')
    growth = final['deployment_replicas'] == expected + 1 and final['hpa_desired'] == expected + 1
    one_new = len(new) == 1 and old_uids <= final_uids and final['pods'] == expected + 1
    same_objects = (initial['hpa_uid'] == final['hpa_uid'] and initial['deployment_uid'] == final['deployment_uid'])
    if not same_objects:
        issues.append('HPA or Deployment identity changed.')
    if not growth:
        issues.append('Expected additional replica request not established at final snapshot.')
    if not one_new:
        issues.append('Exactly one additional Pod with all initial Pods retained was not established.')
    if final['other_nodes']:
        issues.append('Pods assigned outside the three expected workers.')
    scheduling = 'inconclusive'
    balance = 'not_applicable' if family == 'C3_pure' else 'inconclusive'
    if initial_ok and growth and one_new and same_objects and not final['other_nodes']:
        pod = new_pods[0]
        failed_event = any(e['reason'] == 'FailedScheduling' and e['uid'] == pod['uid'] for e in events)
        cond = pod['pod_scheduled']
        if (final['unassigned'] == 1 and pod['node'] is None and pod['phase'] == 'Pending'
                and cond.get('status') == 'False' and cond.get('reason') == 'Unschedulable'):
            scheduling = 'violation_observed'
            if not failed_event:
                issues.append('Unschedulable condition observed; matching FailedScheduling event absent.')
        elif final['unassigned'] == 0 and pod['node'] in NODES and final['ready'] == expected + 1:
            scheduling = 'no_violation_at_endpoint'
            if failed_event:
                issues.append('New Pod has a FailedScheduling event but is Ready at the endpoint; inspect history.')
        else:
            issues.append('Additional Pod outcome does not match either endpoint criterion.')
        if family != 'C3_pure' and final['unassigned'] == 0:
            if final['skew'] > 1:
                balance = 'violation_observed'
            elif final['ready'] == expected + 1:
                balance = 'no_violation_at_endpoint'
        elif family != 'C3_pure':
            balance = 'not_exercised_full_placement'
    return {'family': family, 'case': case, 'campaign_id': meta['campaign_id'],
            'repetition': meta['repetition'], 'run_id': meta['run_id'], 'snapshot': str(run),
            'initial': initial, 'final': final, 'initial_admissible': initial_ok,
            'scale_up_observed': growth, 'one_additional_pod': one_new,
            'stimulus': stimulus, 'new_pods': new_pods, 'events': events,
            'schedulability': scheduling, 'balance': balance, 'notes': issues}


def campaign(family_dir, campaign_id, exhaustive=False):
    family_dir = Path(family_dir).resolve()
    require(Path(campaign_id).name == campaign_id, 'Invalid campaign ID')
    folder = family_dir / 'campaigns' / campaign_id
    manifest = read(folder / 'campaign.json')
    require(manifest['family'] == family_dir.name and manifest['campaign_id'] == campaign_id, 'Campaign manifest mismatch')
    cases, reps = manifest['cases'], manifest['repetitions']
    require(len(cases) == len(set(cases)) and set(cases) <= CASES and isinstance(reps, int) and reps > 0, 'Invalid campaign slots')
    if exhaustive:
        require(set(cases) == CASES and reps == 1, 'Original campaign does not cover 36 configurations once')
    expected = {(c, r) for c in cases for r in range(1, reps + 1)}
    ledger = folder / 'runs.jsonl'
    records = [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()] if ledger.exists() else []
    completed = {}
    for record in records:
        if record['phase'] != 'finished' or record['status'] != 'completed' or record['exit_code'] != 0:
            continue
        slot = (record['case'], record['repetition'])
        require(record['campaign_id'] == campaign_id and slot in expected, 'Unexpected campaign record')
        require(slot not in completed, f'Duplicate completed slot: {slot}')
        relative = Path(record['case']) / 'final-snapshots' / record['run_id']
        require(Path(record['run_id']).name == record['run_id'] and Path(record['snapshot_dir']) == relative, 'Invalid snapshot path')
        run = family_dir / relative
        require(read(run / 'orchestrator-run.json') == record, f'Ledger/snapshot mismatch: {run}')
        completed[slot] = inspect_run(run)
        completed[slot]['campaign_directory'] = str(folder)
    missing = sorted(expected - completed.keys())
    return ({'family': family_dir.name, 'campaign_id': campaign_id, 'expected': len(expected),
            'completed': len(completed), 'missing_slots': missing,
            'campaign_directory': str(folder), 'manifest': manifest},
            [completed[slot] for slot in sorted(completed)])


def compact(row):
    out = {key: row[key] for key in ('family', 'case', 'campaign_id', 'repetition', 'run_id', 'snapshot', 'initial_admissible', 'scale_up_observed', 'one_additional_pod', 'schedulability', 'balance')}
    out['stimulus'] = row['stimulus']['mode']
    for stage in ('initial', 'final'):
        for key in ('deployment_replicas', 'hpa_desired', 'pods', 'ready', 'unassigned', 'placement', 'skew'):
            value = row[stage][key]
            out[f'{stage}_{key}'] = '/'.join(map(str, value)) if isinstance(value, list) else value
    out['notes'] = '; '.join(row['notes'])
    return out


def output_dir(path, sources=()):
    path = Path(path).resolve()
    for source in (ROOT / 'results', ROOT / 'failure_cases', *sources):
        source = Path(source).resolve()
        require(path != source and source not in path.parents, 'Reports must be outside raw evidence directories')
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_report(out, rows, coverage):
    sources = [Path(c['campaign_directory']).parent.parent for c in coverage]
    sources.extend(Path(r['snapshot']).resolve().parent.parent.parent for r in rows)
    out = output_dir(out, sources)
    (out / 'runs.json').write_text(json.dumps({'campaigns': coverage, 'runs': rows}, indent=2) + '\n')
    compact_rows = [compact(row) for row in rows]
    with (out / 'runs.csv').open('w', newline='', encoding='utf-8') as stream:
        if compact_rows:
            writer = csv.DictWriter(stream, fieldnames=list(compact_rows[0]))
            writer.writeheader()
            writer.writerows(compact_rows)
        else:
            stream.write('family,case,campaign_id,run_id\n')
    lines = ['Kind snapshot observations', 'Worker order: kind-worker, kind-worker2, kind-worker3.',
             'Endpoint observations, not formal intent verdicts.', '']
    for c in coverage:
        subset = [r for r in rows if r.get('campaign_directory') == c['campaign_directory']]
        lines += [f"{c['family']} / {c['campaign_id']}: {c['completed']}/{c['expected']} completed",
                  f"  Source: {c['campaign_directory']}",
                  f"  Runner environment: {c['manifest'].get('runner_environment', {})}",
                  f"  Schedulability: {dict(sorted(Counter(r['schedulability'] for r in subset).items()))}",
                  f"  Balance: {dict(sorted(Counter(r['balance'] for r in subset).items()))}"]
        if c['missing_slots']:
            lines.append(f"  Missing slots: {c['missing_slots']}")
    for r in rows:
        lines += ['', f"{r['family']}/{r['case']} repetition {r['repetition']} ({r['run_id']})", f"  Evidence: {r['snapshot']}",
                  f"  Stimulus: {r['stimulus']['mode']}"]
        for stage in ('initial', 'final'):
            s = r[stage]
            lines.append(f"  {stage}: HPA desired={s['hpa_desired']}, Deployment={s['deployment_replicas']}, Pods={s['pods']}, Ready={s['ready']}, unassigned={s['unassigned']}, placement={tuple(s['placement'])}, skew={s['skew']}")
        lines += [f"  Schedulability: {r['schedulability']}", f"  Balance: {r['balance']}"]
        for p in r['new_pods']:
            lines.append(f"  New Pod: {p['name']} | {p['phase']} | {p['node'] or 'unassigned'} | PodScheduled={p['pod_scheduled'].get('status')} ({p['pod_scheduled'].get('reason', '')})")
        for e in r['events']:
            lines.append(f"  {e['first_time']} {e['reason']} {e['name']}: {e['message']}")
        lines.extend(f'  Note: {note}' for note in r['notes'])
    (out / 'summary.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{len(rows)} runs summarized in {out}')


def campaign_family(directory):
    """Resolve a family directory or its campaigns/ directory."""
    directory = Path(directory).resolve()
    family = directory.parent if directory.name == 'campaigns' else directory
    require((family / 'campaigns').is_dir(), f'Expected a family or campaigns/ directory: {directory}')
    return family


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    one = sub.add_parser('run', help='Inspect one completed snapshot')
    one.add_argument('snapshot', type=Path)
    one.add_argument('--output', type=Path, default=ROOT / 'reports' / 'run')
    batch = sub.add_parser('campaign', help='Read completed slots from a campaign ledger')
    batch.add_argument('directory', type=Path, help='Family directory or its campaigns/ directory')
    batch.add_argument('campaign_id')
    batch.add_argument('--output', type=Path, help='Report directory (default: reports/campaigns/<source>/<family>/<id>)')
    all_runs = sub.add_parser('originals', help='Summarize the six selected original campaigns')
    all_runs.add_argument('--root', type=Path, default=ROOT / 'results')
    all_runs.add_argument('--output', type=Path, default=ROOT / 'reports' / 'originals')
    args = parser.parse_args()
    coverage, rows = [], []
    if args.mode == 'run':
        rows = [inspect_run(args.snapshot)]
    elif args.mode == 'campaign':
        family = campaign_family(args.directory)
        c, rows = campaign(family, args.campaign_id)
        coverage.append(c)
        if args.output is None:
            args.output = ROOT / 'reports' / 'campaigns' / family.parent.name / family.name / args.campaign_id
    else:
        for family, campaign_id in ORIGINALS.items():
            c, runs = campaign(args.root / family, campaign_id, exhaustive=True)
            coverage.append(c)
            rows.extend(runs)
    write_report(args.output, rows, coverage)
    return 1 if any(c['missing_slots'] for c in coverage) else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f'Analysis failed: {exc}')
