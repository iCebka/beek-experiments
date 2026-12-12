#!/usr/bin/env python3
"""Compare audited CEGIS exports over their common rounds, without rerunning experiments."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

CASES = ('C3', *(f'C3_B{k}' for k in range(2, 7)))
TREATMENTS = ('T00', 'T10', 'T01', 'T11')
KEY = ('round', 'case', 'treatment')


def read(root, name):
    with (root / name).open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def index(rows, keys):
    result = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        if key in result:
            raise ValueError(f'Duplicate key: {key}')
        result[key] = row
    return result


def load(root):
    audit = json.loads((root / 'derived_audit.json').read_text())
    if audit.get('errors') != []:
        raise ValueError(f'Derived audit not successful: {root}')
    campaigns = index(read(root, 'cegis_campaigns.csv'), KEY)
    rounds = {k[0] for k in campaigns}
    if not rounds or set(campaigns) != {(r,c,t) for r in rounds for c in CASES for t in TREATMENTS}:
        raise ValueError(f'Incomplete campaign grid: {root}')
    ids = {r['campaign_id']: k for k,r in campaigns.items()}
    if len(ids) != len(campaigns):
        raise ValueError(f'Duplicate campaign IDs: {root}')
    history = defaultdict(list)
    for row in read(root, 'cegis_candidate_history.csv'):
        key = tuple(row[k] for k in KEY)
        if ids.get(row['campaign_id']) != key:
            raise ValueError(f'History identity mismatch: {key}')
        history[key].append(row)
    traces = {}
    for key,c in campaigns.items():
        rows = sorted(history[key], key=lambda r: int(r['iteration']))
        if not rows or [int(r['iteration']) for r in rows] != list(range(int(c['total_verifications']))):
            raise ValueError(f'Incomplete history: {key}')
        traces[key] = [{'candidate':json.loads(r['candidate']), 'status':r['verification_status'],
                        'violated_intents':sorted(json.loads(r['violated_intents'])),
                        'next':json.loads(r['proposed_next_candidate']) if r['proposed_next_candidate'] else None} for r in rows]
        if c['status'] != 'PASS' or c['reference_valid'] != 'True' or traces[key][-1]['status'] != 'PASS':
            raise ValueError(f'Invalid final repair: {key}')
    formal = index(read(root, 'formal_audit.csv'), ('case','h','z'))
    if set(formal) != {(c,str(h),str(z)) for c in CASES for h in range(1,7) for z in range(1,7)} or any(r['result'] != 'MATCH' for r in formal.values()):
        raise ValueError(f'Incomplete formal reference: {root}')
    reference = {k:(r['observed'],r['model_sha256']) for k,r in formal.items()}
    return campaigns, traces, rounds, reference


def write_csv(path, rows):
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def aggregate(rows, keys):
    groups = defaultdict(list)
    for r in rows: groups[tuple(r[k] for k in keys)].append(r)
    result = []
    for key,g in sorted(groups.items()):
        record = dict(zip(keys,key))
        record.update(campaigns=len(g), sequence_matches=sum(r['sequence_equal'] for r in g),
                      history_matches=sum(r['history_equal'] for r in g), final_matches=sum(r['final_equal'] for r in g),
                      cost_matches=sum(r['cost_equal'] for r in g))
        for side in ('historical','reproduced'):
            record[f'{side}_minimal'] = sum(r[f'{side}_minimal'] for r in g)
            record[f'{side}_verifications'] = sum(r[f'{side}_verifications'] for r in g)
            record[f'{side}_mean_verifications'] = mean(r[f'{side}_verifications'] for r in g)
            record[f'{side}_mean_wall_s'] = mean(r[f'{side}_wall_s'] for r in g)
            record[f'{side}_distinct_sequences'] = len({r[f'{side}_sequence'] for r in g}) if 'case' in keys else ''
        record['delta_verifications'] = record['reproduced_verifications'] - record['historical_verifications']
        result.append(record)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('historical',type=Path,help='Historical extracted/ directory')
    p.add_argument('reproduced',type=Path,help='Reproduced extracted/ directory')
    p.add_argument('--output',type=Path,required=True,help='New output directory')
    a=p.parse_args()
    hroot,rroot,out=(x.resolve() for x in (a.historical,a.reproduced,a.output))
    if any(out==x or x in out.parents for x in (hroot,rroot)) or out.exists():
        p.error('Output must be a new directory outside both input exports')
    try:
        h,ht,hr,hf=load(hroot); r,rt,rr,rf=load(rroot)
        if hf!=rf: raise ValueError('Formal verdicts or model hashes differ between exports')
        common=hr & rr
        if not common: raise ValueError('No common rounds')
        rows=[]
        for key in sorted(k for k in h if k[0] in common):
            x,y=h[key],r[key]
            rec=dict(zip(KEY,key))
            for side,c,tr in (('historical',x,ht[key]),('reproduced',y,rt[key])):
                rec.update({f'{side}_id':c['campaign_id'],f'{side}_final':json.dumps([int(c['verified_h']),int(c['verified_z'])]),
                            f'{side}_cost':json.dumps([int(c['cost_changes']),int(c['cost_distance'])]),
                            f'{side}_minimal':c['globally_minimal']=='True',f'{side}_verifications':int(c['total_verifications']),
                            f'{side}_wall_s':float(c['total_wall_time_s']),
                            f'{side}_sequence':json.dumps([v['candidate'] for v in tr],sort_keys=True)})
            rec.update(sequence_equal=rec['historical_sequence']==rec['reproduced_sequence'],history_equal=ht[key]==rt[key],
                       final_equal=rec['historical_final']==rec['reproduced_final'],cost_equal=rec['historical_cost']==rec['reproduced_cost'],
                       delta_verifications=rec['reproduced_verifications']-rec['historical_verifications'])
            rows.append(rec)
    except (OSError,ValueError,KeyError,TypeError) as e:
        p.error(str(e))
    by_t=aggregate(rows,('treatment',)); by_case=aggregate(rows,('case','treatment'))
    optimized=[r for r in rows if r['treatment'] in ('T01','T11')]
    pairs={(r['round'],r['case'],r['treatment']):r for r in rows}
    contrasts=[]
    for left,right,label in [('T00','T10','Rules without optimization'),('T01','T11','Rules with optimization'),('T00','T01','Optimization without rules'),('T10','T11','Optimization with rules')]:
        rec={'contrast':label,'left':left,'right':right,'pairs':6*len(common)}
        for side in ('historical','reproduced'):
            d=[pairs[r,c,left][f'{side}_verifications']-pairs[r,c,right][f'{side}_verifications'] for r in sorted(common) for c in CASES]
            rec.update({f'{side}_mean_saved':mean(d),f'{side}_positive':sum(v>0 for v in d),f'{side}_zero':sum(v==0 for v in d),f'{side}_negative':sum(v<0 for v in d)})
        contrasts.append(rec)
    out.mkdir(parents=True,exist_ok=False)
    for name,data in [('campaigns.csv',rows),('by_treatment.csv',by_t),('by_case_treatment.csv',by_case),('contrasts.csv',contrasts)]: write_csv(out/name,data)
    report={'historical_export':str(hroot),'reproduced_export':str(rroot),'historical_rounds':sorted(hr),'reproduced_rounds':sorted(rr),
            'common_rounds':sorted(common),'historical_only':sorted(hr-common),'reproduced_only':sorted(rr-common),'formal_reference_matches':len(hf),
            'matched_campaigns':len(rows),'sequence_matches':sum(r['sequence_equal'] for r in rows),'history_matches':sum(r['history_equal'] for r in rows),
            'optimized_campaigns':len(optimized),'optimized_sequence_matches':sum(r['sequence_equal'] for r in optimized),
            'optimized_minimal_reproduced':sum(r['reproduced_minimal'] for r in optimized),'by_treatment':by_t,'contrasts':contrasts}
    (out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['# CEGIS reproduction comparison','',f'Common rounds: {", ".join(sorted(common))}. Matched campaigns: {len(rows)}.',
           f'Formal reference: {len(hf)} matching configuration verdicts and model hashes.', '',
           '| Treatment | Sequence matches | Final matches | Historical calls | Reproduced calls | Historical minimal | Reproduced minimal |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for g in by_t:
        lines.append(f"| {g['treatment']} | {g['sequence_matches']}/{g['campaigns']} | {g['final_matches']}/{g['campaigns']} | {g['historical_verifications']} | {g['reproduced_verifications']} | {g['historical_minimal']}/{g['campaigns']} | {g['reproduced_minimal']}/{g['campaigns']} |")
    lines += ['', '| Contrast | Historical mean calls saved | Reproduced mean calls saved |','|---|---:|---:|']
    lines += [f"| {g['contrast']} | {g['historical_mean_saved']:.3f} | {g['reproduced_mean_saved']:.3f} |" for g in contrasts]
    lines += ['', 'Only common rounds are paired by case and treatment, not by campaign ID. Differences in nonoptimized sequences are reported, not treated as audit failures. Optimized sequence differences, if any, must be investigated. Timings and contrasts are descriptive; this is not a statistical equivalence test or a new verification.', '']
    (out/'README.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('by_treatment','contrasts')},indent=2)); print('Reports:',out)

if __name__=='__main__': main()
