import json, re, hashlib
from pathlib import Path

R=Path(__file__).parent
P=json.loads((R.parent/'mergebench_v2/audits/replay_6repos_v3/repositories/0003_gin-gonic_gin.json').read_text(encoding='utf-8'))
run=R/'linux_confirmation_20c'
def core(s):
    m=re.search(r'<<<<<<<[^\n]*\n(.*?)\n=======\n(.*?)\n>>>>>>>[^\n]*\n?',s,re.S)
    return (m.group(1),m.group(2)) if m else ('','')
pb={}
for x in P['builder_records']: pb.setdefault((x['merge_commit'],x['conflicted_file']),[]).append(x)
rows=[]
for s in sorted((run/'raw/conflict_files').glob('*.provenance.json')):
    m=json.loads(s.read_text()); key=(m['merge_commit'],m['original_file_path']); pr=pb.get(key,[])
    raw=(run/'raw/conflict_files'/f"{m['conflict_artifact_id']}.conflict").read_text(encoding='utf-8')
    blocks=sorted((run/'conflict_blocks').glob(m['conflict_artifact_id']+'-*.conflict'))
    bc=[core(raw)]; pc=[core(x['conflict_content']) for x in pr]
    qas=[]
    for i,b in enumerate(blocks):
        c=b.read_text(encoding='utf-8'); rp=b.with_name(b.name.replace('.conflict','.resolved_conflict')); a=rp.read_text(encoding='utf-8') if rp.exists() else ''
        q=(pr[i]['question'].split('```')[0]+'```go\n'+c+'\n```') if i<len(pr) else ''
        fp=hashlib.sha256((q+'\0'+a).encode()).hexdigest(); z=pr[i] if i<len(pr) else {}
        qas.append({'file':b.name,'question_match':q==z.get('question'),'answer_match':a==z.get('answer'),'qa_fingerprint_match':fp==z.get('question_answer_fingerprint'),'builder_official':'NO_MATCH','pact_official':z.get('mapping_status','MISSING'),'resolved_contained':bool(a and a in z.get('resolved_content',''))})
    rows.append({'repository':m['repository'],'merge_commit':m['merge_commit'],'parent_1':m['parent_1'],'parent_2':m['parent_2'],'original_file_path':m['original_file_path'],'replay_exit_code':m['replay_exit_code'],'replay_verified':m['replay_verified'],'conflict_content_match':sorted(bc)==sorted(pc),'resolved_snippet_match':any(x['answer_match'] for x in qas),'resolved_containment_match':all(x['resolved_contained'] for x in qas) if qas else False,'qa_fingerprint_match':all(x['qa_fingerprint_match'] for x in qas) if qas else False,'blocks':qas})
S={'same_merges_compared':len(rows),'conflict_content_match':sum(x['conflict_content_match'] for x in rows),'resolved_snippet_match':sum(x['resolved_snippet_match'] for x in rows),'qa_fingerprint_match':sum(x['qa_fingerprint_match'] for x in rows),'builder_official_match':{'exact_unique':0,'ambiguous':0,'no_match':sum(len(x['blocks']) for x in rows)},'pact_official_match':{'exact_unique':0,'ambiguous':0,'no_match':sum(x.get('mapping_status')=='NO_OFFICIAL_MATCH' for x in P['builder_records'] if x['merge_commit'] in {r['merge_commit'] for r in rows})},'records':rows}
(R/'linux_confirmation_summary.json').write_text(json.dumps(S,indent=2),encoding='utf-8'); print(json.dumps(S,indent=2))
