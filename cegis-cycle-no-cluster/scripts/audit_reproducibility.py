import pandas as pd, json, math, statistics, hashlib, sys
from itertools import product
from pathlib import Path
p=Path(sys.argv[1] if len(sys.argv)>1 else '.').expanduser().resolve()
c=pd.read_csv(p/'cegis_campaigns.csv'); i=pd.read_csv(p/'cegis_iteration_metrics.csv'); h=pd.read_csv(p/'cegis_candidate_history.csv'); f=pd.read_csv(p/'formal_audit.csv'); k=pd.read_csv(p/'cegis_constraints.csv'); x=pd.read_csv(p/'cegis_paired_contrasts.csv'); files=pd.read_csv(p/'source_hashes.csv')
notes=[]; err=[]
def check(b,name): (notes if b else err).append(name)
CASES = ("C3", *(f"C3_B{k}" for k in range(2,7)))
TREATMENTS = ("T00", "T10", "T01", "T11")
selection = p / "round_selection.json"
rounds = json.loads(selection.read_text())["rounds"] if selection.is_file() else sorted(c["round"].unique())
n = 24 * len(rounds)
expected = set(product(rounds, CASES, TREATMENTS))
actual = set(c[["round", "case", "treatment"]].itertuples(index=False, name=None))
check(bool(rounds) and len(rounds)==len(set(rounds)), 'nonempty unique rounds')
check(len(c)==n, f'{n} campaign rows')
check(c.campaign_id.is_unique, f'{n} unique campaign IDs')
check(actual==expected and c.groupby(['round','case','treatment']).size().eq(1).all(), f'all {n} cells exactly once')
check(c.status.eq('PASS').all(),'campaigns PASS')
check(c.reference_valid.eq(True).all(),'all final candidates valid in reference')
check(c.campaign_summary_found.eq(True).all(),'every campaign summary found in local original run')
check(len(h)==int(c.total_verifications.sum()),'candidate history row count equal total calls')
check(len(i)==int(c.total_verifications.sum()),'metric row count equal total calls')
check(len(h)==len(i),'history and metrics matching count')
expected_counts = c.set_index('campaign_id').total_verifications.sort_index()
check(h.groupby('campaign_id').size().sort_index().equals(expected_counts), 'history counts equal per-campaign calls')
check(i.groupby('campaign_id').size().sort_index().equals(expected_counts), 'metric counts equal per-campaign calls')
check(h.drop_duplicates(['campaign_id','iteration']).shape[0]==len(h),'unique campaign iteration history')
check(i.drop_duplicates(['campaign_id','iteration']).shape[0]==len(i),'unique campaign iteration metrics')
check(h.verification_status.value_counts().to_dict().get('PASS',0)==n,'one PASS per campaign')
rejected = int(c.total_verifications.sum()) - n
check(h.verification_status.value_counts().to_dict().get('VIOLATION',0)==rejected,f'{rejected} rejected candidates (derived)')
check(h.verification_status.isin(['PASS','VIOLATION']).all(),'known history statuses')
check(i['warnings'].fillna('[]').eq('[]').all(),'iteration warnings empty')
check(i.search_space_status.dropna().eq('EXACT').all(),'exact counted search spaces')
check(len(f)==216,'216 formal rows')
check(f.result.eq('MATCH').all(),'all formal MATCH')
check(f.model_sha256.nunique()==216,'all 216 model hashes distinct')
check(f.per_case_consistent.eq(True).all(),'216 per-case result consistency flags')
check(f.pan_search_found.eq(True).all(),'216 pan outputs observed flags')
check(f.query('observed=="PASS"').pan_search_completed.eq(True).all(),'50 pass completed')
check(f.query('observed!="PASS"').pan_search_completed.eq(False).all(),'166 fails stop')
check(f.query('observed=="PASS"').pan_reported_errors.eq(0).all(),'50 pass pan 0')
check(f.query('observed!="PASS"').pan_reported_errors.gt(0).all(),'166 fails positive errors')
check(len(x)==n,f'{n} contrasts (4 x {6*len(rounds)})')
contrast_names = ('Rule effect without optimization','Rule effect with optimization','Optimization effect without rules','Optimization effect with rules')
check(set(x[['round','case','contrast']].itertuples(index=False,name=None)) == set(product(rounds,CASES,contrast_names)) and not x.duplicated(['round','case','contrast']).any(), 'all contrast cells exactly once')
if err:
    print('CHECKS:',len(notes),'passed',len(err),'errors'); print('ERRORS:',err)
    (p/'derived_audit.json').write_text(json.dumps({'rounds':rounds,'checks_passed':notes,'errors':err},indent=2)+'\n')
    sys.exit(1)
# Campaign candidate matching
vkey=['campaign_id','iteration'];hc=h.copy();hc['candidate_obj']=hc.candidate.map(json.loads);hc['next_obj']=hc.proposed_next_candidate.apply(lambda y:None if pd.isna(y) else json.loads(y));
for cid, g in hc.groupby('campaign_id'):
    g=g.sort_values('iteration');c0=g.iloc[0]
    if c0.candidate_obj !={'hostname_skew':1,'zone_skew':1}: err.append(f'initial candidate {cid}')
    if g.iloc[-1].verification_status!='PASS':err.append(f'final status {cid}')
    for a,b in zip(g.iloc[:-1].itertuples(), g.iloc[1:].itertuples()):
        if a.next_obj!=b.candidate_obj:err.append(f'next mismatch {cid} {a.iteration}')
    if g.iloc[-1].next_obj is not None:err.append(f'final proposes next {cid}')
    target=c.loc[c.campaign_id==cid].iloc[0]
    if target.verified_h !=g.iloc[-1].candidate_obj['hostname_skew'] or target.verified_z !=g.iloc[-1].candidate_obj['zone_skew']:err.append(f'final match {cid}')
