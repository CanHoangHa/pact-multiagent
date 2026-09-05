from __future__ import annotations

import csv, json, tarfile, urllib.request
from collections import Counter, defaultdict
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq

ROOT=Path('mergebench_v2'); CSV_DIR=ROOT/'01_candidate_provenance'; SOURCE=ROOT/'00_source'/'official_cases.parquet'; ARCHIVE=ROOT/'00_source'/'merges.tar.gz'
SHA='75efa749a7afb9612d0689dd4abe88a037de140d'
FILES=[
 ('c','builder_input_repos_reaper_C_0_1000.csv','build_dataset_c.sh',100,100,'reaper'),('cpp','builder_input_repos_reaper_C++_0_1000.csv','build_dataset_cpp.sh',100,100,'reaper'),('csharp','builder_input_repos_reaper_C#_0_1000.csv','build_dataset_csharp.sh',10,100,'reaper'),('go','builder_input_repos_github_Go_0_1000.csv','build_dataset_go.sh',5,100,'github'),('javascript','builder_input_repos_github_Javascript_0_1000.csv','build_dataset_javascript.sh',12,100,'github'),('typescript','builder_input_repos_github_Typescript_0_1000.csv','build_dataset_typescript.sh',9,100,'github'),('java','builder_input_repos_reaper_Java_0_1000.csv','build_dataset_reaper_java_train.sh',100,100,'reaper'),('java','builder_input_repos_reaper_Java_1000_1200.csv','build_dataset_reaper_java.sh',100,100,'reaper'),('php','builder_input_repos_reaper_PHP_0_1000.csv','build_dataset_php.sh',100,100,'reaper'),('python','builder_input_repos_reaper_Python_0_1000.csv','build_dataset_python.sh',9,100,'reaper'),('ruby','builder_input_repos_reaper_Ruby_0_1000.csv','build_dataset_ruby.sh',20,100,'reaper'),('rust','builder_input_repos_github_Rust_0_1000.csv','build_dataset_rust.sh',6,100,'github')]
PARTS={'c':'repos_reaper_c','cpp':'repos_reaper_cpp','csharp':'repos_reaper_csharp','go':'repos_github_go','javascript':'repos_github_javascript','typescript':'repos_github_typescript','php':'repos_reaper_php','python':'repos_reaper_python','ruby':'repos_reaper_ruby','rust':'repos_github_rust'}

def norm(v):
 v=str(v).strip().lower()
 for p in ('https://github.com/','http://github.com/','git@github.com:'):
  if v.startswith(p): v=v[len(p):]
 return v.removesuffix('.git').strip('/')

def write(rows,path):
 if not rows: pq.write_table(pa.table({'empty':pa.array([],type=pa.string())}),path); return
 pq.write_table(pa.table({k:pa.array([r.get(k) for r in rows]) for k in rows[0]}),path,compression='zstd')

