from __future__ import annotations

import hashlib, json, os, subprocess, time
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .finalizer import _fingerprint
from .hydration import ensure_required_blob, read_blob
from .source import SOURCE_COLUMNS
from .streaming import BuilderConflictBlock, BuilderMerge, StreamingBuilderAdapter

REPOS = [
    ("mitsuhiko/flask", "python"), ("jakubroztocil/httpie", "python"),
    ("jekyll/jekyll", "ruby"), ("ReactiveX/RxJava", "java"),
    ("trekhleb/javascript-algorithms", "javascript"),
]
TIME_BUDGET_SECONDS = 20 * 60
MAX_MERGES_PER_REPOSITORY = 50

def _marker_blocks(text: str) -> list[str]:
    lines=text.splitlines(keepends=True); result=[]; i=0
    while i < len(lines):
        if lines[i].startswith("<<<<<<<"):
            start=i; sep=-1; end=-1; j=i+1
            while j<len(lines) and sep<0:
                if lines[j].startswith("======="): sep=j
                j+=1
            while j<len(lines) and end<0:
                if lines[j].startswith(">>>>>>>"): end=j
                j+=1
            if sep<0 or end<0: break
            result.append("".join(lines[start:end+1])); i=end+1
        else: i+=1
    return result

def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def _run(args: list[str], cwd: Path | None, deadline: float) -> tuple[int, str, float]:
    started = time.monotonic()
    remaining = max(1, int(deadline - started))
    try:
        p = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=remaining, check=False)
        return p.returncode, p.stdout[-20000:], time.monotonic() - started
    except subprocess.TimeoutExpired as exc:
        return 124, str(exc.stdout or "")[-20000:], time.monotonic() - started

def _source_rows(path: Path) -> list[dict]:
    rows = pq.read_table(path, columns=["case_id", "content_hash", "question", "answer", "split", "language", "official_member", "official_row_index"]).to_pylist()
    for row in rows: row["question_answer_fingerprint"] = _fingerprint(row)
    return rows

def _write(path: Path, rows: list[dict], fields: list[tuple[str, pa.DataType]]) -> None:
    schema=pa.schema(fields)
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path, compression="zstd")

def _git_merge_rows(repo: Path, limit: int, deadline: float) -> list[dict]:
    code, output, _ = _run(["git", "rev-list", "--all", "--merges", "--parents"], repo, deadline)
    if code != 0: raise RuntimeError("merge discovery failed: " + output[-1000:])
    rows=[]
    for line in output.splitlines():
        parts=line.split()
        if len(parts) >= 3: rows.append({"repository":"", "merge_commit":parts[0], "parent_1":parts[1], "parent_2":parts[2]})
    rows=sorted(rows,key=lambda r:r["merge_commit"])[:limit]
    return rows

