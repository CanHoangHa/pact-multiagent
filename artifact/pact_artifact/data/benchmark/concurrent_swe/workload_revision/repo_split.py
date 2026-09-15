"""Bounded metadata-only repository partition experiment; run from workspace root.

No outcome, scheduler, witness-search or manifest-promotion code is called.
Partition candidates use SHA256 ranks, exact largest-remainder stratum quotas,
and a declared lexicographic support/ECDF criterion. Every trial is retained.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
import platform
import sys
import time

from .core import (absolute_tier, describe, digest, episode_key, read_json,
                   read_rows, sha256, write_json, write_rows)


def quotas(strata, size):
    counts = Counter(strata.values())
    total = len(strata)
    if not 0 < size < total:
        raise ValueError("both partitions must be nonempty")
    result = {s: size * c // total for s, c in counts.items()}
    order = sorted(counts, key=lambda s: (-(size * counts[s] % total), s))
    for s in order[:size - sum(result.values())]:
        result[s] += 1
    return result


def partition(strata, size, seed, namespace, trial):
    q = quotas(strata, size)
    chosen = set()
    for s in sorted(q):
        ranked = sorted((r for r in strata if strata[r] == s),
                        key=lambda r: (digest([namespace, seed, size, trial, r]), r))
        chosen.update(ranked[:q[s]])
    return chosen


def ecdf_distance(a, b):
    if not a or not b:
        return None
    return max(abs(sum(v <= x for v in a) / len(a) -
                   sum(v <= x for v in b) / len(b)) for x in set(a + b))


def cell_table(rows, chosen):
    result = []
    for n, tier in sorted({(r['N'], r['tier']) for r in rows}):
        group = [r for r in rows if (r['N'], r['tier']) == (n, tier)]
        halves = [[r for r in group if (r['repository_id'] in chosen) == side]
                  for side in (True, False)]
        ks = ecdf_distance(*[[r['delta'] for r in h] for h in halves])
        for name, h in zip(('calibration', 'held_out'), halves):
            result.append({'N': n, 'tier': tier, 'partition': name,
                           'repositories': len({r['repository_id'] for r in h}),
                           'assignments': len(h),
                           'unique_episodes': len({r['episode_id'] for r in h}),
                           'strata': dict(Counter(r['stratum'] for r in h)),
                           'delta': describe(r['delta'] for r in h),
                           'rho': describe(r['rho'] for r in h),
                           'delta_ecdf_distance': ks})
    return result


def score(table, fraction):
    deviations = []
    for a, b in zip(table[::2], table[1::2]):
        deviations.append(a['repositories'] - fraction * (a['repositories'] + b['repositories']))
    distances = [r['delta_ecdf_distance'] for r in table[::2]]
    return [sum(r['repositories'] == 0 for r in table),
            max(abs(d) for d in deviations), sum(d*d for d in deviations),
            sum(x if x is not None else 1 for x in distances) / len(distances)]


def validate(rows, runs, frozen, chosen):
    bases = {r['repository_id']: r['base_commit_full'] for r in frozen}
    strata = {r['repository_id']: r['repository_size_stratum'] for r in frozen}
    if set(bases) != {r['repository_id'] for r in rows} or not chosen < set(bases) or not chosen:
        raise ValueError('partition/population mismatch')
    tasks = [set(), set()]
    keys, ids = set(), {}
    for r in rows:
        key = episode_key(r['repository_id'], r['base_commit_full'], r['task_ids'])
        if key in keys or r['episode_id'] in ids:
            raise ValueError('duplicate episode')
        keys.add(key)
        ids[r['episode_id']] = r
        if (r['base_commit_full'] != bases[r['repository_id']] or
                r['stratum'] != strata[r['repository_id']] or len(r['task_ids']) != r['N'] or
                absolute_tier(r['m'], r['N']) != r['tier'] or r['delta'] != r['m']/r['N']):
            raise ValueError('invalid pinned episode metadata')
        tasks[r['repository_id'] not in chosen].update(r['task_ids'])
    if tasks[0] & tasks[1]:
        raise ValueError('shared task IDs cross partition')
    if {r['episode_id'] for r in runs} != set(ids):
        raise ValueError('run/episode coverage mismatch')
    slots = {}
    for r in runs:
        e = ids[r['episode_id']]
        if any(r[k] != e[k] for k in ('repository_id', 'N', 'tier')) or r['base_commit'] != e['base_commit_full']:
            raise ValueError('run references wrong episode')
        side = r['repository_id'] in chosen
        if slots.setdefault(r['workload_slot_id'], side) != side:
            raise ValueError('slot crosses partition')
    return {'status': 'PASS', 'shared_task_ids': 0, 'shared_repository_ids': 0,
            'shared_episode_ids': 0, 'cross_partition_slots': 0,
            'calibration_unique_tasks': len(tasks[0]), 'held_out_unique_tasks': len(tasks[1]),
            'scope': 'pinned metadata and identity; prior episode validator reused; no cross-repo code-clone audit'}


def run(config_path):
    start = time.perf_counter()
    started = datetime.now(timezone.utc).isoformat()
    cfg = read_json(config_path)
    decision = read_json(cfg['decision_record'])
    p = decision['provenance']
    inputs = {config_path: sha256(config_path), cfg['decision_record']: sha256(cfg['decision_record'])}
    evidence = read_json(p['prior_evidence_path'])
    inputs[p['prior_evidence_path']] = sha256(p['prior_evidence_path'])
    for item in evidence['input_hashes']:
        if sha256(item['path']) != item['sha256']:
            raise ValueError('source hash mismatch: ' + item['path'])
        inputs[item['path']] = item['sha256']
    for path, expected in ((p['balanced_manifest_path'], p['balanced_manifest_sha256']),
                           (p['freeze_path'], p['freeze_sha256'])):
        if sha256(path) != expected:
            raise ValueError('pinned hash mismatch: ' + path)
        inputs[path] = expected
    run_path = Path(p['balanced_manifest_path']).with_name('run_manifest.parquet')
    inputs[str(run_path)] = sha256(run_path)
    inputs[str(Path(__file__).resolve())] = sha256(__file__)
    rows, runs, frozen = read_rows(p['balanced_manifest_path']), read_rows(run_path), read_rows(p['freeze_path'])
    strata = {r['repository_id']: r['repository_size_stratum'] for r in frozen}
    out = Path(cfg['output'])
    if out.exists():
        raise FileExistsError('use a new output version; no overwrite: ' + str(out))
    # Validate before creating any output; arbitrary legal trial suffices for identity checks.
    validate(rows, runs, frozen, partition(strata, cfg['calibration_sizes'][0], cfg['seed'], cfg['seed_namespace'], 0))
    write_json(out / 'inputs/config.json', cfg)
    summaries = []
    for size in cfg['calibration_sizes']:
        trials = []
        for trial in range(cfg['trials_per_size']):
            chosen = partition(strata, size, cfg['seed'], cfg['seed_namespace'], trial)
            table = cell_table(rows, chosen)
            trials.append({'trial': trial, 'calibration_repositories': sorted(chosen),
                           'score': score(table, size/len(strata)),
                           'cell_support': [{k: r[k] for k in ('N','tier','partition','repositories')} for r in table]})
        best = min(trials, key=lambda r: (r['score'], r['trial']))
        chosen = set(best['calibration_repositories'])
        checks = validate(rows, runs, frozen, chosen)
        folder = out / 'data' / f'calibration_{size}'
        write_rows(out / 'runtime' / f'trials_{size}.jsonl', trials)
        write_rows(folder / 'repository_partition.csv', [dict(r, partition='calibration' if r['repository_id'] in chosen else 'held_out') for r in frozen])
        write_rows(folder / 'episode_partition.csv', [{k:r[k] for k in ('episode_id','repository_id','base_commit_full','N','tier')} |
                   {'partition': 'calibration' if r['repository_id'] in chosen else 'held_out'} for r in rows])
        write_rows(folder / 'scenario_partition.parquet', [{k:r[k] for k in ('scenario_id','workload_slot_id','episode_id','repository_id','seed_slot','execution_seed')} |
                   {'partition': 'calibration' if r['repository_id'] in chosen else 'held_out'} for r in runs])
        table = cell_table(rows, chosen)
        write_rows(folder / 'cell_support.csv', table)
        write_json(folder / 'cell_metrics.json', table)
        intersections = []
        totals = {}
        for name, side in (('calibration', True), ('held_out', False)):
            subset = [r for r in rows if (r['repository_id'] in chosen) == side]
            subruns = [r for r in runs if (r['repository_id'] in chosen) == side]
            groups = {(n,t): {r['repository_id'] for r in subset if (r['N'],r['tier']) == (n,t)}
                      for n,t in sorted({(r['N'],r['tier']) for r in rows})}
            for a,b in combinations(groups, 2):
                common = sorted(groups[a] & groups[b])
                intersections.append({'partition': name, 'cell_a': list(a), 'cell_b': list(b), 'common_repo_count': len(common), 'common_repositories': common})
            totals[name] = {'repositories': len({r['repository_id'] for r in subset}),
                            'strata': dict(Counter(strata[r] for r in strata if (r in chosen) == side)),
                            'assignments': len(subset), 'unique_tasks': len({t for r in subset for t in r['task_ids']}),
                            'workload_slots': len({r['workload_slot_id'] for r in subruns}), 'scenarios': len(subruns),
                            'common_repos_all_cells': sorted(set.intersection(*groups.values()))}
        write_json(folder / 'common_support.json', intersections)
        summaries.append({'calibration_size': size, 'held_out_size': len(strata)-size,
                          'selected_trial': best['trial'], 'score': best['score'], 'totals': totals,
                          'validation': checks, 'cells': table,
                          'partition_hash': digest(best['calibration_repositories']),
                          'trial_score_ranges': [describe(t['score'][i] for t in trials) for i in range(4)]})
    unchanged = all(sha256(path) == h for path,h in inputs.items())
    if not unchanged:
        raise ValueError('input changed during run')
    result = {'schema': cfg['schema'], 'status': cfg['status'], 'config': cfg,
              'design_id': p['balanced_design_id'], 'population_hash': p['population_hash'],
              'base_commits_full': {r['repository_id']: r['base_commit_full'] for r in frozen},
              'input_hashes': inputs, 'source_unchanged': unchanged, 'options': summaries,
              'outcomes_used': False, 'promotion': False, 'split_locked': False,
              'unit': 'repository; every task/episode/seed/condition inherits repository partition',
              'limitations': ['No power calculation or outcome validation', 'No cross-repository code-clone audit',
                              'ECDF balance uses selected episode metadata, not natural workload population',
                              'Bounded partition search; no globally optimal balance claim',
                              'Support counts refer to this candidate, not all constructable episodes']}
    write_json(out / 'reports/split_summary.json', result)
    command = f'python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision.repo_split --config {config_path}'
    write_json(out / 'runtime/run.json', {'started_at_utc': started, 'runtime_seconds': time.perf_counter()-start,
               'worker_count': cfg['workers'], 'search_budget': len(cfg['calibration_sizes'])*cfg['trials_per_size'],
               'seed': cfg['seed'], 'seed_namespace': cfg['seed_namespace'], 'command': command,
               'cwd': str(Path.cwd()), 'python': sys.version, 'platform': platform.platform(),
               'termination_reason': 'ALL_DECLARED_METADATA_TRIALS_EVALUATED', 'schema': cfg['schema'],
               'design_id': p['balanced_design_id'], 'input_hashes': inputs})
    print(out / 'reports/split_summary.json')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='artifact/config/workload_revision/repo_split_v1.json')
    run(parser.parse_args().config)