def run():
 out=ROOT/'audits'/'release_input_scope_001'; out.mkdir(parents=True,exist_ok=True)
 with tarfile.open(ARCHIVE) as t: parts={n.split('/')[1] for n in t.getnames() if n.startswith('merges/') and len(n.split('/'))>1}
 source=pq.read_table(SOURCE).to_pylist(); counts=Counter(r['language'] for r in source); splitcounts=Counter((r['language'],r['split']) for r in source); selected=[]; classes=[]; bylang=defaultdict(set)
 for lang,file,script,maxm,maxb,kind in FILES:
  local_path=CSV_DIR/file
  raw_bytes=local_path.read_bytes()
  origin=str(local_path)
  if raw_bytes.startswith(b'404: Not Found'):
   remote_name=file.removeprefix('builder_input_')
   remote='https://raw.githubusercontent.com/benedikt-schesch/Merge-Bench-Builder/'+SHA+'/input_data/'+remote_name.replace('#','%23')
   raw_bytes=urllib.request.urlopen(remote,timeout=30).read(); origin=remote
  rows=list(csv.DictReader(raw_bytes.decode('utf-8-sig').splitlines()))
  start=1000 if '1000_1200' in file else 0; part=PARTS[lang] if lang!='java' else ('repos_reaper_java_train' if start==0 else 'repos_reaper_java'); repos=[norm(r['repository']) for r in rows]
  classes.append({'path':str(local_path),'source_origin':origin,'file':file,'language':lang,'source_kind':kind,'raw_rows':len(rows),'unique_repositories':len(set(repos)),'official_output_partition':part,'output_in_release':part in parts,'build_all_active_at_pinned_commit':file in {'builder_input_repos_reaper_C#_0_1000.csv','builder_input_repos_github_Javascript_0_1000.csv'},'classification':'USED_BY_OFFICIAL_RELEASE' if part in parts else 'UNKNOWN','sampling':'direct CSV; no wrapper sampling' if kind=='github' else 'language filter; numeric stars; drop NaN; descending stars; iloc slice','sample_size':len(rows),'sample_start':start,'seed':None,'max_num_merges':maxm,'max_branches':maxb,'test_size':0.2 if 'reaper_java' in script else 1.0,'official_build_script':'dataset_build_scripts/'+script,'official_train_cases':splitcounts.get((lang,'train'),0),'official_test_cases':splitcounts.get((lang,'test'),0)})
  for i,r in enumerate(rows):
   nr=norm(r['repository']); bylang[lang].add(nr); selected.append({'language':lang,'repository':r['repository'],'normalized_repository':nr,'source_csv':file,'selection_rank':start+i,'selection_method':'input order; reaper top-stars slice' if kind=='reaper' else 'input order','official_build_script':'dataset_build_scripts/'+script,'candidate_scope_version':'release-input-scope-001'})
 groups=defaultdict(list)
 for r in selected: groups[r['normalized_repository']].append(r)
 union=[{'normalized_repository':k,'repository':v[0]['repository'],'language_inputs':'|'.join(sorted({x['language'] for x in v})),'source_csv':'|'.join(sorted({x['source_csv'] for x in v})),'input_row_count':len(v)} for k,v in sorted(groups.items())]
 overlap=[]; langs=sorted(bylang)
 for i,a in enumerate(langs):
  for b in langs[i+1:]: overlap.append({'language_a':a,'language_b':b,'overlap_count':len(bylang[a]&bylang[b]),'repositories':'|'.join(sorted(bylang[a]&bylang[b]))})
 langrows=[{'language':l,'official_cases':counts.get(l,0),'input_repositories':len(bylang[l]),'cases_per_input_repo_upper_level_ratio':counts.get(l,0)/len(bylang[l]) if bylang[l] else None} for l in langs]
 write(classes,out/'input_csv_classification.parquet'); write(selected,out/'selected_repositories_by_language.parquet'); write(union,out/'global_repository_union.parquet'); write(overlap,out/'repository_overlap.parquet'); write(langrows,out/'language_scope.parquet'); write([{'language':r['language'],'official_cases':counts.get(r['language'],0),**r} for r in classes],out/'release_language_counts.parquet')
 raw=len(selected); unique=len(union); recipe={'builder_repository':'benedikt-schesch/Merge-Bench-Builder','builder_commit':SHA,'call_graph':['build_all_datasets.sh','build_dataset_<language>.sh','build_dataset.sh','get_conflict_files.py','find_merges.py','extract_conflict_blocks.py','metrics_conflict_blocks.py','build_dataset.py'],'build_all_default_active':['build_dataset_csharp.sh'],'archive_partitions':sorted(parts),'archive_evidence':'merges.tar.gz member prefixes','sampling':{'reaper':'language filter; numeric stars; drop NaN; descending sort; iloc slice; no random seed','github':'direct input CSV'},'semantic_note':'Pinned build_all enables only C#, while official archive contains all listed partitions; archive proves release representation, not one single invocation.'}
 summary={'naive_metadata_universe':10200,'official_archive_partitions':sorted(parts),'official_selected_rows':raw,'official_unique_repository_candidates':unique,'difference_from_naive':unique-10200,'cross_language_duplicate_rows':raw-unique,'duplicate_factor':raw/unique,'csv_count':len(classes),'deterministic_sampling_reproduced':'PARTIAL','scope_verdict':'RELEASE_SCOPE_INCONCLUSIVE','note':'Pinned remote C# input repaired the prior local omission, yielding 11,180 unique candidates. Exact one-invocation provenance remains inconclusive because pinned build_all enables only C# while the release archive contains all 12 partition outputs.'}
 (out/'build_recipe.json').write_text(json.dumps(recipe,indent=2)+'\n',encoding='utf-8'); (out/'scope_summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
 sec=603.3/5; est={}
 for slots in (1,2,4):
  h=unique*sec/slots/3600; est[str(slots)]={'idealized_hours':h,'conservative_1_5x_hours':h*1.5,'high_overhead_2x_hours':h*2}
 (out/'eta_estimate.json').write_text(json.dumps({'basis':'5 repositories, 603.3 seconds, discovery smoke only','candidate_repositories':unique,'estimates':est,'matched_case_enrichment_excluded':True},indent=2)+'\n',encoding='utf-8'); return summary

if __name__=='__main__': print(json.dumps(run(),indent=2))
