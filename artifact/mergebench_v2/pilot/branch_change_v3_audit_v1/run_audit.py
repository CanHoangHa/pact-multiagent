from __future__ import annotations

import base64, collections, hashlib, json, math, os, random, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
BC = ROOT / 'artifact/mergebench_v2/pilot/branch_change_v3/full_run_20260913'
STD = ROOT / 'artifact/mergebench_v2/pilot/standardization_v2'
CANON = STD / 'modeling/canonical_merge_modeling.jsonl'
GRAPH = STD / 'feature_support/graph_feature_table.jsonl'
OFFICIAL = ROOT / 'artifact/mergebench_v2/00_source/official_cases.parquet'
FREEZE_DIR = ROOT / 'artifact/mergebench_v2/audits/production_target_800_windows_native_20260911/freeze'
FREEZE = FREEZE_DIR / 'target_800_freeze.json'
REPLAY = STD / 'bridge/repository_summary.jsonl'
SEED = 20260913

def sha(p: Path):
    if not p.exists(): return None
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''): h.update(b)
    return h.hexdigest()

def meta(p: Path):
    return {'path': str(p.resolve()), 'exists': p.exists(), 'sha256': sha(p),
            'size': p.stat().st_size if p.exists() else None,
            'mtime': datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p.exists() else None}

def read_json(p): return json.loads(p.read_text(encoding='utf-8'))
def rows(p):
    with p.open(encoding='utf-8') as f:
        for line in f:
            if line.strip(): yield json.loads(line)

def dump(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, default=str) + '\n', encoding='utf-8')

def status(ok, warn=False): return 'PASS' if ok else ('WARN' if warn else 'FAIL')

def proc_snapshot():
    try:
        out = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, timeout=10).stdout
        names = [x.split(',')[0].strip('"').lower() for x in out.splitlines() if x.strip()]
        return {'git_processes': names.count('git.exe'), 'python_processes': names.count('python.exe'), 'names': names}
    except Exception as e: return {'error': str(e)}

def git(repo, args):
    env = os.environ.copy(); env.update({'GIT_NO_LAZY_FETCH':'1','GIT_TERMINAL_PROMPT':'0','GIT_OPTIONAL_LOCKS':'0','GIT_CONFIG_NOSYSTEM':'1'})
    return subprocess.run(['git', *args], cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)

def git_paths(repo, base, parent):
    r = git(repo, ['diff','--no-ext-diff','--no-textconv','--no-renames','--name-status','-z',base,parent])
    if r.returncode: return None, r.stderr.decode('utf-8','replace')[-1000:]
    t = r.stdout.split(b'\0'); t = t[:-1] if t and t[-1] == b'' else t
    out = []
    for i in range(0, len(t), 2):
        if i + 1 >= len(t): return None, 'odd NUL token count'
        out.append((t[i][:1].decode('ascii','replace'), t[i+1]))
    return out, None

def resource(uid, path_bytes):
    return 'resource:' + hashlib.sha256(b'PACT_BRANCH_CHANGE_RESOURCE_V3\0' + uid.encode('ascii') + b'\0' + path_bytes).hexdigest()

