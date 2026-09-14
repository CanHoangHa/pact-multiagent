"""Bounded, reproducible metadata investigation; never runs an experiment."""
from pathlib import Path
from collections import Counter, defaultdict
import csv
import hashlib
import json
import time
import numpy as np
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def dump(name, value):
    (HERE / name).write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')

def main():
    started = time.perf_counter()
    cfg = json.loads((HERE / 'study_config.json').read_text())
    record = json.loads((HERE.parent / 'decision_record.json').read_text())
    prov = record['provenance']
    inputs = []
    for key, hashkey in [('balanced_manifest_path', 'balanced_manifest_sha256'), ('freeze_path', 'freeze_sha256')]:
        path = ROOT / prov[key]
        sha = digest(path)
        assert sha == prov[hashkey], path
        inputs.append({'path': prov[key], 'sha256': sha})
    rows = pq.read_table(ROOT / prov['balanced_manifest_path']).to_pylist()
    frozen = pq.read_table(ROOT / prov['freeze_path']).to_pylist()
    repos = sorted(r['repository_id'] for r in frozen)
    idx = {r:i for i,r in enumerate(repos)}
    freeze = {r['repository_id']:r for r in frozen}
    strata = ['SMALL', 'MEDIUM', 'LARGE']
    groups = {s:[idx[r] for r in repos if freeze[r]['repository_size_stratum']==s] for s in strata}
    cells = [(n,t) for n in [4,8,16,32,64] for t in ['LOW','MEDIUM','HIGH']]
    incidence = np.zeros((64,15), dtype=np.int64)
    bycell = defaultdict(list)
    task_repos = defaultdict(set)
    for row in rows:
        i = idx[row['repository_id']]
        assert row['stratum'] == freeze[row['repository_id']]['repository_size_stratum']
        assert row['base_commit_full'] == freeze[row['repository_id']]['base_commit_full']
        assert row['delta'] == row['m']/row['N']
        tier = 'LOW' if 3*row['m'] < row['N'] else ('MEDIUM' if 3*row['m'] < 2*row['N'] else 'HIGH')
        assert tier == row['tier']
        cell = (row['N'],row['tier'])
        incidence[i,cells.index(cell)] += 1
        bycell[cell].append(row)
        for t in row['task_ids']:
            task_repos[t].add(row['repository_id'])
    assert len(repos)==len(set(repos))==64 and len(rows)==288
    assert incidence.max()==1 and all(len(v)==1 for v in task_repos.values())
    totals = incidence.sum(axis=0)
    assert all(cfg['objective_integer_scale'] % int(t)==0 for t in totals)
    scale = cfg['objective_integer_scale'] // totals
    cross = np.concatenate([incidence * np.array([i in groups[s] for i in range(64)])[:,None] for s in strata],axis=1)
    cross_total = cross.sum(axis=0)

    def scores(xs):
        gap = np.abs(2*(xs @ incidence)-totals)*scale
        return np.stack([gap.max(axis=1), (gap**2).sum(axis=1), np.abs(2*(xs @ cross)-cross_total).sum(axis=1)],axis=1)

    def members(x): return [repos[i] for i in np.flatnonzero(x)]
    def tie(x): return hashlib.sha256('\n'.join(members(x)).encode()).hexdigest()
    def line(stream, item): stream.write(json.dumps(item,separators=(',',':'))+'\n')

    trials=[]
    with (HERE/'random_trials.jsonl').open('w',encoding='utf-8') as log:
        for trial in range(cfg['random_trials']):
            x=np.zeros(64,dtype=np.int64)
            quota=cfg['quotas'][trial%2]
            for s in strata:
                ranked=sorted(groups[s],key=lambda i:hashlib.sha256(f"{cfg['namespace']}|{trial}|{repos[i]}".encode()).digest())
                x[ranked[:quota[s]]]=1
            score=tuple(int(v) for v in scores(x[None,:])[0])
            trials.append((score,tie(x),trial,x))
            line(log,{'trial':trial,'calibration':members(x),'objective_integer':score})
    ordered=sorted(trials,key=lambda v:v[:3])
    finalists=[]
    evaluated=0
    with (HERE/'local_neighborhoods.jsonl').open('w',encoding='utf-8') as log:
        for _,_,trial,initial in ordered[:cfg['local_starts']]:
            x=initial.copy()
            reason='step_budget'
            for step in range(cfg['local_max_steps_per_start']):
                pairs=sorted((i,j) for s in strata for i in groups[s] if x[i] for j in groups[s] if not x[j])
                xs=np.tile(x,(len(pairs),1))
                for k,(i,j) in enumerate(pairs): xs[k,i]=0; xs[k,j]=1
                ss=scores(xs)
                evaluated+=len(pairs)
                best=min(range(len(pairs)),key=lambda k:tuple(ss[k]))
                current=tuple(int(v) for v in scores(x[None,:])[0])
                improve=tuple(ss[best]) < current
                line(log,{'start_trial':trial,'step':step,'base_calibration':members(x),'current_objective':current,
                          'swaps':[{'remove':repos[i],'add':repos[j],'objective_integer':[int(v) for v in ss[k]]} for k,(i,j) in enumerate(pairs)],
                          'accepted_index':best if improve else None})
                if not improve:
                    reason='no_strict_improvement'; break
                x=xs[best]
            score=tuple(int(v) for v in scores(x[None,:])[0])
            finalists.append((score,tie(x),trial,x.copy()))
            line(log,{'start_trial':trial,'termination':reason,'final_calibration':members(x),'objective_integer':score})
    winner=min(ordered+finalists,key=lambda v:v[:3])
    score,member_hash,trial,x=winner
    cal=set(members(x)); held=set(repos)-cal
    assert len(cal)==len(held)==32 and not cal & held
    ct={t for r in rows if r['repository_id'] in cal for t in r['task_ids']}
    ht={t for r in rows if r['repository_id'] in held for t in r['task_ids']}
    assert not ct & ht
    metrics=['delta','rho','lcc_fraction','max_degree_fraction']
    cell_reports=[]
    for c in cells:
        rs=bycell[c]
        a=[r for r in rs if r['repository_id'] in cal]
        b=[r for r in rs if r['repository_id'] in held]
        ds={}
        for m in metrics:
            av=np.array([r[m] for r in a]); bv=np.array([r[m] for r in b])
            allv=np.concatenate([av,bv]); sd=float(np.std(allv,ddof=1))
            points=np.unique(allv)
            ks=float(max(abs(np.mean(av<=v)-np.mean(bv<=v)) for v in points))
            ds[m]={'calibration_range':[float(min(av)),float(max(av))], 'heldout_range':[float(min(bv)),float(max(bv))],
                   'calibration_mean':float(np.mean(av)), 'heldout_mean':float(np.mean(bv)),
                   'standardized_mean_gap_full_cell_sd':float(abs(np.mean(av)-np.mean(bv))/sd) if sd else 0.0,
                   'empirical_cdf_max_gap':ks,
                   'distinct_values_full':len(points),
                   'calibration_outside_heldout_range':int(sum((av<min(bv))|(av>max(bv)))),
                   'heldout_outside_calibration_range':int(sum((bv<min(av))|(bv>max(av))))}
        cell_reports.append({'N':c[0],'tier':c[1],'total_repos':len(rs),'calibration_repos':len(a),'heldout_repos':len(b),
                             'full_strata':dict(Counter(r['stratum'] for r in rs)),
                             'calibration_strata':dict(Counter(r['stratum'] for r in a)),
                             'heldout_strata':dict(Counter(r['stratum'] for r in b)), 'descriptors':ds})
    random_support=np.stack([v[3] @ incidence for v in trials])
    random_gap=np.max(np.abs(2*random_support-totals)/totals,axis=1)
    reuse=Counter(t for r in rows for t in r['task_ids'])
    partition_stats={}
    for name,rs in [('calibration',cal),('heldout',held)]:
        selected=[r for r in rows if r['repository_id'] in rs]
        size=np.array([freeze[r]['source_file_count'] for r in sorted(rs)])
        partition_stats[name]={'repos':len(rs),'strata':dict(Counter(freeze[r]['repository_size_stratum'] for r in rs)),
                               'episodes':len(selected),'unique_tasks':len({t for r in selected for t in r['task_ids']}),
                               'task_appearances':sum(len(r['task_ids']) for r in selected),
                               'source_files_min_median_max':[int(size.min()),float(np.median(size)),int(size.max())],
                               'mean_log1p_source_files':float(np.log1p(size).mean())}
    best_counts=x @ incidence
    lower=totals%2
    summary={'status':cfg['status'],'inputs':inputs,'config_sha256':digest(HERE/'study_config.json'),'script_sha256':digest(Path(__file__)),
             'benchmark_runs':0,'outcomes_read':False,'official_split_frozen':False,'candidate_promoted':False,
             'full':{'repos':64,'episodes':288,'unique_tasks':len(reuse),'reused_tasks':sum(v>1 for v in reuse.values()),
                     'max_task_reuse':max(reuse.values()),'episodes_per_repo_histogram':dict(sorted(Counter(incidence.sum(axis=1).tolist()).items()))},
             'search':{'random_trials':len(trials),'local_starts':len(finalists),'local_swap_evaluations':evaluated,
                       'best_objective_integer':score,'best_membership_sha256':member_hash,'best_start_trial':trial,
                       'random_worst_cell_relative_gap_quantiles':dict(zip(['min','p50','p90','p95','max'],np.quantile(random_gap,[0,.5,.9,.95,1]).tolist())),
                       'all_cells_at_arithmetic_floor':bool(np.all(np.abs(2*best_counts-totals)==lower)),
                       'random_trials_all_cells_at_arithmetic_floor':int(np.sum(np.all(np.abs(2*random_support-totals)==lower,axis=1))),
                       'random_calibration_support_ranges':{f'{c[0]}-{c[1]}':[int(random_support[:,i].min()),int(random_support[:,i].max())] for i,c in enumerate(cells)}},
             'partitions':partition_stats,'task_id_overlap':len(ct & ht),'cells':cell_reports}
    dump('summary.json',summary)
    with (HERE/'exploratory_membership.csv').open('w',newline='',encoding='utf-8') as stream:
        w=csv.writer(stream); w.writerow(['repository_id','stratum','source_file_count','partition','status'])
        for r in repos: w.writerow([r,freeze[r]['repository_size_stratum'],freeze[r]['source_file_count'],'calibration' if r in cal else 'heldout',cfg['status']])
    with (HERE/'support.csv').open('w',newline='',encoding='utf-8') as stream:
        w=csv.writer(stream);w.writerow(['N','tier','full_repos','calibration_repos','heldout_repos','SMALL_full','MEDIUM_full','LARGE_full'])
        for c in cell_reports: w.writerow([c['N'],c['tier'],c['total_repos'],c['calibration_repos'],c['heldout_repos']]+[c['full_strata'].get(s,0) for s in strata])
    assert all(digest(ROOT / v['path']) == v['sha256'] for v in inputs)
    dump('run_metadata.json',{'elapsed_seconds':time.perf_counter()-started,'numpy_version':np.__version__,
                              'termination':'BOUNDED_METADATA_STUDY_FINISHED','source_hashes_unchanged':True,
                              'outputs':{p.name:digest(p) for p in HERE.iterdir() if p.is_file() and p.name in ['summary.json','random_trials.jsonl','local_neighborhoods.jsonl','exploratory_membership.csv','support.csv']}})
    print(json.dumps({k:summary[k] for k in ['full','search','partitions']},indent=2))

if __name__=='__main__': main()
