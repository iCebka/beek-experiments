"""Read-only inputs and shared calculations for manuscript exports."""
from pathlib import Path
import json
import math
import pandas as pd

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
ROOT = ANALYSIS.parent
EXTRACTED = ROOT / 'cegis-cycle-no-cluster/reports/results-analysis/20261202T092651390769Z/extracted'
OUT = ANALYSIS / 'generated/manuscript'
CASES = ['C3', *(f'C3_B{k}' for k in range(2, 7))]
TREATMENTS = ['T00', 'T10', 'T01', 'T11']
KEY = ['round', 'case', 'treatment', 'campaign_id']
ITER_KEY = KEY + ['iteration']
DOMAIN = {(h, z) for h in range(1, 7) for z in range(1, 7)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    if not path.is_file():
        raise FileNotFoundError(f'Missing historical analysis input: {path}. See manuscript/README.md.')
    return pd.read_csv(path)


def load_formal():
    f = read(EXTRACTED / 'formal_audit.csv')
    require(len(f) == 216 and not f.duplicated(['case', 'h', 'z']).any(), 'Invalid formal grid')
    require(set(f.case) == set(CASES), 'Unexpected formal cases')
    for case, g in f.groupby('case'):
        require(set(zip(g.h, g.z)) == DOMAIN, f'Incomplete formal grid: {case}')
    require(f.observed.isin(['PASS', 'S', 'B']).all(), 'Inconclusive formal verdict')
    return f


def load_campaigns():
    c = read(EXTRACTED / 'cegis_campaigns.csv')
    require(len(c) == 240 and c.campaign_id.is_unique, 'Invalid campaign count or IDs')
    require(set(c.case) == set(CASES) and set(c.treatment) == set(TREATMENTS), 'Unexpected campaign conditions')
    require(c.groupby(['case', 'treatment']).size().eq(10).all() and len(c.groupby(['case', 'treatment'])) == 24, 'Incomplete factorial design')
    require(not c.duplicated(['round', 'case', 'treatment']).any(), 'Duplicate campaign condition in round')
    require(c.status.eq('PASS').all(), 'Not all campaigns returned PASS')
    return c


def load_iterations(c):
    m = read(EXTRACTED / 'cegis_iteration_metrics.csv')
    require(not m.duplicated(ITER_KEY).any(), 'Duplicate iteration metrics')
    counts = m.groupby('campaign_id').size()
    expected = c.set_index('campaign_id').total_verifications
    require(set(counts.index) == set(expected.index) and counts.eq(expected.reindex(counts.index)).all(), 'Iteration counts do not reconcile')
    joined = m.merge(c[KEY], on=KEY, validate='many_to_one')
    require(len(joined) == len(m), 'Iteration identity mismatch')
    times = m.groupby('campaign_id').verification_and_artifacts_s.sum()
    require(all(math.isclose(t, c.set_index('campaign_id').loc[i, 'verification_wall_time_s'], abs_tol=1e-6) for i, t in times.items()), 'Verification times do not reconcile')
    return m


def timing(c, m):
    """Campaign wall time excludes initial model construction; child stages are nested."""
    children = pd.DataFrame(m.subprocess_timings_s.map(json.loads).tolist()).fillna(0)
    require({'gcc', 'spin', 'pan_search', 'pan_replay'} >= set(children.columns), 'Unknown verifier stage')
    for stage in ['gcc', 'spin', 'pan_search']:
        require(stage in children and children[stage].gt(0).all(), f'Missing timing: {stage}')
    sub = children.sum()
    total = c.total_wall_time_s.sum()
    verification = m.verification_and_artifacts_s.sum()
    result = {'total': total, 'verification': verification,
              'gcc': sub.get('gcc', 0), 'spin': sub.get('spin', 0),
              'pan_search': sub.get('pan_search', 0), 'pan_replay': sub.get('pan_replay', 0),
              'verification_residual': verification - sub.sum(),
              'reconstruction': m.reconstruction_s.sum(), 'materialization': m.materialization_s.sum(),
              'synthesis': m.synthesis_s.sum(), 'reasoning': m.reasoning_s.sum()}
    result['other'] = total - sum(result[k] for k in ['verification', 'reconstruction', 'materialization', 'synthesis', 'reasoning'])
    require(all(v >= -1e-8 for v in result.values()), 'Negative timing residual')
    return result


def cost(h, z):
    return (int(h != 1) + int(z != 1), abs(h - 1) + abs(z - 1))


def pair(h, z):
    return f'({int(h)},{int(z)})'


def load_kind():
    k = read(ANALYSIS / 'chapter7/runtime_runs.csv')
    require(len(k) == 216 and not k.duplicated(['case','h','z']).any(), 'Invalid Kind grid')
    return k


def load_online():
    o = read(ANALYSIS / 'chapter7/online_repair_runs.csv')
    require(len(o) == 35 and o.run_id.is_unique, 'Invalid online run identities')
    expected = {('C3','direct'): 5, **{(case, s): n for case in CASES[1:] for s, n in [('direct',1),('scoped',5)]}}
    require(o.groupby(['case','strategy']).size().to_dict() == expected, 'Unexpected online sample design')
    require(o.recovery_recomputed.isin([True, False]).all(), 'Invalid recovery flags')
    return o


def nodes(value):
    d = json.loads(value)
    return tuple(d[n] for n in ['kind-worker','kind-worker2','kind-worker3'])


def save(name, df):
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT / f'{name}.csv', index=False)
    print(f'{name}: {len(df)} rows')


def table(name, columns, rows):
    """CSV plus a standalone tabular fragment (not a full LaTeX document)."""
    df = pd.DataFrame(rows, columns=columns)
    save(name, df)
    def tex(x):
        # Plain text values only; avoid interpreting arbitrary input as TeX.
        return str(x).translate(str.maketrans({'\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#', '_': r'\_', '{': r'\{', '}': r'\}'})).replace('→', r'$\rightarrow$').replace('–','--')
    lines = [r'\begin{tabular}{@{}l' + 'c'*(len(columns)-1) + r'@{}}', r'\toprule', ' & '.join(tex(v) for v in columns) + r' \\', r'\midrule']
    for row in rows:
        if row[0] == 'Total':
            lines.append(r'\midrule')
        lines.append(' & '.join(tex(v) for v in row) + r' \\')
    lines += [r'\bottomrule', r'\end{tabular}']
    (OUT / f'{name}.tex').write_text('\n'.join(lines)+'\n', encoding='utf-8')
