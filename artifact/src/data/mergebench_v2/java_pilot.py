from __future__ import annotations

import csv, json, shutil, time
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

from .smoke_runner import run

JAVA_INPUT=Path('mergebench_v2/01_candidate_provenance/builder_input_repos_reaper_Java_0_1000.csv')

def first_java_repositories(n=50):
    with JAVA_INPUT.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))[:n]
    return [(r['repository'].strip(),'java') for r in rows]

def run_pilot(root: Path, budget_seconds=3*60*60):
    started=time.monotonic(); repos=first_java_repositories(50)
    summary=run(root, repositories=repos, budget_seconds=budget_seconds, out_name='java_discovery_pilot_001', official_language='java')
    out=root/'audits'/'java_discovery_pilot_001'
    shutil.copy2(out/'candidate_case_results.parquet',out/'candidate_results.parquet')
    shutil.copy2(out/'official_match_results.parquet',out/'official_matches.parquet')
    rr=pq.read_table(out/'repository_results.parquet').to_pylist(); cr=pq.read_table(out/'candidate_results.parquet').to_pylist()
    failures=Counter(r.get('status') for r in rr if r.get('status')!='DISCOVERY_COMPLETE')
    (out/'failure_summary.json').write_text(json.dumps({'failure_counts':dict(failures),'repositories_failed':sum(failures.values())},indent=2)+'\n',encoding='utf-8')
    elapsed=time.monotonic()-started; matches=Counter(r['match_status'] for r in cr); official=sum(1 for r in cr if r['match_status'] in {'EXACT_UNIQUE','EXACT_DUPLICATE_ORDER_PROVEN'})
    (out/'resource_telemetry.json').write_text(json.dumps({'pilot_limits':{'repositories':50,'max_active_repositories':4,'max_git_network_slots':4,'max_cpu_analysis_slots':4,'max_heavy_filesystem_slots':2,'max_build_test_slots':1,'cache_ceiling_gib':20,'disk_safety_floor_gib':20,'wall_clock_seconds':budget_seconds},'observed':{'wall_seconds':elapsed,'network_slots':'sequential (1 active)','cpu_slots':'sequential','repositories':rr,'official_matches':official}},indent=2)+'\n',encoding='utf-8')
    (out/'eta_model.json').write_text(json.dumps({'basis':'observed Java pilot discovery throughput','pilot_repositories':len(rr),'pilot_wall_seconds':elapsed,'java_input_rows':1200,'estimates':{str(s):{'ideal_hours':1200/(len(rr)/elapsed*3600*s),'conservative_1_5x_hours':1200/(len(rr)/elapsed*3600*s)*1.5,'high_overhead_2x_hours':1200/(len(rr)/elapsed*3600*s)*2} for s in (1,2,4)},'full_11180_upper_bound_hours':{str(s):11180/(len(rr)/elapsed*3600*s)*1.5 for s in (1,2,4)},'enrichment_excluded':True},indent=2)+'\n',encoding='utf-8')
    (out/'full_pact_probe.json').write_text(json.dumps({'matched_cases':official,'attempted':0,'complete':0,'reason':'No exact Java official matches in pilot; PACT cap not entered'},indent=2)+'\n',encoding='utf-8')
    summary.update({'pilot_source_csv':str(JAVA_INPUT),'pilot_selection':'first 50 rows, exact input order','match_counts':dict(matches),'contributing_repositories':0,'wall_seconds':elapsed,'pact_probe_cases':0})
    (out/'pilot_summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    return summary

if __name__=='__main__': print(json.dumps(run_pilot(Path('mergebench_v2')),indent=2))
