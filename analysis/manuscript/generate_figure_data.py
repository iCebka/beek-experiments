"""Export measured data behind the five result figures (and Appendix A)."""
import json
import pandas as pd
from common import (EXTRACTED, HERE, CASES, TREATMENTS, KEY, ITER_KEY, DOMAIN,
                    load_formal, load_campaigns, load_iterations, load_online,
                    read, require, timing, nodes, save)


def satisfies(expr, hz):
    """Evaluate the recorded C3-family constraint language, not a fitted verdict map."""
    op = expr['op']
    if op in ('or', 'and'):
        values = [satisfies(arg, hz) for arg in expr['args']]
        return any(values) if op == 'or' else all(values)
    value = {'hostname_skew': hz[0], 'zone_skew': hz[1]}[expr['parameter']]
    if op == 'ge':
        return value >= expr['value']
    if op == 'le':
        return value <= expr['value']
    raise ValueError(f'Unexpected learned constraint: {expr}')


def sequence_maps(c, f, m):
    a = read(EXTRACTED / 'cegis_candidate_history.csv')
    q = read(EXTRACTED / 'cegis_constraints.csv')
    require(not a.duplicated(ITER_KEY).any(), 'Duplicate candidate iteration')
    merged = a.merge(m[ITER_KEY+['additional_candidates_eliminated','verification_status']], on=ITER_KEY, validate='one_to_one', suffixes=('', '_metric'))
    require(len(merged) == len(a) == len(m), 'Candidate and metric rows do not reconcile')
    require(merged.verification_status.eq(merged.verification_status_metric).all(), 'Candidate status mismatch')
    require(len(q.merge(a[ITER_KEY],on=ITER_KEY,validate='many_to_one')) == len(q), 'Constraint iteration not found')
    reference = f.set_index(['case','h','z']).observed.to_dict()
    rows = []
    for campaign in c[c['round']=='round-01'].itertuples(index=False):
        g = merged[merged.campaign_id==campaign.campaign_id].sort_values('iteration')
        require(g.iteration.tolist() == list(range(campaign.total_verifications)), 'Incomplete ordered history')
        blocked, excluded, order = set(), {}, {}
        previous = set(DOMAIN)
        for r in g.itertuples(index=False):
            d = json.loads(r.candidate)
            p = (d['hostname_skew'],d['zone_skew'])
            require(p in previous and p not in order, 'Candidate outside remaining domain')
            order[p] = r.iteration+1
            verdict = reference[campaign.case,*p]
            intent = json.loads(r.violated_intents)
            observed = 'PASS' if r.verification_status=='PASS' else {'pod_always_schedulable':'S','pod_balance_across_node':'B'}[intent[0]]
            require(observed == verdict, 'Candidate and exhaustive verdict differ')
            if observed=='PASS':
                require(p==(campaign.verified_h,campaign.verified_z) and r.iteration==len(g)-1, 'Unexpected accepted assignment')
                break
            blocked.add(p)
            # repair-problem exports contain the cumulative learned constraints.
            exprs = q.loc[(q.campaign_id==campaign.campaign_id)&(q.iteration==r.iteration),'expression'].map(json.loads).tolist()
            after = {hz for hz in DOMAIN-blocked if all(satisfies(expr,hz) for expr in exprs)}
            require(after <= previous, 'Learned constraints were lost')
            newly = previous - after - {p}
            require(len(newly)==int(r.additional_candidates_eliminated), 'Recorded exclusion count differs')
            require(all(reference[campaign.case,*hz]!='PASS' for hz in newly), 'Learned constraint excluded valid repair')
            excluded.update({hz:r.iteration for hz in newly})
            previous = after
        for h,z in sorted(DOMAIN):
            rows.append({'case':campaign.case,'treatment':campaign.treatment,'round':campaign.round,'campaign_id':campaign.campaign_id,
                         'h':h,'z':z,'verdict':reference[campaign.case,h,z], 'verification_order':order.get((h,z)),
                         'excluded_by_learning':(h,z) in excluded,'excluded_after_iteration':excluded.get((h,z)),
                         'accepted':(h,z)==(campaign.verified_h,campaign.verified_z)})
    df=pd.DataFrame(rows)
    require(len(df)==24*36, 'Missing first-round map')
    for field in ['verification_order','excluded_after_iteration']:
        df[field]=df[field].astype('Int64')
    return df