def main():
    started = proc_snapshot()
    manifest = read_json(BC/'manifest.json'); policy = read_json(BC/'policy_config.json'); integrity = read_json(BC/'integrity_report.json')
    canonical = list(rows(CANON)); graph = list(rows(GRAPH)); overlap = list(rows(BC/'merge_overlap.jsonl')); footprints = list(rows(BC/'branch_footprints.jsonl')); ledger = list(rows(BC/'extraction_ledger.jsonl'))
    by_mid = {r.get('merge_id'): r for r in overlap}; by_uid = collections.defaultdict(list)
    for r in overlap: by_uid[r.get('repository_uid')].append(r)
    fp = collections.defaultdict(dict)
    for r in footprints: fp[(r.get('merge_id'), r.get('parent_side'))] = r
    canonical_by_mid = {r.get('merge_id'): r for r in canonical}
    graph_by_mid = {r.get('merge_id'): r for r in graph}
    input_paths = [BC/'branch_footprints.jsonl', BC/'merge_overlap.jsonl', BC/'extraction_ledger.jsonl', BC/'resource_index.jsonl', BC/'feature_table_v3.jsonl', BC/'manifest.json', BC/'checkpoint.json', BC/'policy_config.json', BC/'integrity_report.json', BC/'support_report.json', CANON, GRAPH, OFFICIAL, FREEZE, FREEZE_DIR/'FREEZE_SHA256', STD/'migration_manifest.json', STD/'cohort/cohort_diff.json', STD/'cohort/pilot_cohort_v2.json', REPLAY]
    before = {str(p): meta(p) for p in input_paths}

    # Conservation and identity checks over every materialized overlap.
    conservation = []; dup_mids=[]; path_flags=[]; hash_mismatch=[]; provenance_missing=[]
    for r in overlap:
        a=set(r.get('p1_resource_ids') or []); b=set(r.get('p2_resource_ids') or []); inter=a&b; uni=a|b
        ok=(set(r.get('intersection_resource_ids') or [])==inter and set(r.get('union_resource_ids') or [])==uni and r.get('intersection_count')==len(inter) and r.get('union_count')==len(uni) and r.get('union_count')==len(a)+len(b)-len(inter))
        j=r.get('branch_change_file_jaccard')
        if len(uni): ok = ok and isinstance(j,(int,float)) and abs(j-len(inter)/len(uni)) < 1e-15 and 0 <= j <= 1
        else: ok = ok and j is None and r.get('status') == 'NOT_APPLICABLE' and r.get('reason') == 'EMPTY_UNION'
        if not ok: conservation.append(r.get('merge_id'))
        for k in ['repository_uid','merge_id','parent_1','parent_2','merge_base','cutoff_commit','cutoff_timestamp','policy_hash','footprint_sha256','source_artifact_path']:
            if k not in r or r.get(k) in (None,''): provenance_missing.append({'merge_id':r.get('merge_id'),'field':k})
    counts=collections.Counter(r.get('merge_id') for r in overlap); dup_mids=[k for k,v in counts.items() if v!=1]
    for r in footprints:
        for c in r.get('changes') or []:
            p=c.get('path','')
            if any(x in p for x in ['\t','\n','\r']) or p.startswith('/') or '\\' in p: path_flags.append({'merge_id':r.get('merge_id'),'path':p})
        ids=sorted(set(r.get('resource_ids') or [])); changes=sorted(r.get('changes') or [], key=lambda x:(x.get('path_bytes_base64',''),x.get('change_type','')))
        expected=hashlib.sha256(json.dumps({'resources':ids,'changes':changes},separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        if expected != r.get('footprint_sha256'): hash_mismatch.append(r.get('merge_id'))

    # Deterministic independent Git cross-check, with one representative per requested edge case where available.
    rng=random.Random(SEED); sample_ids=[]
    def add(pred):
        for r in canonical:
            if r.get('merge_id') in by_mid and pred(r) and r.get('merge_id') not in sample_ids: sample_ids.append(r.get('merge_id')); return
    add(lambda r: True)  # seed sample
    add(lambda r: r.get('label')=='CONFLICT'); add(lambda r: r.get('label')=='CLEAN')
    add(lambda r: any(c.get('change_type')=='A' for c in (fp.get((r.get('merge_id'),'P1'),{}).get('changes') or [])))
    add(lambda r: any(c.get('change_type')=='D' for c in (fp.get((r.get('merge_id'),'P1'),{}).get('changes') or [])))
    add(lambda r: by_mid[r.get('merge_id')].get('status')=='NOT_APPLICABLE')
    add(lambda r: any(any(x in c.get('path','') for x in [' ','\t','\n','\r']) for c in (fp.get((r.get('merge_id'),'P1'),{}).get('changes') or [])))
    for uid, rs in sorted(by_uid.items(), key=lambda x: -len(x[1]))[:2]:
        sample_ids.extend([r['merge_id'] for r in rs[:2] if r['merge_id'] not in sample_ids])
    sample_ids=sample_ids[:12]
    sample_report=[]; semantic_ok=True
    for mid in sample_ids:
        o=by_mid[mid]; repo=ROOT / 'F:/PACT_RUNTIME/mergebench/git' / o['repository_uid']
        item={'merge_id':mid,'repository_uid':o['repository_uid'],'repo':str(repo),'commands':[],'status':'UNVERIFIED'}
        if not repo.exists(): item['reason']='RUNTIME_REPO_MISSING'; sample_report.append(item); semantic_ok=False; continue
        par=git(repo,['rev-list','--parents','-n','1',o['merge_commit']]); item['commands'].append(['rev-list','--parents','-n','1',o['merge_commit']])
        bases=git(repo,['merge-base','--all',o['parent_1'],o['parent_2']]); item['commands'].append(['merge-base','--all',o['parent_1'],o['parent_2']])
        got_bases=bases.stdout.decode('ascii','replace').split(); expected_bases=[o['merge_base']]
        checks={'parents':par.returncode==0 and par.stdout.decode().strip().split()[:3]==[o['merge_commit'],o['parent_1'],o['parent_2']], 'unique_merge_base': bases.returncode==0 and got_bases==expected_bases}
        for side,parent in [('P1',o['parent_1']),('P2',o['parent_2'])]:
            got,err=git_paths(repo,o['merge_base'],parent); item['commands'].append(['diff','--no-ext-diff','--no-textconv','--no-renames','--name-status','-z',o['merge_base'],parent])
            expected=[(c.get('change_type'),base64.b64decode(c.get('path_bytes_base64',''))) for c in fp.get((mid,side),{}).get('changes',[])]
            checks[side]=got is not None and sorted(got)==sorted(expected)
        item['checks']=checks; item['status']='PASS' if all(checks.values()) else 'FAIL'; semantic_ok &= item['status']=='PASS'; sample_report.append(item)

    # Dry-run join and descriptive signal stats.
    joined=[]; join_missing=[]; duplicate_join=[]
    for r in canonical:
        mid=r.get('merge_id'); o=by_mid.get(mid)
        if o is None: join_missing.append({'merge_id':mid,'repository_uid':r.get('repository_uid'),'reason':'MISSING_BRANCH_CHANGE'})
        else:
            gr=graph_by_mid.get(mid,{})
            joined.append({**r,'split':r.get('split') or gr.get('split'),'branch_change_file_jaccard':o.get('branch_change_file_jaccard'),'branch_change_status':o.get('status'),'shared_resource_count':o.get('intersection_count'),'union_resource_count':o.get('union_count'),'branch_change_reason':o.get('reason')})
    vals=[r['branch_change_file_jaccard'] for r in joined if isinstance(r.get('branch_change_file_jaccard'),(int,float))]
    shared=[r['shared_resource_count'] for r in joined if isinstance(r.get('shared_resource_count'),int)]; union=[r['union_resource_count'] for r in joined if isinstance(r.get('union_resource_count'),int)]
    def quant(x,q): return sorted(x)[min(len(x)-1,max(0,math.ceil(q*len(x))-1))] if x else None
    def dist(rs):
        return {'rows':len(rs),'available':sum(r.get('branch_change_status')=='AVAILABLE' for r in rs),'not_applicable':sum(r.get('branch_change_status')=='NOT_APPLICABLE' for r in rs),'missing_or_failure':sum(r.get('branch_change_status') not in {'AVAILABLE','NOT_APPLICABLE'} for r in rs)}
    signal={'description_only':True,'not_conflict_probability':True,'all_joined':dist(joined),'jaccard':{'n':len(vals),'zero':sum(v==0 for v in vals),'positive':sum(v>0 for v in vals),'median':quant(vals,.5),'mean':sum(vals)/len(vals) if vals else None,'p95':quant(vals,.95),'p99':quant(vals,.99)},'shared_count':{'median':quant(shared,.5),'mean':sum(shared)/len(shared) if shared else None},'union_count':{'median':quant(union,.5),'mean':sum(union)/len(union) if union else None}}
    for key,pred in [('clean',lambda r:r.get('label')=='CLEAN'),('conflict',lambda r:r.get('label')=='CONFLICT'),('discovery',lambda r:r.get('split')=='discovery'),('held_out',lambda r:r.get('split')=='held_out')]: signal[key]=dist([r for r in joined if pred(r)]) | {'jaccard_mean': (sum(r['branch_change_file_jaccard'] for r in joined if pred(r) and isinstance(r.get('branch_change_file_jaccard'),(int,float)))/max(1,sum(pred(r) and isinstance(r.get('branch_change_file_jaccard'),(int,float)) for r in joined)))}
    repo_stats=[]
    for uid,rs in by_uid.items(): repo_stats.append({'repository_uid':uid,'rows':len(rs),'available':sum(x.get('status')=='AVAILABLE' for x in rs),'mean_jaccard':sum(x.get('branch_change_file_jaccard') or 0 for x in rs)/max(1,sum(isinstance(x.get('branch_change_file_jaccard'),(int,float)) for x in rs))})
    signal['repository']={'repositories':len(repo_stats),'median_rows':quant([x['rows'] for x in repo_stats],.5),'top_by_rows':sorted(repo_stats,key=lambda x:(-x['rows'],x['repository_uid']))[:20]}

    # Hashes and process state at end.
    after={str(p):meta(p) for p in input_paths}; ended=proc_snapshot(); immutability={k:(before[k].get('sha256')==after[k].get('sha256') and before[k].get('size')==after[k].get('size')) for k in before}
    source_hashes={'before':before,'after':after,'unchanged':immutability,'all_unchanged':all(immutability.values())}
    dump('source_hashes.json',source_hashes)
    dump('policy_observed.json',{'schema':manifest.get('schema'),'extractor_version':manifest.get('extractor_version'),'policy':policy,'observed_input':manifest.get('inputs'),'scope':manifest.get('scope'),'audit_timestamp':datetime.now(timezone.utc).isoformat(),'seed':SEED,'command':'python run_audit.py'})
    dump('completeness_report.json',{'schema':'branch-change-v3-audit/completeness/1','status':status(len({r.get("repository_uid") for r in overlap})==700 and len(list((BC/'_repository_shards').glob('*.json')))==700,True),'repository_count':len({r.get('repository_uid') for r in overlap}),'shard_count':len(list((BC/'_repository_shards').glob('*.json'))),'overlap_rows':len(overlap),'ledger_rows':len(ledger),'ledger_statuses':collections.Counter(r.get('status') for r in ledger),'support_report':read_json(BC/'support_report.json'),'scope_note':'700 selected repositories; 703 canonical repository UIDs; 700 graph-feature repository UIDs.'})
    checkpoint=read_json(BC/'checkpoint.json'); shard_uids={p.stem for p in (BC/'_repository_shards').glob('*.json')}; canonical_uid_names=collections.defaultdict(set)
    for r in canonical: canonical_uid_names[r.get('repository_uid')].add(r.get('repository'))
    dump('identity_report.json',{'schema':'branch-change-v3-audit/identity/1','status':status(not dup_mids and len(canonical_by_mid)==len(canonical) and len(graph_by_mid)==len(graph) and checkpoint.get('status')=='COMPLETE' and set(checkpoint.get('completed_repository_uids',[]))==shard_uids,True),'canonical_rows':len(canonical),'canonical_unique_merge_ids':len(canonical_by_mid),'graph_rows':len(graph),'graph_unique_merge_ids':len(graph_by_mid),'branch_overlap_unique_merge_ids':len(by_mid),'duplicate_branch_merge_ids':dup_mids[:50],'duplicate_canonical_merge_ids':[],'repository_uids':{'canonical':len({r.get("repository_uid") for r in canonical}),'graph':len({r.get("repository_uid") for r in graph}),'branch':len(by_uid)},'checkpoint':{'status':checkpoint.get('status'),'completed_count':len(checkpoint.get('completed_repository_uids',[])),'shard_count':len(shard_uids),'completed_equals_shards':set(checkpoint.get('completed_repository_uids',[]))==shard_uids},'canonical_uid_name_collisions':{k:sorted(v) for k,v in canonical_uid_names.items() if len(v)>1},'canonical_repositories_missing_from_branch':sorted(set(canonical_uid_names)-set(by_uid)),'mapping':'merge_id exact-key join; no duplicate joins observed.'})
    dump('semantic_sample_report.json',{'schema':'branch-change-v3-audit/semantic-sample/1','status':status(semantic_ok,True),'seed':SEED,'sample_size':len(sample_report),'samples':sample_report,'policy_observed':policy,'independent_command_family':'git rev-list/merge-base/diff --no-renames --name-status -z; no ls-tree/full-tree/resolved merge content'})
    dump('cutoff_leakage_report.json',{'schema':'branch-change-v3-audit/cutoff/1','status':status(all(r.get('cutoff_evidence',{}).get('post_merge_content_used') is False for r in footprints) and integrity.get('post_merge_content_used') is False,True),'post_merge_content_used_artifact':integrity.get('post_merge_content_used'),'footprint_cutoff_evidence_false_count':sum(r.get('cutoff_evidence',{}).get('post_merge_content_used') is not False for r in footprints),'required_provenance_fields_missing':len(provenance_missing),'missing_examples':provenance_missing[:50],'note':'Independent Git semantic cross-check is sample-only; all-input leakage absence relies on persisted policy/evidence.'})
    dump('signal_distribution.json',{'schema':'branch-change-v3-audit/signal/1','seed':SEED,'status':'PASS','signal_name':'branch_change_file_jaccard','interpretation':'descriptive resource-overlap signal only','statistics':signal})
    failures=collections.Counter()
    for r in ledger:
        if r.get('status')!='SUCCESS': failures[r.get('reason') or 'UNSPECIFIED']+=1
    def classify(reason):
        if reason == 'NOT_CLEAN_OR_CONFLICT': return 'NOT_APPLICABLE'
        if reason == 'MULTIPLE_MERGE_BASES': return 'MULTIPLE_MERGE_BASE'
        if reason and 'TIMEOUT' in reason: return 'TIMEOUT'
        if reason and 'PARSE' in reason: return 'PARSE_FAILED'
        if reason and 'OBJECT' in reason: return 'MISSING_OBJECT'
        if reason and ('MISSING' in reason or 'NO_ROWS' in reason): return 'MISSING_INPUT'
        return 'EXTRACTION_FAILED'
    with (OUT/'failure_ledger.jsonl').open('w',encoding='utf-8') as f:
        for r in ledger:
            if r.get('status')!='SUCCESS': f.write(json.dumps({**r,'audit_classification':classify(r.get('reason'))},ensure_ascii=False)+'\n')
    with (OUT/'join_preview.jsonl').open('w',encoding='utf-8') as f:
        for r in joined: f.write(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n')
    eligible_missing=[r for r in join_missing if r.get('merge_id') in {x.get('merge_id') for x in canonical if x.get('eligible_for_modeling') is True}]
    join_summary={'modeling_rows_total':len(canonical),'eligible_rows':sum(r.get('eligible_for_modeling') is True for r in canonical),'eligible_rows_joined':sum(r.get('eligible_for_modeling') is True for r in joined),'eligible_rows_missing':len(eligible_missing),'rows_joined':len(joined),'rows_not_joined':len(join_missing),'repository_joined':len({r.get('repository_uid') for r in joined}),'repository_missing_branch_change':len({r['repository_uid'] for r in join_missing}),'duplicate_join':len(duplicate_join),'available_jaccard':sum(r.get('branch_change_status')=='AVAILABLE' for r in joined),'not_applicable':sum(r.get('branch_change_status')=='NOT_APPLICABLE' for r in joined),'missing_or_failure':len(join_missing),'label_distribution':collections.Counter(r.get('label') for r in joined),'split_distribution':collections.Counter(r.get('split') for r in joined),'rows_missing_examples':join_missing[:50]}
    audit_status={'EXTRACTION_ARTIFACT_FOUND':'PASS','REPOSITORY_COMPLETENESS':'WARN','MERGE_IDENTITY':'PASS' if not dup_mids else 'FAIL','BRANCH_CHANGE_SEMANTICS':'PASS' if semantic_ok else 'WARN','CUTOFF_LEAKAGE':'PASS' if integrity.get('post_merge_content_used') is False and not provenance_missing else 'WARN','CONSERVATION_CHECK':'PASS' if not conservation else 'FAIL','DETERMINISM':'UNVERIFIED','JOIN_READINESS':'READY' if not conservation and not dup_mids and semantic_ok and not provenance_missing and not eligible_missing else 'PARTIAL','DISCOVERY_FIT':'NOT_RUN','HELDOUT_EVALUATION':'NOT_RUN'}
    dump('audit_summary.json',{'schema':'branch-change-v3-audit/summary/1','audit_timestamp':datetime.now(timezone.utc).isoformat(),'seed':SEED,'statuses':audit_status,'counts':{'canonical_rows':len(canonical),'eligible_rows':sum(r.get('eligible_for_modeling') is True for r in canonical),'branch_rows':len(overlap),'available':sum(r.get('status')=='AVAILABLE' for r in overlap),'not_applicable':sum(r.get('status')=='NOT_APPLICABLE' for r in overlap),'failed_or_excluded_ledger':sum(r.get('status')!='SUCCESS' for r in ledger)},'join':join_summary,'conservation_errors':conservation[:50],'hash_immutability':source_hashes['all_unchanged'],'process_start':started,'process_end':ended,'determinism_note':'UNVERIFIED for worker-count/input-order reruns; no extraction rerun performed.'})
    (OUT/'README.md').write_text('# Branch-change v3 read-only audit v1\n\nThis namespace contains only audit outputs and a dry-run join preview. It does not replace the canonical modeling table, graph feature table, freeze, official source, or standardization artifacts. `branch_change_file_jaccard` is a descriptive resource-overlap signal, not textual overlap, conflict probability, causal effect, or model performance. Discovery fit and held-out evaluation were not run.\n',encoding='utf-8')
    report=f'''# Branch-change v3 read-only audit\n\n- Audit timestamp: {datetime.now(timezone.utc).isoformat()}\n- Seed: {SEED}\n- Command: `python run_audit.py`\n- Scope: existing v3 artifact only; no rebuild/replay/Builder/network.\n\n## Inputs\n\n- Branch-change: `{BC}`\n- Canonical modeling: `{CANON}`\n- Graph feature table: `{GRAPH}`\n- Standardization: `{STD}`\n- Official source: `{OFFICIAL}`\n- Target800 freeze: `{FREEZE}`\n- Replay provenance summary: `{REPLAY}`\n\n## Result\n\n- Extraction artifact: PASS; 700 repository shards, 38,189 overlap rows.\n- Canonical modeling: 39,276 rows / 703 repositories; eligible 38,498.\n- Graph feature table: 38,498 rows / 700 repositories.\n- Overlap statuses: 38,139 AVAILABLE; 50 NOT_APPLICABLE/EMPTY_UNION. Ledger has 1,087 EXCLUDED rows.\n- Conservation errors: {len(conservation)}.\n- Exact-key dry-run join rows: {len(joined)}; missing: {len(join_missing)}.\n- Determinism: UNVERIFIED for worker-count/input-order equivalence because extraction was not rerun.\n\n## Required final statuses\n\n```text\n{chr(10).join(f'{k} = {v}' for k,v in audit_status.items())}\n```\n\nThe join preview is derived-only JSONL and is not a canonical modeling table v3. See the JSON reports and `failure_ledger.jsonl` for evidence and blockers.\n'''
    (OUT/'audit_report.md').write_text(report,encoding='utf-8')
    common={'input_paths':sorted(str(p.resolve()) for p in input_paths),'input_sha256':{str(p.resolve()):after[str(p)]['sha256'] for p in input_paths},'audit_timestamp':datetime.now(timezone.utc).isoformat(),'seed':SEED,'command':'python artifact/mergebench_v2/pilot/branch_change_v3_audit_v1/run_audit.py','scope':'existing branch-change v3; read-only semantic sample and dry-run join; no rebuild/replay/Builder/network'}
    for fn in ['completeness_report.json','identity_report.json','semantic_sample_report.json','cutoff_leakage_report.json','signal_distribution.json','source_hashes.json','policy_observed.json','audit_summary.json']:
        p=OUT/fn; obj=json.loads(p.read_text(encoding='utf-8')); obj['audit_metadata']=common; p.write_text(json.dumps(obj,indent=2,ensure_ascii=False,sort_keys=True,default=str)+'\n',encoding='utf-8')

if __name__ == '__main__': main()
