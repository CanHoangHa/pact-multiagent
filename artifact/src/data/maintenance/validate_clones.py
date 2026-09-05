from __future__ import annotations
import argparse, json, subprocess
from pathlib import Path
import pyarrow.parquet as pq
from ..common import utc_now, write_json

def git(path: str, *args: str) -> str:
    p = subprocess.run(['git','-C',path,*args], text=True, capture_output=True)
    if p.returncode: raise RuntimeError(p.stderr.strip() or 'git failed')
    return p.stdout.strip()

def main() -> None:
    p=argparse.ArgumentParser(); p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[3]); root=p.parse_args().root
    rows=pq.ParquetFile(root/'data/metadata/resolved_python_original_repositories.parquet').read().to_pylist()
    checks=[]
    for r in rows:
        item={'repository_id':r['repository_id'],'local_path':r['local_path'],'full_commit':r['full_commit']}
        try:
            head=git(r['local_path'],'rev-parse','HEAD'); shallow=git(r['local_path'],'rev-parse','--is-shallow-repository')
            resolved=git(r['local_path'],'rev-parse',r['full_commit']+'^{commit}')
            count=int(git(r['local_path'],'rev-list','--count','--all'))
            remote=git(r['local_path'],'remote','get-url','origin')
            item.update(head=head, resolved_commit=resolved, shallow=(shallow.lower()=='true'), history_commit_count=count, remote=remote,
                        passed=head==r['full_commit'] and resolved==r['full_commit'] and shallow.lower()=='false' and count>0)
        except Exception as exc: item.update(passed=False,error=str(exc))
        checks.append(item)
    failures=[x for x in checks if not x['passed']]
    out={'manifest_schema':'pact.dataset-manifest/v1','created_at':utc_now(),'clone_mode':'full original repository history; no shallow clone; no blob filter',
         'repositories_checked':len(checks),'passed':len(checks)-len(failures),'failed':len(failures),'all_checks_pass':not failures,'failures':failures}
    write_json(root/'data/metadata/clone_audit.json',out); print(json.dumps(out,indent=2))

if __name__=='__main__': main()
