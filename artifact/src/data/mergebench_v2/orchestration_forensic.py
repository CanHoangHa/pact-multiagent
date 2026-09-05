from __future__ import annotations
import json, tarfile
from collections import Counter
from pathlib import Path
import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

ROOT=Path('mergebench_v2'); OUT=ROOT/'audits'/'orchestration_forensic_001'; SRC=ROOT/'00_source'/'official_cases.parquet'; ARCH=ROOT/'00_source'/'merges.tar.gz'
SHA='75efa749a7afb9612d0689dd4abe88a037de140d'
PARTS=[('c','repos_reaper_c','build_dataset_c.sh','repos_reaper_C_0_1000.csv',100,100),('cpp','repos_reaper_cpp','build_dataset_cpp.sh','repos_reaper_C++_0_1000.csv',100,100),('csharp','repos_reaper_csharp','build_dataset_csharp.sh','repos_reaper_C#_0_1000.csv',10,100),('go','repos_github_go','build_dataset_go.sh','repos_github_Go_0_1000.csv',5,100),('javascript','repos_github_javascript','build_dataset_javascript.sh','repos_github_Javascript_0_1000.csv',12,100),('typescript','repos_github_typescript','build_dataset_typescript.sh','repos_github_Typescript_0_1000.csv',9,100),('java','repos_reaper_java_train','build_dataset_reaper_java_train.sh','repos_reaper_Java_0_1000.csv',100,100),('java','repos_reaper_java','build_dataset_reaper_java.sh','repos_reaper_Java_1000_1200.csv',100,100),('php','repos_reaper_php','build_dataset_php.sh','repos_reaper_PHP_0_1000.csv',100,100),('python','repos_reaper_python','build_dataset_python.sh','repos_reaper_Python_0_1000.csv',9,100),('ruby','repos_reaper_ruby','build_dataset_ruby.sh','repos_reaper_Ruby_0_1000.csv',20,100),('rust','repos_github_rust','build_dataset_rust.sh','repos_github_Rust_0_1000.csv',6,100)]
def write(rows,path):
 pq.write_table(pa.table({k:pa.array([r.get(k) for r in rows]) for k in rows[0]}),path,compression='zstd')
def run():
 OUT.mkdir(parents=True,exist_ok=True); src=pq.read_table(SRC).to_pylist(); counts=Counter((r['language'],r['split']) for r in src); members={}
 with tarfile.open(ARCH) as t:
  for n in t.getnames():
   if n.endswith('/data-00000-of-00001.arrow'):
    b=t.extractfile(n).read()
    try: members[n]=ipc.open_stream(pa.py_buffer(b)).read_all().num_rows
    except Exception: members[n]=ipc.open_file(pa.py_buffer(b)).read_all().num_rows
 rows=[]
 for lang,part,script,csvname,maxm,maxb in PARTS:
  pre='merges/'+part+'/dataset'; tr=sum(v for k,v in members.items() if k.startswith(pre+'/train/')); te=sum(v for k,v in members.items() if k.startswith(pre+'/test/'))
  rows.append({'language':lang,'archive_partition':part,'likely_build_script':'dataset_build_scripts/'+script,'exact_input_csv':'input_data/'+csvname,'local_audit_input':'mergebench_v2/01_candidate_provenance/builder_input_'+csvname,'invocation_evidence':'archive partition matches wrapper output directory and pinned wrapper input; no execution log found','confidence':'STRONG_INFERENCE','input_repo_count':200 if '1000_1200' in csvname else 1000,'contributing_repo_count':None,'official_train_cases':tr,'official_test_cases':te,'archive_train_rows':tr,'archive_test_rows':te,'build_all_enabled_at_pinned_commit':script=='build_dataset_csharp.sh','max_num_merges':maxm,'max_branches':maxb,'test_size':'0.2 default' if script.startswith('build_dataset_reaper_java') else '1.0 wrapper override'})
 write(rows,OUT/'partition_orchestration.parquet')
 recipe={'builder_commit':SHA,'pinned_build_all_enabled':['build_dataset_csharp.sh'],'pinned_build_all_disabled':['all other 11 wrappers'],'call_graph':['language wrapper','build_dataset.sh','get_conflict_files.py','find_merges.py','extract_conflict_blocks.py','metrics_conflict_blocks.py','build_dataset.py'],'archive_evidence':'12 matching archive output partitions','exact_invocation':'UNKNOWN','likely_execution_model':'individual language wrapper invocations or an older/temporarily uncommented build_all variant'}
 (OUT/'build_recipe.json').write_text(json.dumps(recipe,indent=2)+'\n',encoding='utf-8'); (OUT/'orchestration_summary.json').write_text(json.dumps({'archive_partitions':12,'exact_orchestration':'UNKNOWN','reason':'pinned build_all enables only C#, but archive contains 12 partitions; no committed execution transcript found','contributing_repo_counts_recoverable':False,'verdict':'ORCHESTRATION_UNKNOWN'},indent=2)+'\n',encoding='utf-8'); return {'partitions':12,'verdict':'ORCHESTRATION_UNKNOWN'}
if __name__=='__main__': print(json.dumps(run(),indent=2))