check(not err,'no cross-field errors')
# Expected formal map independent from expected field
for r in f.itertuples():
    k0=2 if r.case=='C3' else int(r.case.split('B')[-1]); verdict=('S' if r.h==1 and r.z==1 else 'PASS') if r.case=='C3' else ('B' if r.h>=2 else ('S' if r.z<k0 else 'PASS'))
    if verdict!=r.observed or verdict!=r.oracle_formula_verdict:err.append(f'bad oracle {r.case} {r.h} {r.z}')
# independent cost check
minimal={}
for case, g in f[f.observed=='PASS'].groupby('case'):
    pairs=[(int(r.h),int(r.z)) for r in g.itertuples()]; cost=lambda a:(int(a[0]!=1)+int(a[1]!=1),abs(a[0]-1)+abs(a[1]-1));mc=min(cost(a) for a in pairs)
    minimal[case]={'minimum_cost':list(mc),'pairs':[list(a) for a in pairs if cost(a)==mc]}
for r in c.itertuples():
    calc=(int(r.verified_h!=1)+int(r.verified_z!=1),abs(r.verified_h-1)+abs(r.verified_z-1))
    if (r.cost_changes,r.cost_distance)!=calc or r.globally_minimal!=(list(calc)==minimal[r.case]['minimum_cost']):err.append(f'min cost calculation {r.campaign_id}')
# summaries and variation
C={}
for treat,g in c.groupby('treatment'):
    C[treat]={'n':len(g),'calls':int(g.total_verifications.sum()),'calls_mean':g.total_verifications.mean(),'calls_sd':g.total_verifications.std(),'time_sum_s':g.total_wall_time_s.sum(),'time_mean_s':g.total_wall_time_s.mean(),'time_sd_s':g.total_wall_time_s.std(),'median_time_s':g.total_wall_time_s.median(),'verification_time_sum_s':g.verification_wall_time_s.sum(),'reasoning_time_sum_s':g.reasoning_wall_time_s.sum(),'synthesis_time_sum_s':g.synthesis_wall_time_s.sum(),'minimal':int(g.globally_minimal.sum()),'constraints_accepted':int(g.constraints_accepted.sum()),'z3_checks':int(g.z3_check_count.sum())}
# descriptive row vs sums
pairs={}
for label,g in x.groupby('contrast'):
    d=g.verifications_saved_left_minus_right; t=g.time_saved_s_left_minus_right
    pairs[label]={'count':len(g),'saved_mean':d.mean(),'saved_median':d.median(),'saved_min':int(d.min()),'saved_max':int(d.max()),'pos':int((d>0).sum()),'zero':int((d==0).sum()),'neg':int((d<0).sum()),'time_mean_saved_s':t.mean(),'time_median_saved_s':t.median(),'time_positive':int((t>0).sum()),'time_negative':int((t<0).sum())}
# verifier share weighted
for name,row in C.items(): row['verification_share_aggregate']=row['verification_time_sum_s']/row['time_sum_s']
# Exact differences pairing row level
piv=c.pivot_table(index=['round','case'],columns='treatment',values=['total_verifications','total_wall_time_s'],aggfunc='first')
for rr in x.itertuples():
    if rr.verifications_saved_left_minus_right!=piv.loc[(rr.round,rr.case),('total_verifications',rr.left)]-piv.loc[(rr.round,rr.case),('total_verifications',rr.right)]:err.append('contrast calls discrepancy')
# rule execution evidence
print('CHECKS:',len(notes),'passed',len(err),'errors');print('ERRORS:',err[:20]);print('RUNDOWN',json.dumps(C,indent=2));print('PAIRED',json.dumps(pairs,indent=2));print('MINIMAL',json.dumps(minimal,indent=2));print('VERDICT',f.observed.value_counts().to_dict());print('HIST',h.verification_status.value_counts().to_dict());print('RULE IDS',k.constraint_id.value_counts().to_dict());print('CONSTRAINTS generated per treatment',c.groupby('treatment')[['constraints_generated','constraints_accepted']].sum().to_dict('index'));print('ITER SPACE',i.search_space_status.value_counts(dropna=False).to_dict());print('STAGE RATIOS',c.groupby('treatment')[['total_wall_time_s','verification_wall_time_s','synthesis_wall_time_s','reasoning_wall_time_s']].sum().round(5).to_string()); print('SOURCE HASHES',len(files),files.source_file.nunique());print('PRIMARY ID',c.iloc[0].campaign_id);print('CONSTRAINTS DEDUP unique id campaign',k.drop_duplicates(['campaign_id','constraint_id']).shape[0]);
(p/'derived_audit.json').write_text(json.dumps({'rounds':rounds,'checks_passed':notes,'errors':err,'by_treatment':C,'paired':pairs,'minimal':minimal,'observed_verdicts':f.observed.value_counts().to_dict(),'history_status':h.verification_status.value_counts().to_dict(),'source_hashes_rows':len(files)},indent=2,ensure_ascii=False))

sys.exit(int(bool(err)))
