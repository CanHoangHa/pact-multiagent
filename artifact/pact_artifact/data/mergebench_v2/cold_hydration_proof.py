from __future__ import annotations

import hashlib, json, os, subprocess, time
from dataclasses import asdict
from pathlib import Path

import pyarrow.parquet as pq

from .hydration import _present, ensure_required_blob, read_blob
from .smoke_runner import _reproduce
from .streaming import BuilderMerge, StreamingBuilderAdapter

REPOSITORY = "mitsuhiko/flask"
LANGUAGE = "python"
MERGE = "36f659b82b9079ec8492c1b52a0c0b058ebdf2eb"
PARENT_1 = "7e1db5978c3c7aedcb43d7e2036edc85b0a22a6b"
PARENT_2 = "75461c1467bbb2d83ee787bb13f4a338a4b8ad3e"
FILE = "flask.py"

def run(root: Path) -> dict:
    root=root.resolve(); uid=hashlib.sha256(REPOSITORY.encode()).hexdigest()[:24]
    repo=(root/'cache'/'git'/uid).resolve(); work=(root/'cache'/'worktrees'/'cold_hydration_proof_001'/uid).resolve(); out=(root/'audits'/'cold_hydration_proof_001').resolve(); out.mkdir(parents=True,exist_ok=True)
    started=time.monotonic(); deadline=started+600
    def cmd(args,cwd=None,env=None):
        p=subprocess.run(args,cwd=cwd,text=True,capture_output=True,env=env,timeout=max(1,int(deadline-time.monotonic())),check=False)
        return {'code':p.returncode,'stdout':p.stdout[-4000:],'stderr':p.stderr[-4000:]}
    if repo.exists(): raise RuntimeError(f"cold cache violation: {repo}")
    clone=cmd(['git','clone','--filter=blob:none','--no-tags',f'https://github.com/{REPOSITORY}.git',str(repo)])
    if clone['code']!=0: raise RuntimeError('clone failed: '+clone['stderr'])
    fetch=cmd(['git','-C',str(repo),'fetch','--no-tags','origin',MERGE,PARENT_1,PARENT_2])
    if fetch['code']!=0: raise RuntimeError('targeted commit fetch failed: '+fetch['stderr'])
    tree=subprocess.check_output(['git','ls-tree','-r',MERGE,'--',FILE],cwd=repo,text=True).split(); oid=tree[2]
    before=_present(repo,oid)
    config=cmd(['git','config','--get-regexp',r'^remote\.origin\.(promisor|partialclonefilter)$'],repo)
    evidence={'repository':REPOSITORY,'merge_commit':MERGE,'parent_1':PARENT_1,'parent_2':PARENT_2,'conflicted_file':FILE,'repo_absolute':repo.is_absolute(),'worktree_root_absolute':work.is_absolute(),'git_version':subprocess.check_output(['git','--version'],text=True).strip(),'partial_clone_filter':'blob:none','promisor_config':config['stdout'],'GIT_NO_LAZY_FETCH':os.environ.get('GIT_NO_LAZY_FETCH'),'tree_entry_oid':oid,'blob_initially_local':before,'clone':clone,'targeted_fetch':fetch}
    if before: evidence['status']='FAIL_BLOB_NOT_COLD'; (out/'proof.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8'); return evidence
    result_blob=ensure_required_blob(repo,MERGE,FILE)
    evidence['hydration']=asdict(result_blob); evidence['blob_after_hydration']=_present(repo,oid)
    if not result_blob.retrieved or not evidence['blob_after_hydration'] or not result_blob.level or result_blob.level<=0:
        evidence['status']='FAIL_TARGETED_HYDRATION'; (out/'proof.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8'); return evidence
    shown=read_blob(repo,oid); shown2=read_blob(repo,oid)
    evidence.update({'git_show_succeeds':True,'blob_bytes':len(shown),'blob_sha256':hashlib.sha256(shown).hexdigest(),'repeated_read_idempotent':shown==shown2})
    blocks,results=_reproduce(repo,REPOSITORY,LANGUAGE,[{'repository':REPOSITORY,'merge_commit':MERGE,'parent_1':PARENT_1,'parent_2':PARENT_2}],work,deadline)
    generated=StreamingBuilderAdapter().process_repository([BuilderMerge(REPOSITORY,MERGE,PARENT_1,PARENT_2)],blocks)
    evidence.update({'reproduction':results,'conflict_blocks':len(blocks),'question_answer_generated':len(generated)==len(blocks),'conflict_sha256':[x['conflict_sha256'] for x in generated],'resolved_sha256':[x['resolved_sha256'] for x in generated],'status':'PASS' if blocks and len(generated)==len(blocks) else 'FAIL_NO_BLOCK'})
    (out/'proof.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8'); return evidence

if __name__=='__main__': print(json.dumps(run(Path('mergebench_v2')),indent=2))
