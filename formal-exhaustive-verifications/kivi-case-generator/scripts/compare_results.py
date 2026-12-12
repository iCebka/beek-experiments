#!/usr/bin/env python3
"""Compare each populated reproduced archive against its historical counterpart."""
import argparse
import re
from collections import Counter
from pathlib import Path

from analyze_results import KEYS, PML, collect, write_csv

FIELDS = ('case', 'h', 'z', 'historical_verdict', 'reproduced_verdict', 'intent_equal',
          'generator_bytes_equal', 'promela_equal', 'different_promela', 'trace_equal',
          'historical_seconds', 'reproduced_seconds', 'status', 'notes')


def normalized_model(path):
    text = path.read_text()
    # Normalize only the known machine-specific Kivi include path.
    if path.name == 'main.pml':
        text = re.sub(r'(?m)^(\s*#include\s+")[^"\n]*/kivi/templates/include\.pml(")',
                      r'\1kivi/templates/include.pml\2', text)
    return text


def normalized_trace(path):
    return re.sub(r'(?m)^\s*Elapsed time:[^\n]*$', '', path.read_text()).strip()


def compare(old, new):
    rows = []
    for key, b in new.items():
        a = old.get(key)
        case, h, z = key
        row = dict.fromkeys(FIELDS, '')
        row.update(case=case, h=h, z=z, reproduced_verdict=b['observed'], reproduced_seconds=b['elapsed_seconds'])
        if b['result'] == 'INVALID' or (a and a['result'] == 'INVALID'):
            row.update(status='INVALID', notes='; '.join(r['error'] for r in (a, b) if r and r['error']))
        elif a is None:
            row.update(status='MISSING', notes='no historical counterpart')
        else:
            pa, pb = Path(a['archive']), Path(b['archive'])
            different = [name for name in PML if normalized_model(pa / 'temp/s3/3' / name)
                         != normalized_model(pb / 'temp/s3/3' / name)]
            intent_equal = a['violated_intent'] == b['violated_intent']
            same = a['observed'] == b['observed'] and intent_equal and not different
            trace_equal = normalized_trace(pa / 'bin/raw-trail.txt') == normalized_trace(pb / 'bin/raw-trail.txt')
            row.update(historical_verdict=a['observed'], historical_seconds=a['elapsed_seconds'],
                       intent_equal=intent_equal, generator_bytes_equal=a['generator_sha256'] == b['generator_sha256'],
                       promela_equal=not different, different_promela=';'.join(different), trace_equal=trace_equal,
                       status='MATCH' if same else 'DIFFERENCE',
                       notes='counterexample/report text differs (excluding elapsed time)' if not trace_equal else '')
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('historical', type=Path)
    parser.add_argument('reproduced', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-complete', action='store_true', help='require all 216 on both sides')
    args = parser.parse_args()
    try:
        old, new = collect(args.historical), collect(args.reproduced)
        rows = compare(old, new)
        args.output.mkdir(parents=True, exist_ok=True)
        write_csv(args.output / 'comparison.csv', FIELDS, rows)
        counts = Counter(r['status'] for r in rows)
        lines = [f'Historical archives: {len(old)}/216', f'Reproduced archives: {len(new)}/216',
                 f'Historical-only slots: {len(old.keys()-new.keys())}',
                 *(f'{status}: {counts[status]}' for status in ('MATCH','DIFFERENCE','INVALID','MISSING')),
                 f'Trace differences among matches: {sum(r["status"] == "MATCH" and not r["trace_equal"] for r in rows)}',
                 '', 'case h z historical reproduced status notes']
        lines += [f'{r["case"]} {r["h"]} {r["z"]} {r["historical_verdict"] or "-"} '
                  f'{r["reproduced_verdict"] or "-"} {r["status"]} '
                  f'{r["different_promela"]} {r["notes"]}' for r in rows]
        text = '\n'.join(lines) + '\n'
        (args.output / 'comparison.txt').write_text(text)
        print(text, end='')
    except (OSError, ValueError) as exc:
        parser.exit(2, f'{exc}\n')
    return int(not rows or counts['MATCH'] != len(rows) or (args.require_complete and
               (len(old) != len(KEYS) or len(new) != len(KEYS))))


if __name__ == '__main__':
    raise SystemExit(main())
