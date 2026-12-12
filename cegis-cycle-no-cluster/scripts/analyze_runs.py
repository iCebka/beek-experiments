#!/usr/bin/env python3
"""Audit and extract all finalized rounds in a Beek results directory."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from round_selection import select_rounds


def main():
    scripts = Path(__file__).resolve().parent
    root = scripts.parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('runs', type=Path, help='Directory containing round-NN directories')
    p.add_argument('--formal', type=Path, default=root.parent / 'formal-exhaustive-verifications/yaml-input/results')
    p.add_argument('--inputs', type=Path, default=root / 'beek_c3_family')
    p.add_argument('--output', type=Path, help='New report directory; defaults to a timestamped directory under reports/')
    a = p.parse_args()
    runs, formal, inputs = (x.expanduser().resolve() for x in (a.runs, a.formal, a.inputs))
    try:
        rounds, pending = select_rounds(runs)
    except ValueError as exc:
        p.error(str(exc))
    if not (formal / 'summary.csv').is_file():
        p.error(f'Missing formal summary: {formal / "summary.csv"}')
    if not inputs.is_dir():
        p.error(f'Missing inputs directory: {inputs}')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out = (a.output or root / 'reports' / f'{runs.name}-analysis' / stamp).expanduser().resolve()
    for source in (runs, formal, inputs):
        if out == source or source in out.parents:
            p.error('Report directory must be outside source directories')
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        p.error(f'Report directory already exists: {out}')
    snapshot = {'runs':str(runs), 'formal':str(formal), 'inputs':str(inputs), 'rounds':[r.name for r in rounds], 'pending_rounds':[r.name for r in pending], 'expected_campaigns':24*len(rounds), 'stages':{}}
    def save():
        (out/'analysis.json').write_text(json.dumps(snapshot,indent=2)+'\n')
    save()
    selection = [v for r in rounds for v in ('--round', str(int(r.name[-2:])))]
    steps = [
        ('artifact_audit', ['audit_campaign_artifacts.py','--runs',str(runs),'--formal',str(formal),'--inputs',str(inputs),'--output',str(out/'artifact-audit'),*selection]),
        ('extraction', ['collect_beek_chapter6.py','--runs',str(runs),'--formal',str(formal),'--output',str(out/'extracted'),*selection]),
        ('derived_audit', ['audit_reproducibility.py',str(out/'extracted')]),
    ]
    for name, args in steps:
        print(f'\n=== {name} ===', flush=True)
        code = subprocess.run([sys.executable, str(scripts / args[0]), *args[1:]]).returncode
        snapshot['stages'][name] = {'exit_code':code}
        save()
        if code:
            print(f'Failed at {name}; later stages not executed. Reports: {out}', file=sys.stderr)
            return 1
    print(f'\nAnalysis complete: {out}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
