#!/usr/bin/env python3
"""Read-only audit and extraction of completed online Beek runs (standard library)."""
import argparse, csv, json, hashlib, re, sys, copy, statistics
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

CASES = ['C3'] + [f'C3_B{k}' for k in range(2,7)]
NODES = ['kind-worker','kind-worker2','kind-worker3']
REV = 'beek.local/revision'

def read(p): return json.loads(p.read_text())
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def model_sha(p): return hashlib.sha256(json.dumps(read(p),sort_keys=True,separators=(',',':')).encode()).hexdigest()
def ts(v): return datetime.fromisoformat(v.replace('Z','+00:00'))
def jsonl(p): return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
def pair(c): return (c['hostname_skew'],c['zone_skew'])
def skews(d): return {c['topologyKey']:c['maxSkew'] for c in d['spec']['template']['spec']['topologySpreadConstraints']}
def ready(p): return any(c.get('type')=='Ready' and c.get('status')=='True' for c in p.get('status',{}).get('conditions',[]))
def snapshot(r,name): return {k:read(r/'runtime'/name/f'{k}.json') for k in ('deployment','hpa','pods','events','nodes')}
def state(s,target,cand,rev):
    d,h,p=(s.get(k) for k in ('deployment','hpa','pods'))
    counts=dict.fromkeys(NODES,0)
    if not d or not h or not p: return False,False,counts
    pods=p['items']; ds=d['status']; hs=h['spec']; template=d['spec']['template']
    for pod in pods:
        n=pod['spec'].get('nodeName')
        if n in counts and not pod['metadata'].get('deletionTimestamp'): counts[n]+=1
    ok=(skews(d)=={'node':cand[0],'zone':cand[1]} and ds.get('observedGeneration',0)>=d['metadata']['generation'] and d['spec'].get('replicas')==target and all(ds.get(k,0)==target for k in ('updatedReplicas','readyReplicas','availableReplicas')) and hs.get('minReplicas')==hs.get('maxReplicas')==h['status'].get('desiredReplicas')==target and len(pods)==target and all(ready(x) and x['spec'].get('nodeName') in NODES and not x['metadata'].get('deletionTimestamp') for x in pods))
    if rev is not None:
        ok=ok and template['metadata']['labels'].get(REV)==rev and all(c['labelSelector']['matchLabels'].get(REV)==rev for c in template['spec']['topologySpreadConstraints']) and all(x['metadata']['labels'].get(REV)==rev for x in pods)
    return ok,max(counts.values())-min(counts.values())<=1,counts

def patch_apply(d,ops):
    obj=copy.deepcopy(d)
    for op in ops:
        parts=[x.replace('~1','/').replace('~0','~') for x in op['path'].split('/')[1:]]; parent=obj
        for p in parts[:-1]: parent=parent[int(p)] if isinstance(parent,list) else parent[p]
        k=int(parts[-1]) if isinstance(parent,list) else parts[-1]
        if op['op']=='test':
            if parent[k]!=op['value']: raise ValueError('patch test failed: '+op['path'])
        elif op['op'] in ('replace','add'): parent[k]=op['value']
        else: raise ValueError('unsupported patch operation')
    return obj