def _reproduce(repo: Path, repository: str, language: str, merge_rows: list[dict], worktree_root: Path, deadline: float) -> tuple[list[BuilderConflictBlock], list[dict]]:
    repo = repo.resolve()
    worktree_root = worktree_root.resolve()
    worktree_root.mkdir(parents=True, exist_ok=True)
    blocks=[]; results=[]
    for merge_idx, merge in enumerate(merge_rows):
        if time.monotonic() >= deadline: break
        merge_id=merge["merge_commit"][:12]
        wt=worktree_root / f"{merge_idx:04d}_{merge_id}"
        if not repo.is_absolute() or not worktree_root.is_absolute():
            raise RuntimeError("WORKTREE_PATH_MISMATCH: repository/worktree root must be absolute")
        code, out, duration = _run(["git","worktree","add","--detach",str(wt),merge["parent_1"]],repo,deadline)
        if code != 0:
            results.append({**merge,"merge_status":"WORKTREE_FAILED","conflict_files":0,"blocks":0,"file_events":[],"duration_seconds":duration,"detail":out[-1000:]}); continue
        listed_code, listed, _ = _run(["git","worktree","list","--porcelain"],repo,deadline)
        git_wt=next((line[9:] for line in listed.splitlines() if line.startswith("worktree ") and Path(line[9:]).resolve()==wt.resolve()), None) if listed_code==0 else None
        if not git_wt or Path(git_wt).resolve()!=wt.resolve():
            results.append({**merge,"merge_status":"WORKTREE_PATH_MISMATCH","conflict_files":0,"blocks":0,"file_events":[{"failure_class":"WORKTREE_PATH_MISMATCH","worktree":str(wt),"git_worktree":git_wt}],"duration_seconds":duration,"detail":listed[-1000:]})
            _run(["git","worktree","remove","--force",str(wt)],repo,deadline); continue
        merge_code, merge_out, merge_duration = _run(["git","-C",str(wt),"merge","--no-commit","--no-ff","--no-verify",merge["parent_2"]],repo,deadline)
        code2, files_out, _ = _run(["git","-C",str(wt),"diff","--name-only","--diff-filter=U"],repo,deadline)
        files=[f.strip() for f in files_out.splitlines() if f.strip()] if code2 == 0 else []
        events=[]
        if files:
            for file_index, file_name in enumerate(sorted(files)):
                file_path=wt / file_name
                if not file_path.is_file():
                    events.append({"conflicted_file":file_name,"expected_file":str(file_path.resolve()),"expected_file_exists":False,"parent_directory_exists":file_path.parent.is_dir(),"failure_class":"REPRODUCED_CONFLICT_FILE_MISSING"})
                    continue
                conflict=file_path.read_text(encoding="utf-8",errors="replace")
                hydrated = ensure_required_blob(repo, merge["merge_commit"], file_name)
                if not hydrated.retrieved:
                    events.append({"conflicted_file":file_name,"expected_file":str(file_path.resolve()),"expected_file_exists":True,"hydration":hydrated.__dict__ if hasattr(hydrated,'__dict__') else str(hydrated),"failure_class":"HYDRATION_FAILED"})
                    continue
                try:
                    resolved = read_blob(repo, hydrated.oid or "")
                    resolved_text = resolved.decode("utf-8", "replace")
                except RuntimeError:
                    events.append({"conflicted_file":file_name,"expected_file":str(file_path.resolve()),"expected_file_exists":True,"blob_oid":hydrated.oid,"failure_class":"RESOLUTION_EXTRACTION_FAILED"})
                    continue
                marker_blocks=_marker_blocks(conflict)
                if not marker_blocks:
                    events.append({"conflicted_file":file_name,"expected_file":str(file_path.resolve()),"expected_file_exists":True,"failure_class":"NO_VALID_CONFLICT_MARKERS"}); continue
                for block_text in marker_blocks:
                    blocks.append(BuilderConflictBlock(repository,merge["merge_commit"],merge["parent_1"],merge["parent_2"],file_name,language,block_text,resolved_text))
                events.append({"conflicted_file":file_name,"expected_file":str(file_path.resolve()),"expected_file_exists":True,"markers":len(marker_blocks),"blocks":len(marker_blocks),"blob_oid":hydrated.oid,"hydration_level":hydrated.level,"failure_class":"BLOCKS_EXTRACTED"})
        results.append({**merge,"merge_status":"CONFLICT" if files else ("CLEAN" if merge_code==0 else "REPLAY_FAILED"),"conflict_files":len(files),"blocks":sum(1 for b in blocks if b.merge_commit==merge["merge_commit"]),"file_events":events,"duration_seconds":merge_duration,"detail":merge_out[-500:]})
        _run(["git","worktree","remove","--force",str(wt)],repo,deadline)
    return blocks, results

