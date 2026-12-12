"""Regenerate the nine numbered tables in Chapters 6 and 7 from historical evidence."""
from common import (CASES, TREATMENTS, load_formal, load_campaigns, load_iterations,
                    load_kind, load_online, timing, cost, pair, require, table)
import json


def main():
    f = load_formal()
    c = load_campaigns()
    m = load_iterations(c)
    k = load_kind()
    o = load_online()

    # 6.1: observed verdicts, not the rule's predicted verdicts.
    rows = []
    for case in CASES + ['Total']:
        g = f if case == 'Total' else f[f.case == case]
        rows.append([case, *(int(g.observed.eq(v).sum()) for v in ['PASS','S','B']),
                     f'{int(g.observed.eq(g.expected).sum())}/{len(g)}'])
    table('table_6_1', ['Case','PASS','S','B','Agreement with prediction'], rows)

    # 6.2: fixed lengths are shown as integers, variable lengths as mean (min--max).
    rows = []
    for case in CASES:
        row = [case]
        for t in TREATMENTS:
            n = c.loc[(c.case == case)&(c.treatment == t),'total_verifications']
            row.append(str(n.min()) if n.min() == n.max() else f'{n.mean():.1f} ({n.min()}–{n.max()})')
        rows.append(row)
    totals = c.groupby('treatment').total_verifications.sum()
    rows.append(['Total', *(int(totals[t]) for t in TREATMENTS)])
    table('table_6_2', ['Case', *TREATMENTS], rows)

    # 6.3: independently determine minimum cost from formal PASS assignments.
    rows = []
    for case in CASES:
        passing = set(zip(f.loc[(f.case == case)&(f.observed == 'PASS'),'h'], f.loc[(f.case == case)&(f.observed == 'PASS'),'z']))
        best = min(cost(h,z) for h,z in passing)
        repairs = sorted((h,z) for h,z in passing if cost(h,z) == best)
        row = [case, ', '.join(pair(h,z) for h,z in repairs), pair(*best)]
        for t in TREATMENTS:
            g = c[(c.case == case)&(c.treatment == t)]
            observed = list(zip(g.verified_h,g.verified_z))
            require(all(p in passing for p in observed), f'Invalid accepted repair: {case}/{t}')
            flags = [p in repairs for p in observed]
            require(flags == g.globally_minimal.tolist(), f'Minimality mismatch: {case}/{t}')
            row.append(sum(flags))
        rows.append(row)
    rows.append(['Total','','',*(sum(r[i] for r in rows) for i in range(3,7))])
    table('table_6_3', ['Case','Minimum-cost repairs','Cost',*TREATMENTS], rows)

    # 6.4: differences of treatment means, not paired rounds.
    rows = []
    for factor, other, a,b in [('Vault','without objective','T00','T10'),('Vault','with objective','T01','T11'),('Objective','without Vault','T00','T01'),('Objective','with Vault','T10','T11')]:
        mean_saved = c.loc[c.treatment == a,'total_verifications'].mean() - c.loc[c.treatment == b,'total_verifications'].mean()
        rows.append([factor,other,f'{totals[a]}→{totals[b]}',f'{mean_saved:.2f}'])
    table('table_6_4', ['Factor added','Other factor','Total verifications','Mean saved per campaign'],rows)

    # 6.5: sum incremental exclusions within each campaign, cross-check the campaign export.
    pruning = m.groupby('campaign_id').additional_candidates_eliminated.sum()
    rows = []
    for case in CASES:
        row = [case]
        for t in ['T10','T11']:
            g = c[(c.case == case)&(c.treatment == t)]
            require(g.additional_candidates_eliminated.notna().all(), 'Missing pruning measurement')
            values = pruning.reindex(g.campaign_id).to_numpy()
            require((values == g.additional_candidates_eliminated.to_numpy()).all(), 'Pruning totals differ')
            row.append(' or '.join(str(int(v)) for v in sorted(set(values))))
        rows.append(row)
    table('table_6_5',['Case','T10','T11'],rows)

    # 6.6: sample standard deviation, rounded only at presentation.
    rows = []
    for t in TREATMENTS:
        n = c.loc[c.treatment == t,'total_wall_time_s']
        rows.append([t,f'{n.mean():.2f}',f'{n.std(ddof=1):.2f}',f'{n.median():.2f}',f'{n.min():.2f}–{n.max():.2f}',f'{n.sum():.1f}'])
    table('table_6_6',['Treatment','Mean','SD','Median','Range','Total'],rows)

    # 6.7: child stages of verification must not be added twice to the total.
    t = timing(c,m)
    stages = [('Verification and records','verification'),('  Compilation of pan (GCC)','gcc'),('  Generation of pan (SPIN)','spin'),('  Search of pan','pan_search'),('  Replay of the counterexample','pan_replay'),('  Saving of records (residual)','verification_residual'),('Reconstruction of the model','reconstruction'),('Materialization','materialization'),('Synthesis (Z3)','synthesis'),('Reasoning (Vault)','reasoning'),('Other steps','other'),('Total','total')]
    table('table_6_7',['Step','Time (s)','Share (%)'], [[label,f'{t[key]:.2f}',f'{100*t[key]/t["total"]:.{3 if key == "reasoning" else 2}f}'] for label,key in stages])

    # 7.1: the exact three historical assignments selected in the manuscript.
    selected = []
    for h,z in [(1,1),(1,6),(2,6)]:
        g = k[(k.case == 'C3_B6')&(k.h == h)&(k.z == z)]
        require(len(g)==1,'Missing selected Kind run')
        selected.append(g.iloc[0])
    table('table_7_1',['',*(pair(r.h,r.z) for r in selected)], [
        ['Replicas requested by the HPA',*(f'{r.initial_hpa_desired}→{r.final_hpa_desired}' for r in selected)],
        ['Final Pod counts',*('('+','.join(map(str,json.loads(r.final_node_distribution)))+')' for r in selected)],
        ['Ready / requested',*(f'{r.final_ready}/{r.final_deployment_replicas}' for r in selected)],
        ['Outcome',*(r.runtime_class for r in selected)]])

    # 7.2: C3 excluded (no balance intent), report historical endpoint recovery flags.
    rows = []
    for case in CASES[1:]:
        g = o[o.case == case]
        repairs = set(zip(g.synthesized_h,g.synthesized_z))
        require(len(repairs)==1, f'Different repairs: {case}')
        rows.append([case,pair(*next(iter(repairs))),*(f'{int(g.loc[g.strategy==s,"recovery_recomputed"].sum())}/{len(g[g.strategy==s])}' for s in ['direct','scoped'])])
    g = o[o.case != 'C3']
    rows.append(['Total','',*(f'{int(g.loc[g.strategy==s,"recovery_recomputed"].sum())}/{len(g[g.strategy==s])}' for s in ['direct','scoped'])])
    table('table_7_2',['Case','Repair','Direct','Revision-scoped'],rows)


if __name__ == '__main__':
    main()