def writecsv(p,rows,fields=None):
    fields=fields or list(dict.fromkeys(k for r in rows for k in r)) or ['run_id']
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fields); w.writeheader();w.writerows({k:json.dumps(v,sort_keys=True) if isinstance(v,(list,dict)) else v for k,v in r.items()} for r in rows)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('runs',type=Path);p.add_argument('--formal',type=Path,required=True,help='directory containing exhaustive summary.csv or CSV itself');p.add_argument('--mode',required=True,choices=['pure-rolling','rolling-with-revision']);p.add_argument('--inputs',type=Path,default=Path('beek_c3_family'));p.add_argument('--output',type=Path);a=p.parse_args()
    if not a.runs.is_dir():p.error('Missing runs directory')
    fp=a.formal/'summary.csv' if a.formal.is_dir() else a.formal
    with fp.open() as f: refrows=list(csv.DictReader(f))
    ref={(r['case'],int(r['h']),int(r['z'])):r for r in refrows}
    if len(refrows)!=216 or set(ref)!={(c,h,z) for c in CASES for h in range(1,7) for z in range(1,7)} or any(r['result']!='MATCH' for r in refrows):p.error('Invalid exhaustive reference')
    out=a.output or Path('reports')/(a.runs.name+'-analysis')/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    if any(out.resolve()==r.resolve() or r.resolve() in out.resolve().parents for r in (a.runs,a.inputs,fp.parent)):p.error('Output must be outside inputs')
    out.mkdir(parents=True,exist_ok=False)
    issues=[]; checks=Counter(); rows=[]; iterations=[]; samples=[]; provenance=[]; pending=[]; seen=set()
    def check(ok,r,msg):
        checks['passed' if ok else 'failed']+=1
        if not ok:issues.append({'run_id':r.name,'severity':'ERROR','issue':msg})
    def note(r,msg):issues.append({'run_id':r.name,'severity':'NOTE','issue':msg})
    for folder in sorted(a.runs.iterdir()):
        if not folder.is_dir() or folder.name=='old':continue
        case='C3' if folder.name=='c3_pure' else folder.name
        if case not in CASES:p.error('Unexpected case folder: '+str(folder))
        for r in sorted(folder.iterdir()):
            if not r.is_dir():continue
            if not (r/'summary.json').is_file():pending.append(str(r));continue
            try:
                s=read(r/'summary.json');f=read(r/'formal-result.json');m=read(r/'inputs-manifest.json');c=pair(s['verified_candidate']);target=6 if case=='C3' else 3*int(case[-1]);rev=r.name if a.mode=='rolling-with-revision' else None
                check(r.name not in seen and s['run_id']==r.name and f['case']==case,r,'run identity');seen.add(r.name)
                check(case!='C3' or rev is None,r,'C3 not revision-scoped')
                for n,record in m['formal_inputs'].items():
                    file=r/'inputs'/f'{n}.yaml';original=a.inputs/('common' if n in ('cluster','events') else case)/('three_node_cluster.yaml' if n=='cluster' else f'{n}.yaml')
                    check(sha(file)==record['sha256']==sha(original),r,'formal input '+n)
                check(sha(r/'inputs/repair_spec.yaml')==m['repair_spec']['sha256']==sha(a.inputs/'common/repair_spec.yaml'),r,'repair spec hash')
                check(sha(r/'initial-deployment.yaml')==m['runtime_deployment']['sha256'],r,'runtime deployment hash')
                if 'historical_runtime_template' in m:check(sha(r/'inputs/historical-runtime-template.yaml')==m['historical_runtime_template']['sha256'],r,'runtime template hash')
                campaign=r/'formal-campaigns'/case/'online'; cs=read(campaign/'campaign-summary.json');hist=f['history']
                check(cs==f,r,'formal-result differs from campaign summary')
                check(f['status']==s['formal_status']=='PASS' and pair(f['verified_candidate'])==c and f['objective']=='min_changes_then_distance',r,'formal status/candidate/objective')
                check(len(hist)==f['total_verifications']==len(list(campaign.glob('iteration-*'))) and pair(hist[0]['candidate'])==(1,1) and pair(hist[-1]['candidate'])==c,r,'formal history coverage')
                check(f['metrics']==s['formal_metrics'],r,'formal aggregate metrics')
                for i,histrow in enumerate(hist):
                    h,z=pair(histrow['candidate']); rr=ref[case,h,z];v=campaign/f'iteration-{i:03d}'/'verification'; vr=read(v/'verification-result.json')['verification'];meta=read(v/'verification.json');digest=model_sha(v/'model.json');expected='PASS' if rr['observed']=='PASS' else 'VIOLATION';intent={'S':'pod_always_schedulable','B':'pod_balance_across_node'}.get(rr['observed']);pan=(v/'processes/03_pan_search.stdout.txt').read_text();errors=re.findall(r'\berrors\s*:\s*(\d+)',pan,re.I)
                    ok=digest==rr['model_sha256']==vr['model_sha256']==meta['model_sha256'] and vr['status']==histrow['verification_status']==expected and vr['violated_intents']==histrow['violated_intents']==([intent] if intent else []) and bool(errors) and int(errors[-1])==int(rr['pan_errors'])==vr['pan_errors']
                    check(ok,r,f'formal iteration {i} reference correspondence');check((i==len(hist)-1)==(expected=='PASS'),r,f'formal iteration {i} termination')
                    if intent:
                        check((v/'counterexample.native.txt').stat().st_size>0,r,f'formal iteration {i} counterexample');check(pair(histrow['proposed_next_candidate'])==pair(hist[i+1]['candidate'])==pair(read(v/'synthesis.json')['candidate']),r,f'formal iteration {i} synthesis chain')
                    else:check(not re.search(r'search not completed|search (?:was )?truncated|out of memory|max search depth too small|VECTORSZ too small',pan,re.I),r,'formal PASS completed')
                    iterations.append({'run_id':r.name,'case':case,'iteration':i,'h':h,'z':z,'reference':rr['observed'],'model_sha256':digest,'match':ok})
                fault=s.get('fault') or s['observed_fault'];faultsnap=snapshot(r,'fault-confirmed');pre=snapshot(r,'immediately-before-beek-patch');after=snapshot(r,'after-patch-accepted');final=snapshot(r,'recovery-final')
                d=faultsnap['deployment'];uid=d['metadata']['uid'];ph=faultsnap['hpa'];pods=faultsnap['pods']['items'];bad=[x for x in pods if x['metadata']['uid']==fault['uid']]
                check(d['spec']['replicas']==ph['status']['desiredReplicas']==target and ph['spec']['minReplicas']==target-1 and ph['spec']['maxReplicas']==target,r,'fault HPA scale-up demand')
                check(len(pods)==target and len(bad)==1 and bad[0]['status']['phase']=='Pending' and not bad[0]['spec'].get('nodeName') and sum(ready(x) and bool(x['spec'].get('nodeName')) for x in pods)==target-1,r,'fault Pending pod and ready peers')
                ev=[e for e in faultsnap['events']['items'] if e['metadata']['uid']==fault['event_uid'] and e.get('involvedObject',{}).get('uid')==fault['uid'] and e.get('reason')=='FailedScheduling' and 'topology spread' in e.get('message','')]
                check(bool(ev),r,'fault UID-linked FailedScheduling event')
                check(all(x['deployment']['metadata']['uid']==uid for x in (pre,after,final)),r,'deployment UID preserved')
                check(all(x['hpa']['spec']['minReplicas']==x['hpa']['spec']['maxReplicas']==x['hpa']['status']['desiredReplicas']==target for x in (pre,after,final)),r,'HPA hold preserves demand')
                pr=read(r/'beek-applied-patch.json');ops=s['patch'];check(pr['patch']==ops and pair(pr['candidate'])==c,r,'patch artifact correspondence')
                expected=patch_apply(pre['deployment'],ops);check(expected['spec']['template']==after['deployment']['spec']['template']==final['deployment']['spec']['template'],r,'patch template matches observed deployment')
                repair=pr.get('repair_only_ops',ops);act=pr.get('actuation_ops_not_verified_by_kivi',[]);check(ops==repair+act,r,'patch separation')
                replacements=[o for o in repair if o['op']!='test'];check(len(replacements)==sum(v!=1 for v in c) and all(o['op']=='replace' and re.fullmatch(r'/spec/template/spec/topologySpreadConstraints/\d+/maxSkew',o['path']) for o in replacements),r,'formal patch modifies only skews')
                if rev:
                    adds=[o for o in act if o['op']!='test'];check(len(adds)==3 and all(o['op']=='add' and o['path'].endswith('/beek.local~1revision') and o['value']==rev for o in adds),r,'revision-only actuation')
                else:check(not act,r,'direct rollout contains no revision operations')
                ok,bal,counts=state(final,target,c,rev);verdict=s['verdict'];record_sched=verdict in ('RECOVERED','SCHEDULABILITY_RECOVERED_BALANCE_NOT_CONFIRMED');record_both=verdict=='RECOVERED' and case!='C3'
                check(not record_sched or ok,r,'recorded recovery supported by final snapshot');check(not record_both or bal,r,'recorded balance supported by final snapshot')
                if case!='C3':check(counts==s['recovery_checks']['node_counts'] and bal==s['recovery_checks']['observed_balance_within_one'],r,'final placement agrees with summary')
                timeline=jsonl(r/'timeline.jsonl');steps={e['step']:ts(e['utc']) for e in timeline};start=steps['beek_patch_accepted'];end=steps['experiment_finished'];check(steps['fault_confirmed']<start<=end,r,'event order')
                spans=[0.,0.];beg=[None,None];last=None;ns=0
                for sm in jsonl(r/'runtime-samples.jsonl'):
                    t=ts(sm['utc']);check(last is None or t>=last,r,'sample chronological order');last=t
                    if not start<=t<=end:continue
                    aok,ab,ac=state(sm,target,c,rev);flags=[aok,aok and ab];ns+=1
                    for j,flag in enumerate(flags):
                        if flag:
                            if beg[j] is None:beg[j]=t
                            spans[j]=max(spans[j],(t-beg[j]).total_seconds())
                        else:beg[j]=None
                    samples.append({'run_id':r.name,'case':case,'utc':sm['utc'],'seconds_after_patch':(t-start).total_seconds(),'schedulability':aok,'balance':ab if aok else None,'node_counts':ac})
                if ns==0:note(r,'no recorder samples in post-patch observation window')
                if record_sched and spans[0]<30:note(r,'recorder does not independently span 30 s of consecutive successful samples; separate notebook polling not archived')
                if record_both and spans[1]<30:note(r,'recorder does not independently span 30 s of consecutive balanced successful samples')
                rows.append({'run_id':r.name,'case':case,'mode':a.mode,'verdict':verdict,'formal_status':f['status'],'formal_calls':len(hist),'candidate':list(c),'formal_time_s':f['metrics']['total_wall_time_s'],'verification_time_s':f['metrics']['verification_wall_time_s'],'reasoning_time_s':f['metrics']['reasoning_wall_time_s'],'synthesis_time_s':f['metrics']['synthesis_wall_time_s'],'constraints_accepted':f['metrics']['constraints_accepted'],'target_replicas':target,'final_counts':counts,'final_skew':max(counts.values())-min(counts.values()),'final_schedulability':ok,'final_balance':bal if case!='C3' else None,'recorded_schedulability_recovery':record_sched,'recorded_balance_recovery':record_both if case!='C3' else None,'post_patch_samples':ns,'sampled_sched_span_s':round(spans[0],3),'sampled_both_span_s':round(spans[1],3) if case!='C3' else None,'fault_to_patch_s':(start-steps['fault_confirmed']).total_seconds(),'patch_to_rollout_s':(steps['rollout_completed']-start).total_seconds() if 'rollout_completed' in steps else None,'patch_to_summary_s':(end-start).total_seconds()})
                for name in ('summary.json','formal-result.json','inputs-manifest.json','timeline.jsonl','runtime-samples.jsonl'):provenance.append({'run_id':r.name,'file':str(r/name),'sha256':sha(r/name)})
            except (OSError,ValueError,KeyError,IndexError,TypeError) as e:check(False,r,f'{type(e).__name__}: {e}')
    groups=defaultdict(list)
    for r in rows:groups[r['case']].append(r)
    agg=[{'case':c,'runs':len(g),'formal_pass':sum(x['formal_status']=='PASS' for x in g),'formal_calls':sum(x['formal_calls'] for x in g),'recorded_sched_recovery':sum(x['recorded_schedulability_recovery'] for x in g),'recorded_balance_recovery':sum(bool(x['recorded_balance_recovery']) for x in g) if c!='C3' else None,'mean_formal_s':statistics.mean(x['formal_time_s'] for x in g),'mean_patch_to_summary_s':statistics.mean(x['patch_to_summary_s'] for x in g),'final_skews':[x['final_skew'] for x in g]} for c,g in sorted(groups.items())]
    for name,data in [('runs.csv',rows),('formal_iterations.csv',iterations),('runtime_samples.csv',samples),('by_case.csv',agg),('source_hashes.csv',provenance)]:writecsv(out/name,data)
    writecsv(out/'issues.csv',issues,['run_id','severity','issue'])
    summary={'mode':a.mode,'runs':len(rows),'discovered_completed':len(seen),'pending':pending,'formal_iterations':len(iterations),'formal_matches':sum(x['match'] for x in iterations),'verdicts':dict(Counter(r['verdict'] for r in rows)),'checks':dict(checks),'errors':sum(x['severity']=='ERROR' for x in issues),'notes':sum(x['severity']=='NOTE' for x in issues),'formal_reference_sha256':sha(fp),'by_case':agg}
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    report=['# Online repair analysis','',f'Mode: {a.mode}',f'Completed runs: {len(rows)}; pending directories: {len(pending)}.',f'Formal matches: {summary["formal_matches"]}/{len(iterations)}.',f'Errors: {summary["errors"]}; evidence notes: {summary["notes"]}.','','| Case | Runs | Formal calls | Recorded schedulability recovery | Recorded balance recovery | Final node skews |','|---|---:|---:|---:|---:|---|']
    for g in agg: report.append(f'| {g["case"]} | {g["runs"]} | {g["formal_calls"]} | {g["recorded_sched_recovery"]} | {g["recorded_balance_recovery"] if g["recorded_balance_recovery"] is not None else "N/A"} | {g["final_skews"]} |')
    report += ['', 'The balance outcome is not applicable to C3. A nonconfirmed balance is an experimental outcome, not an audit error. The recorder samples are asynchronous with the notebook recovery polling. Consecutive successful sample spans provide additional evidence, not proof of continuous stability. See issues.csv for limitations. Revision-scoped actuation and HPA demand control are not formally synthesized repairs.', '']
    (out/'REPORT.md').write_text('\n'.join(report))
    print(json.dumps(summary,indent=2));print('Reports:',out)
    return 1 if summary['errors'] or not rows else 0
if __name__=='__main__':sys.exit(main())