def main():
    f=load_formal(); c=load_campaigns(); m=load_iterations(c); o=load_online()
    save('figure_6_1',f[['case','h','z','observed']].rename(columns={'observed':'verdict'}).sort_values(['case','h','z']))
    maps=sequence_maps(c,f,m)
    save('figure_6_2',maps[(maps.case=='C3_B5')&maps.treatment.isin(['T01','T11'])])
    save('appendix_A_1',maps)

    # Figure 6.3: exact original first-round runs, no rounding before aggregation.
    rows=[]
    for treatment in ['T01','T11']:
        g=c[(c.case=='C3_B5')&(c['round']=='round-01')&(c.treatment==treatment)]
        require(len(g)==1,'Missing representative campaign')
        d=timing(g,m[m.campaign_id==g.iloc[0].campaign_id])
        rows.append({'case':'C3_B5','round':'round-01','treatment':treatment,'campaign_id':g.iloc[0].campaign_id,
                     'spin_s':d['spin'],'gcc_s':d['gcc'],'pan_search_s':d['pan_search'],'pan_replay_s':d['pan_replay'],
                     'rest_s':d['total']-sum(d[k] for k in ['spin','gcc','pan_search','pan_replay']),
                     'synthesis_s_in_rest':d['synthesis'],'total_s':d['total'],'gcc_share_percent':100*d['gcc']/d['total']})
    save('figure_6_3',pd.DataFrame(rows))

    # Figure 7.1: collapse only identical observed placements (do not average counts).
    rows=[]
    for case in CASES[1:]:
        for strategy in ['direct','scoped']:
            g=o[(o.case==case)&(o.strategy==strategy)]
            placements={nodes(x) for x in g.final_node_distribution}
            require(len(placements)==1,f'Multiple placements: {case}/{strategy}')
            n=next(iter(placements))
            rows.append({'case':case,'strategy':strategy,'runs':len(g),'node1':n[0],'node2':n[1],'node3':n[2],
                         'skew':max(n)-min(n),'run_ids':';'.join(sorted(g.run_id))})
    save('figure_7_1',pd.DataFrame(rows))

    # Figure 7.2: fixed run selection from the manuscript, not a new selection
    # based on the measured outcome. Keep all samples and mark the displayed window.
    samples=read(HERE/'online_runtime_samples.csv')
    keys=['strategy','case','run_id']
    require(set(map(tuple,samples[keys].drop_duplicates().to_numpy()))==set(map(tuple,o[keys].to_numpy())), 'Sample run IDs do not reconcile')
    require(not samples.duplicated(keys+['sample_index']).any(),'Duplicate runtime sample')
    counts=samples[['node1','node2','node3']]
    require(counts.max(axis=1).sub(counts.min(axis=1)).eq(samples.node_count_skew).all(),'Recorded sample skew differs')
    require(counts.sum(axis=1).eq(samples.assigned_pods).all(),'Recorded assigned Pod count differs')
    picks={'direct':'20261120T012017015219Z-404cef','scoped':'20261119T233210972785Z-26bee4'}
    parts=[]
    for strategy,run_id in picks.items():
        g=samples[(samples.case=='C3_B6')&(samples.strategy==strategy)&(samples.run_id==run_id)].copy()
        require(not g.empty,'Missing manuscript rollout')
        require(g.seconds_after_patch.is_monotonic_increasing,'Unordered samples')
        g['in_plot_window']=g.seconds_after_patch.between(-10,70)
        g['published_source_path']=('cegis-cycle-running-cluster/'+('pure-rolling' if strategy=='direct' else 'rolling-with-revision')+'/results/'+g.case+'/'+g.run_id+'/runtime-samples.jsonl')
        parts.append(g)
    save('figure_7_2',pd.concat(parts,ignore_index=True))
    # Extra prose check in Section 7.2.3, derived from the same retained samples.
    scoped=samples[samples.strategy=='scoped']
    coexists=scoped.replicaset_hashes.gt(1)
    print(f'Scoped runs with coexisting revisions: {scoped.loc[coexists,"run_id"].nunique()}/{scoped.run_id.nunique()}')
    print(f'Scoped runs with coexisting revisions and skew 2: {scoped.loc[coexists & scoped.node_count_skew.eq(2),"run_id"].nunique()}')


if __name__=='__main__':
    main()
