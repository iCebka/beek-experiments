#!/usr/bin/env python3
"""Read-only audit of archived Beek campaigns against the formal reference.

No model builder, solver, Kivi, SPIN or PAN is executed. Only the report is written.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
from round_selection import select_rounds

CASES = ('C3', *(f'C3_B{k}' for k in range(2, 7)))
PARAMS = ('hostname_skew', 'zone_skew')
TREATMENTS = {('none', 'none'): 'T00', ('vault', 'none'): 'T10',
              ('none', 'min_changes_then_distance'): 'T01',
              ('vault', 'min_changes_then_distance'): 'T11'}
INPUTS = ('cluster', 'deployment', 'initial_state', 'hpa', 'intents', 'events')
INTENTS = {'S': 'pod_always_schedulable', 'B': 'pod_balance_across_node'}

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def model_hash(path):
    return hashlib.sha256(json.dumps(read(path), sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def pair(candidate):
    if set(candidate) != set(PARAMS) or any(type(candidate[k]) is not int or not 1 <= candidate[k] <= 6 for k in PARAMS):
        raise ValueError(f'Invalid candidate: {candidate}')
    return tuple(candidate[k] for k in PARAMS)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runs', type=Path, default=Path('results'))
    p.add_argument('--formal', type=Path, required=True, help='Formal results directory containing summary.csv')
    p.add_argument('--inputs', type=Path, default=Path('beek_c3_family'))
    p.add_argument('--output', type=Path, default=Path('reports/artifact-audit'))
    p.add_argument('--campaign', type=Path, help='Audit a single campaign instead of discovered rounds')
    p.add_argument('--round', type=int, choices=range(1, 100), action='append', help='Audit selected round(s); repeat to select several. Default: completed rounds.')
    a = p.parse_args()
    if a.campaign and a.round:
        p.error('--campaign and --round are mutually exclusive')
    errors, rows, checks = [], [], Counter()
    def check(ok, unit, message):
        checks['passed' if ok else 'failed'] += 1
        if not ok:
            errors.append({'unit': str(unit), 'issue': message})
    with (a.formal/'summary.csv').open(newline='') as f:
        refs = list(csv.DictReader(f))
    ref = {(r['case'], int(r['h']), int(r['z'])): r for r in refs}
    expected = {(c,h,z) for c in CASES for h in range(1,7) for z in range(1,7)}
    if len(refs)!=216 or set(ref)!=expected or any(r['result']!='MATCH' or r['observed'] not in ('PASS','S','B') for r in refs):
        p.error('Formal summary must contain exactly 216 conclusive MATCH records')
    jobs=[]
    if a.campaign:
        jobs.append((a.campaign, None))
    else:
        try:
            rounds, pending = select_rounds(a.runs, a.round)
        except ValueError as exc:
            p.error(str(exc))
        ids=[]
        for rnd in rounds:
            try:
                exps=read(rnd/'c3_family_experiment_summary.json')['experiments']
                combinations=Counter((e['case'], TREATMENTS.get((e['engine'],e['objective']))) for e in exps)
                check(combinations==Counter((c,t) for c in CASES for t in TREATMENTS.values()), rnd, 'Expected one campaign per case/treatment')
                declared=set()
                for e in exps:
                    cid=Path(e['campaign_dir']).name
                    ids.append(cid)
                    d=rnd/e['case']/cid
                    declared.add(d)
                    jobs.append((d,e))
                actual={d for c in CASES for d in (rnd/c).iterdir() if d.is_dir()}
                check(declared==actual, rnd, 'Campaign directory inventory differs from summary')
            except (OSError, ValueError, KeyError, TypeError) as exc:
                check(False,rnd,str(exc))
        count = 24 * len(rounds)
        check(len(ids)==len(set(ids))==count,a.runs,f'Expected {count} unique campaign IDs')
    output=a.output.resolve()
    for root in (a.runs,a.formal,a.inputs,*([a.campaign] if a.campaign else [])):
        root=root.resolve()
        if output==root or root in output.parents: p.error('Report must be outside source directories')
    for d,e in jobs:
        try:
            s=read(d/'campaign-summary.json'); case=s['case']; hist=s['history']; metrics=s['metrics']
            check(s['campaign_id']==d.name,d,'Campaign ID differs from directory')
            check(s['status']=='PASS' and s['collect_metrics'] is True and s['max_verified_candidates']==35,d,'Unexpected campaign status or settings')
            check(len(hist)==s['total_verifications'] and len(hist)==len(list(d.glob('iteration-*'))) and len(hist)>0,d,'History/iteration count mismatch')
            if e:
                for k in ('case','status','objective','verified_candidate','total_verifications'):
                    check(e[k]==s[k],d,f'Round summary differs: {k}')
                for k in ('total_wall_time_s','verification_wall_time_s','reasoning_wall_time_s','synthesis_wall_time_s','constraints_generated','constraints_accepted','additional_candidates_eliminated','z3_check_count'):
                    check(e[k]==metrics[k],d,f'Round metric differs: {k}')
            check(pair(hist[0]['candidate'])==(1,1),d,'Initial candidate is not (1,1)')
            check(hist[-1]['candidate']==s['verified_candidate'] and hist[-1]['verification_status']=='PASS',d,'Final candidate/status mismatch')
            check(s['blocked_candidates']==[h['candidate'] for h in hist[:-1]],d,'Blocked candidate history mismatch')
            check(len({pair(h['candidate']) for h in hist})==len(hist),d,'Repeated candidate')
            stage_records=[]
            for i,histrow in enumerate(hist):
                it=d/f'iteration-{i:03d}'; v=it/'verification'; before=len(errors)
                try:
                    cand=histrow['candidate']; h,z=pair(cand); r=ref[case,h,z]; expected_status='PASS' if r['observed']=='PASS' else 'VIOLATION'
                    vr=read(v/'verification-result.json'); result=vr['verification']; meta=read(v/'verification.json'); met=read(it/'metrics.json'); stage_records.append(met)
                    check(histrow['iteration']==i==vr['run']['iteration']==met['iteration'] and vr['run']['case']==case,it,'Iteration identity mismatch')
                    check(histrow['verification_status']==result['status']==met['verification_status']==expected_status,it,'Verification status differs from reference/history/metrics')
                    check((i==len(hist)-1)==(result['status']=='PASS'),it,'PASS must terminate campaign')
                    check(histrow['violated_intents']==result['violated_intents'],it,'History and result intents differ')
                    expected_intents=[] if expected_status=='PASS' else [INTENTS[r['observed']]]
                    check(set(result['violated_intents'])==set(expected_intents),it,'Reported violating intent differs from formal reference')
                    digest=model_hash(v/'model.json')
                    check(digest==result['model_sha256']==meta['model_sha256']==r['model_sha256'],it,'Model hash differs from reference or metadata')
                    check(all(vr['repair_parameters'][k]['current']==cand[k] and vr['repair_parameters'][k]['original']==1 and vr['repair_parameters'][k]['domain']==list(range(1,7)) for k in PARAMS),it,'Repair parameter record mismatch')
                    model=read(v/'model.json'); spread=model['setup']['podTemplates'][0]['topoSpreadConstraints']; skews={x['topologyKey']:x['maxSkew'] for x in spread}
                    check(skews=={'hostname':h,'zone':z},it,'Model maxSkew differs from candidate')
                    pan=(v/'processes/03_pan_search.stdout.txt').read_text(errors='replace'); counts=re.findall(r'\berrors\s*:\s*(\d+)\b',pan,re.I)
                    pe=int(counts[-1]) if counts else None
                    check(pe is not None and pe==result['pan_errors']==meta['pan_errors'],it,'PAN errors mismatch')
                    if expected_status=='PASS':
                        check(pe==0 and not re.search(r'search not completed|search (?:was )?truncated|out of memory|max search depth too small|VECTORSZ too small',pan,re.I),it,'PASS without completed zero-error search')
                        check(meta['result']=='PASS',it,'Verifier metadata does not support PASS')
                    else:
                        check(pe is not None and pe>0 and meta['result']=='FAIL' and (v/'counterexample.native.txt').stat().st_size>0,it,'Missing violation evidence')
                        check((v/'counterexample.parsed.json').is_file(),it,'Missing parsed counterexample')
                        prob=read(v/'repair-problem.json'); synth=read(v/'synthesis.json'); nxt=hist[i+1]['candidate']
                        check(prob['blocked_candidates']==[x['candidate'] for x in hist[:i+1]],it,'Repair problem blockers mismatch')
                        check(prob['objective']==s['objective'],it,'Repair problem objective mismatch')
                        check(synth['status']=='SAT' and synth['candidate']==histrow['proposed_next_candidate']==nxt,it,'Synthesis does not match next candidate')
                        check(synth['metrics']['check_calls']==met['z3']['check_calls'],it,'Z3 query count mismatch')
                        if e and e['engine']=='vault': check((v/'reasoning.json').is_file(),it,'Missing reasoning artifact')
                    stages=read(v/'subprocesses.json'); stage_names=[x['stage'] for x in stages]
                    check(stage_names==(['spin','gcc','pan_search']+(['pan_replay'] if expected_status=='VIOLATION' else [])) and all(x['success'] for x in stages),it,'Unexpected verifier subprocess sequence/status')
                    snap=v/'input_yamls'; repair=snap/'repair_spec.yaml'
                    check(sha(repair)==vr['repair_spec']['sha256']==sha(a.inputs/'common/repair_spec.yaml'),it,'Repair spec hash mismatch')
                    for name in INPUTS:
                        f=snap/f'{name}.yaml'; digest_file=sha(f)
                        check(digest_file==vr['inputs'][name]['sha256'],it,f'Input hash mismatch: {name}')
                        original=(a.inputs/'common'/('three_node_cluster.yaml' if name=='cluster' else 'events.yaml') if name in ('cluster','events') else a.inputs/case/f'{name}.yaml')
                        if i==0: check(digest_file==sha(original),it,f'Initial input differs from package: {name}')
                        else:
                            mat=read(it/'inputs/materialization.json'); prev=d/f'iteration-{i-1:03d}'/'verification/input_yamls'/f'{name}.yaml'
                            check(mat['candidate']==cand and mat['source_iteration']==i-1 and mat['next_iteration']==i,it,'Materialization identity/candidate mismatch')
                            check(mat['inputs'][name]['source_sha256']==sha(prev) and mat['inputs'][name]['output_sha256']==sha(it/'inputs'/f'{name}.yaml')==digest_file,it,f'Materialization hash mismatch: {name}')
                            if name!='deployment': check(digest_file==sha(prev),it,f'Noneditable input changed: {name}')
                    rows.append({'campaign':str(d),'case':case,'iteration':i,'h':h,'z':z,'observed':result['status'],'reference':r['observed'],'model_hash':digest,'pan_errors':pe,'status':'MATCH' if len(errors)==before else 'DIFFERENCE'})
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    check(False,it,str(exc)); rows.append({'campaign':str(d),'case':case,'iteration':i,'status':'ERROR'})
            if len(stage_records)==len(hist):
                for key,stage in [('verification_wall_time_s','verification_and_artifacts'),('reasoning_wall_time_s','reasoning'),('synthesis_wall_time_s','synthesis')]:
                    check(abs(sum(m['timings_s'].get(stage,0) for m in stage_records)-metrics[key])<=1e-7,d,f'Iteration timing sum differs: {key}')
                for key in ('constraints_generated','constraints_accepted'):
                    check(sum(m.get('reasoning',{}).get(key,0) for m in stage_records)==metrics[key],d,f'Iteration constraint sum differs: {key}')
                check(sum(m['z3']['check_calls'] for m in stage_records)==metrics['z3_check_count'],d,'Iteration Z3 count differs')
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            check(False,d,str(exc))
    output.mkdir(parents=True,exist_ok=True)
    for filename,records,fields in [('iterations.csv',rows,['campaign','case','iteration','h','z','observed','reference','model_hash','pan_errors','status']),('issues.csv',errors,['unit','issue'])]:
        with (output/filename).open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(records)
    summary={'rounds': [r.name for r in rounds] if not a.campaign else [], 'pending_rounds': [r.name for r in pending] if not a.campaign else [], 'campaigns':len(jobs),'iterations':len(rows),'iteration_status':dict(Counter(r['status'] for r in rows)),'checks':dict(checks),'issues':len(errors)}
    (output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2));print('Reports:',output)
    return int(bool(errors))

if __name__=='__main__': sys.exit(main())
