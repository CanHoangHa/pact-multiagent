"""Metadata-only supplemental-65 audit; no search, execution or promotion."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import itertools
import json
from pathlib import Path
import sys
import time

from .core import (NS, TIERS, describe, digest, read_json, read_rows, sha256,
                   validate_episode, write_json, write_rows)


def audit_rows(rows, nodes, bases):
    episodes, ledger = {}, []
    for row in rows:
        item = {k: row[k] for k in ('source', 'source_row', 'repository_id', 'N')}
        try:
            episode = validate_episode(row, nodes, bases)
            key = episode['episode_id']
            item.update(status='DUPLICATE_VALID' if key in episodes else 'VALID', episode_id=key)
            episodes.setdefault(key, episode)
        except (ValueError, TypeError, KeyError) as exc:
            item.update(status='INVALID', reason=str(exc))
        ledger.append(item)
    return list(episodes.values()), ledger


def run(output):
    started = time.perf_counter()
    output = Path(output)
    if output.exists():
        raise FileExistsError('Choose a new versioned output; existing artifacts are never overwritten')
    root = Path('artifact/interaction_graph_v1')
    provenance_path = root / 'overlap_population129_audit/provenance_manifest.json'
    provenance = read_json(provenance_path)
    decision_path = Path('docs/protocol/overlap_v1/decision_record.json')
    decision = read_json(decision_path)['provenance']
    paths = {k: Path(provenance['source_paths'][k]) for k in ('curated', 'selected', 'size')}
    paths.update(provenance=provenance_path, decision=decision_path,
                 balanced=Path(decision['balanced_manifest_path']),
                 population=root/'overlap_population129_audit/episode_witnesses.parquet',
                 regions=root/'overlap_population_sensitivity/population_region_witnesses.parquet',
                 pilot=root/'overlap_calibration/calibration_episode_plan.parquet',
                 pilot_manifest=root/'overlap_calibration/calibration_manifest.json',
                 pilot_split=root/'overlap_calibration/calibration_repository_split.parquet',
                 population_config=root/'overlap_population129_audit/search_config.json',
                 region_manifest=root/'overlap_population_sensitivity/population_sensitivity_manifest.json',
                 implementation=Path(__file__), core=Path(__file__).with_name('core.py'))
    hashes = {k: {'path': str(p.resolve()), 'sha256': sha256(p)} for k, p in paths.items()}
    assert hashes['curated']['sha256'] == provenance['source_checksums']['curated_tasks']
    assert hashes['selected']['sha256'] == provenance['source_checksums']['selected_repositories']
    pilot_manifest = read_json(paths['pilot_manifest'])
    for k in ('pilot', 'pilot_split'):
        assert hashes[k]['sha256'] == pilot_manifest['outputs'][paths[k].name]
    assert hashes['size']['sha256'] == pilot_manifest['repository_size_evidence']['sha256']
    frozen = read_rows(paths['selected'])
    frozen_ids = {r['repository_id'] for r in frozen}
    scan = read_rows(paths['size'])
    usable = sorted((r for r in scan if r['resolution_status'] == 'COMPLETE'),
                    key=lambda r: (r['source_file_count'], r['repository_id']))
    assert len(usable) == len({r['repository_id'] for r in usable}) == 129
    strata = {r['repository_id']: ('SMALL' if i < 43 else 'MEDIUM' if i < 86 else 'LARGE')
              for i, r in enumerate(usable)}
    additional = {r['repository_id']: r for r in usable if r['repository_id'] not in frozen_ids}
    assert len(frozen_ids) == 64 and len(additional) == 65
    all_bases = {r['repository_id']: r['base_commit_full'] for r in usable}
    assert all(all_bases[r['repository_id']] == r['base_commit_full'] for r in frozen)
    bases = {r: v['base_commit_full'] for r, v in additional.items()}
    curated = read_rows(paths['curated'], ['instance_id', 'repository_id', 'base_commit_short',
                                          'target_files', 'eligible'])
    assert len(curated) == len({r['instance_id'] for r in curated})
    nodes, excluded = {}, Counter()
    for r in curated:
        repo = r['repository_id']
        if repo not in bases:
            continue
        if r['eligible'] is not True:
            excluded['ineligible'] += 1
            continue
        if not r['base_commit_short'] or not bases[repo].startswith(r['base_commit_short']):
            excluded['base_mismatch'] += 1
            continue
        nodes[r['instance_id']] = {**r, 'base_commit_full': bases[repo]}
    rows, source_counts = [], {}
    for source in ('population', 'regions', 'pilot'):
        raw = read_rows(paths[source])
        chosen = []
        for i, r in enumerate(raw):
            if r['repository_id'] not in additional:
                continue
            row = {**r, 'source': source, 'source_row': i}
            if source == 'regions':
                row.update(delta=r['achieved_delta'], rho=r['achieved_rho'])
            if source == 'pilot':
                # Explicitly resolve the unpinned legacy plan against hashed size evidence.
                row['base_commit_full'] = bases[r['repository_id']]
                row['base_resolution'] = 'JOIN_HASHED_SIZE_EVIDENCE_AND_VALIDATE_EVERY_TASK'
            chosen.append(row)
        source_counts[source] = {'total_rows': len(raw), 'additional65_rows': len(chosen)}
        rows.extend(chosen)
    episodes, ledger = audit_rows(rows, nodes, bases)
    counts = Counter(r['repository_id'] for r in nodes.values())
    for ep in episodes:
        ep['stratum'] = strata[ep['repository_id']]
        loads = Counter(f for t in ep['task_ids'] for f in set(nodes[t]['target_files']))
        ep['eta'] = max(loads.values(), default=0) / ep['N']
    balanced = read_rows(paths['balanced'])
    balanced_tasks = {t for r in balanced for t in r['task_ids']}
    assert not balanced_tasks.intersection(nodes)
    support, groups = [], {}
    for n, tier in itertools.product(NS, TIERS):
        ee = [e for e in episodes if e['N'] == n and e['tier'] == tier]
        repos = {e['repository_id'] for e in ee}
        groups[f'N{n}-{tier}'] = sorted(repos)
        ids = {e['episode_id'] for e in ee}
        support.append({'N': n, 'tier': tier, 'support_repositories': len(repos),
                        'eligible_task_capacity_repositories': sum(v >= n for v in counts.values()),
                        'unique_episodes': len(ee),
                        'valid_input_witness_rows': sum(r.get('episode_id') in ids for r in ledger),
                        'repo_strata': dict(Counter(strata[r] for r in repos)),
                        'metrics': {k: describe(e[k] for e in ee) for k in
                                    ('delta', 'rho', 'q', 'lcc_fraction', 'max_degree_fraction', 'eta')},
                        'status': 'OBSERVED_SUPPORT_LOWER_BOUND' if repos else 'NO_VALID_WITNESS_IN_AUDITED_POOL'})
    repo_rows = [{**r, 'stratum': strata[repo], 'eligible_pinned_task_count': counts[repo],
                  'valid_unique_episodes': sum(e['repository_id'] == repo for e in episodes)}
                 for repo, r in additional.items()]
    common = [{'cell_a': a, 'cell_b': b, 'repositories': sorted(set(groups[a]) & set(groups[b]))}
              for a, b in itertools.combinations(groups, 2)]
    reuse = Counter(t for e in episodes for t in e['task_ids'])
    invalid = [r for r in ledger if r['status'] == 'INVALID']
    config = {'schema': 'pact.supplemental65-audit/v1', 'mode': 'EXISTING_WITNESSES_ONLY',
              'seed': None, 'seed_namespace': 'pact.supplemental65.audit.v1.no-randomness',
              'search_budget': 0, 'workers': 1, 'N_levels': list(NS),
              'cutoffs': ['3*m < N', 'N <= 3*m < 2*N', '3*m >= 2*N'],
              'overlap': 'nonempty shared target-file intersection',
              'source_counts': source_counts, 'output': str(output),
              'historical_search_config': read_json(paths['population_config'])}
    summary = {'schema': config['schema'], 'status': 'AUDIT_COMPLETE_WITH_REJECTIONS' if invalid else 'AUDIT_COMPLETE',
               'design_id': digest({'config': config, 'inputs': hashes}),
               'frozen_repositories': 64, 'supplemental_repositories': 65,
               'supplemental_strata': dict(Counter(strata[r] for r in additional)),
               'eligible_pinned_tasks': len(nodes), 'excluded_tasks': dict(excluded),
               'input_witness_rows': len(rows), 'unique_valid_episodes': len(episodes),
               'duplicate_valid_rows': sum(r['status'] == 'DUPLICATE_VALID' for r in ledger),
               'invalid_rows': len(invalid), 'source_counts': source_counts,
               'unique_tasks_in_witness_pool': len(reuse), 'pool_reuse_histogram': dict(Counter(reuse.values())),
               'support': support, 'frozen_task_id_intersection': 0,
               'freeze_changed': False, 'promotion': False, 'split_created': False,
               'new_workload_assignments': 0, 'new_execution_slots': 0, 'outcomes': 'NOT_RUN',
               'limitations': ['Support is a lower bound from a finite targeted witness pool, not infeasibility proof.',
                              'Pool reuse is not reuse of a selected supplemental manifest.',
                              'No natural-population quantiles, conflict validation, Git checkout/toolchain check or clone analysis.',
                              'Legacy pilot base is resolved from pinned size evidence, not HEAD.',
                              'Historical source multiplicities across overlapping pools are not summed as independent search attempts.',
                              'No change to Frozen-64 support, task budget or calibration/held-out allocation.']}
    assert all(sha256(paths[k]) == v['sha256'] for k, v in hashes.items())
    for directory in ('data', 'reports', 'runtime', 'inputs'):
        (output/directory).mkdir(parents=True, exist_ok=True)
    write_json(output/'inputs/config.json', config)
    write_json(output/'inputs/input_hashes.json', hashes)
    write_json(output/'reports/audit_summary.json', summary)
    write_json(output/'reports/mismatches.json', invalid)
    write_json(output/'reports/common_support.json', {'cell_repos': groups, 'pairwise': common})
    write_rows(output/'data/episode_metrics.parquet', episodes)
    write_rows(output/'data/repository_inventory.parquet', repo_rows)
    write_rows(output/'data/support.csv', [{k: v for k, v in r.items() if k not in ('metrics', 'repo_strata')}
                                         for r in support])
    write_rows(output/'runtime/witness_ledger.jsonl', ledger)
    command = 'python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision.supplemental_audit --output ' + str(output)
    write_json(output/'runtime/run.json', {'created_at': datetime.now(timezone.utc).isoformat(),
               'runtime_seconds': time.perf_counter()-started, 'command': command, 'python': sys.version,
               'workers': 1, 'search_budget': 0, 'termination_reason': 'ALL_EXISTING_INPUT_ROWS_AUDITED',
               'input_hashes_unchanged': True, 'population_hash': digest(sorted(bases.items())),
               'freeze_hash': hashes['selected']['sha256'], 'design_id': summary['design_id']})
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = run(args.output)
    print(json.dumps({k: v for k, v in result.items() if k not in ('support', 'pool_reuse_histogram')}, indent=2))