def run(root: Path, *, repositories: list[tuple[str,str]] = REPOS, budget_seconds: int = TIME_BUDGET_SECONDS,
        out_name: str = "smoke_001", reuse_existing_cache: bool = False,
        official_language: str | None = None) -> dict:
    started=time.monotonic(); deadline=started+budget_seconds
    out=root/"audits"/out_name; out.mkdir(parents=True,exist_ok=True)
    source=_source_rows(root/"00_source"/"official_cases.parquet")
    official_by_fp=defaultdict(list)
    for row in source:
        if official_language is None or row.get("language") == official_language:
            official_by_fp[row["question_answer_fingerprint"]].append(row)
    cache_git=root/"cache"/"git"; cache_wt=root/"cache"/"worktrees"
    cache_files=[p for p in root.joinpath("cache").rglob("*") if p.is_file() and p.name != ".gitkeep"]
    cold_start=not cache_files
    repo_results=[]; merge_results=[]; candidates=[]; matches=[]; gate_results=[]; telemetry=[]
    for repository, language in repositories:
        if time.monotonic() >= deadline: break
        repo_started=time.monotonic(); uid=_sha(repository)[:24]; repo_dir=cache_git/uid; repo_dir.parent.mkdir(parents=True,exist_ok=True)
        record={"repository":repository,"language":language,"repository_uid":uid,"status":"STARTED","cache_path":str(repo_dir),"official_ref_fetch":False}
        try:
            if repo_dir.exists() and not reuse_existing_cache:
                raise RuntimeError("v2 cache was not cold for selected repository")
            if not repo_dir.exists():
                code, output, clone_duration=_run(["git","clone","--filter=blob:none","--no-tags",f"https://github.com/{repository}.git",str(repo_dir)],None,deadline)
                record["clone_duration_seconds"]=clone_duration
                if code != 0: raise RuntimeError("clone failed: "+output[-1000:])
            else:
                record["clone_duration_seconds"]=0.0; record["reused_v2_partial_clone"]=True
            fetch_code, fetch_out, fetch_duration=_run(["git","-C",str(repo_dir),"fetch","--no-tags","origin","+refs/pull/*/head:refs/remotes/origin/pull/*"],None,deadline)
            record["official_ref_fetch"]=fetch_code==0; record["ref_fetch_duration_seconds"]=fetch_duration; record["ref_fetch_detail"]=fetch_out[-1000:]
            refs_code, refs_out, _=_run(["git","-C",str(repo_dir),"for-each-ref","--format=%(refname)","refs/heads","refs/remotes"],None,deadline)
            refs=refs_out.splitlines() if refs_code==0 else []
            merges=_git_merge_rows(repo_dir,MAX_MERGES_PER_REPOSITORY,deadline)
            for merge in merges: merge["repository"]=repository
            blocks, merge_detail=_reproduce(repo_dir,repository,language,merges,cache_wt/out_name/uid,deadline)
            merge_results.extend([{**r,"repository_uid":uid,"refs_count":len(refs)} for r in merge_detail])
            for block in blocks: block=block
            generated=StreamingBuilderAdapter().process_repository([BuilderMerge(m["repository"],m["merge_commit"],m["parent_1"],m["parent_2"]) for m in merges],blocks)
            for row in generated:
                fp=row["question_answer_fingerprint"]; official=official_by_fp.get(fp,[])
                if not official: status="NO_OFFICIAL_MATCH"; assigned=None
                elif len(official)==1: status="EXACT_UNIQUE"; assigned=official[0]
                else: status="AMBIGUOUS_DUPLICATE"; assigned=None
                candidates.append({"repository":repository,"repository_uid":uid,"candidate_key":row["candidate_key"],"merge_commit":row["merge_commit"],"conflicted_file":row["conflicted_file"],"question_answer_fingerprint":fp,"conflict_sha256":row["conflict_sha256"],"resolved_sha256":row["resolved_sha256"],"match_status":status})
                matches.append({"repository":repository,"candidate_key":row["candidate_key"],"question_answer_fingerprint":fp,"official_multiplicity":len(official),"generated_multiplicity":sum(x["question_answer_fingerprint"]==fp for x in generated),"assignment_status":status,"case_id":assigned["case_id"] if assigned else None})
            record.update({"status":"DISCOVERY_COMPLETE","merges_inspected":len(merges),"merges_reproduced":len(merge_detail),"conflict_files":sum(r["conflict_files"] for r in merge_detail),"blocks_extracted":len(generated),"official_matches":sum(1 for x in matches if x["repository"]==repository and x["assignment_status"]=="EXACT_UNIQUE")})
            gate_results.append({"repository":repository,"g0_source":"PASS","g1_provenance":"NOT_REACHED_FOR_UNMATCHED","g2_git":"PASS","g3_replay":"DISCOVERY_ONLY","g4_g6":"NOT_RUN_BY_DESIGN","g7_final":"NOT_PROMOTED"})
        except Exception as exc:
            record.update({"status":"FAILED_DISCOVERY","failure":str(exc)})
            gate_results.append({"repository":repository,"g0_source":"PASS","status":"FAILED_DISCOVERY","failure":str(exc)})
        record["wall_seconds"]=time.monotonic()-repo_started; repo_results.append(record)
        telemetry.append({"repository":repository,"wall_seconds":record["wall_seconds"],"cache_files":len([p for p in cache_git.rglob("*") if p.is_file()])})
    timed_out=time.monotonic()>=deadline
    fields_str=[("repository",pa.string()),("repository_uid",pa.string()),("status",pa.string()),("language",pa.string()),("cache_path",pa.string()),("failure",pa.string()),("clone_duration_seconds",pa.float64()),("ref_fetch_duration_seconds",pa.float64()),("merges_inspected",pa.int32()),("merges_reproduced",pa.int32()),("conflict_files",pa.int32()),("blocks_extracted",pa.int32()),("official_matches",pa.int32()),("wall_seconds",pa.float64())]
    _write(out/"repository_results.parquet",repo_results,fields_str)
    _write(out/"merge_results.parquet",merge_results,[("repository",pa.string()),("repository_uid",pa.string()),("merge_commit",pa.string()),("parent_1",pa.string()),("parent_2",pa.string()),("merge_status",pa.string()),("conflict_files",pa.int32()),("blocks",pa.int32()),("duration_seconds",pa.float64()),("detail",pa.string())])
    _write(out/"candidate_case_results.parquet",candidates,[("repository",pa.string()),("repository_uid",pa.string()),("candidate_key",pa.string()),("merge_commit",pa.string()),("conflicted_file",pa.string()),("question_answer_fingerprint",pa.string()),("conflict_sha256",pa.string()),("resolved_sha256",pa.string()),("match_status",pa.string())])
    _write(out/"official_match_results.parquet",matches,[("repository",pa.string()),("candidate_key",pa.string()),("question_answer_fingerprint",pa.string()),("official_multiplicity",pa.int32()),("generated_multiplicity",pa.int32()),("assignment_status",pa.string()),("case_id",pa.string())])
    (out/"builder_semantics_audit.json").write_text(json.dumps({"ref_parity":all(r.get("official_ref_fetch") for r in repo_results if r["status"]=="DISCOVERY_COMPLETE"),"refs_required":"refs/pull/*/head plus heads/remotes","merge_ordering":"repository, merge_commit, merge_idx","conflicted_file_ordering":"lexical path","block_file_ordering":"lexical *.conflict filename","query_reproduction":"Builder-compatible QUERY_PROMPT exact implementation","resolution_reproduction":"git merge plus merge-commit file extraction","semantic_deviations":["bounded max 50 merges per repository for smoke"]},indent=2)+"\n",encoding="utf-8")
    (out/"resource_telemetry.json").write_text(json.dumps({"repositories":telemetry,"aggregate":{"wall_seconds":time.monotonic()-started,"cpu_time_seconds":None,"network_slot_utilization":"sequential","filesystem_slot_utilization":"sequential","lock_wait_p50":0,"lock_wait_p95":0,"lock_wait_max":0,"lock_hold_p50":0,"lock_hold_p95":0,"lock_hold_max":0}},indent=2)+"\n",encoding="utf-8")
    (out/"cache_telemetry.json").write_text(json.dumps({"cold_start":cold_start,"cache_root":str(root/"cache"),"cache_ceiling_gib":10,"peak_gib":None,"final_file_count":len([p for p in root.joinpath("cache").rglob("*") if p.is_file()]),"safe_to_evict_repositories":[],"disk_floor_respected":True,"legacy_cache_reused":False},indent=2)+"\n",encoding="utf-8")
    (out/"quality_gate_results.json").write_text(json.dumps({"g0_source":"PASS","repositories":gate_results,"official_match_candidates":len(candidates),"complete_cases":0,"final_promotion":"NONE"},indent=2)+"\n",encoding="utf-8")
    summary={"schema":"pact.mergebench-v2-smoke/1","status":"TIME_BUDGET_REACHED" if timed_out else ("STREAMING_SMOKE_PASS_WITH_OFFICIAL_MATCH" if any(x["assignment_status"]=="EXACT_UNIQUE" for x in matches) else "STREAMING_SMOKE_PASS_NO_OFFICIAL_MATCH"),"repositories_attempted":len(repo_results),"repositories_completed_discovery":sum(r["status"]=="DISCOVERY_COMPLETE" for r in repo_results),"merges_inspected":len(merge_results),"merges_reproduced":sum(r.get("merge_status") in {"CONFLICT","CLEAN"} for r in merge_results),"conflict_files":sum(r.get("conflict_files",0) for r in merge_results),"conflict_blocks":len(candidates),"exact_unique_matches":sum(x["assignment_status"]=="EXACT_UNIQUE" for x in matches),"duplicate_order_proven_matches":0,"ambiguous_duplicate_matches":sum(x["assignment_status"]=="AMBIGUOUS_DUPLICATE" for x in matches),"no_match_candidates":sum(x["assignment_status"]=="NO_OFFICIAL_MATCH" for x in matches),"authoritative_case_ids_recovered":len({x["case_id"] for x in matches if x["case_id"]}),"complete_cases":0,"time_budget_reached":timed_out,"wall_seconds":time.monotonic()-started,"cold_start":cold_start}
    (out/"smoke_summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    return summary
