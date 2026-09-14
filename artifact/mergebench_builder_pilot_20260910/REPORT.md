# Merge-Bench-Builder compatibility pilot for PACT

Date: 2026-09-10  
Builder commit: `75efa749a7afb9612d0689dd4abe88a037de140d`  
Decision: `BUILDER_RAW_LAYER_FOR_PACT = YES`

## Executive decision

Use Merge-Bench-Builder as the raw conflict/resolution extraction layer, with three conditions:

1. Run it on Linux (or a Windows environment with long-path support and two tiny cross-platform fixes).
2. Emit a small provenance sidecar before Builder renames artifacts and discards the full repository-relative path.
3. Keep PACT responsible for selection/cutoff, provenance verification, official-case mapping and ambiguity accounting, history/co-change, AST/tests/coverage, and Interaction Graph construction.

No missing field is a fundamental proposal blocker. The missing PACT-specific fields are either derivable from Git/intermediate state or require small instrumentation. A second custom raw replay/extraction implementation is not required.

## Pilot scope and actual run

- `mitsuhiko/flask`, Python, 15 merge candidates, maximum 20 refs, 2 workers.
- `iluwatar/java-design-patterns`, Java, 15 merge candidates, maximum 20 refs, 2 workers.
- No full history or performance matrix was run.
- All intermediate outputs and failed attempts were retained under this directory.

Flask completed the raw workflow after two minimal Windows compatibility changes:

- The upstream `timeout_decorator` was disabled because it starts a subprocess inside a `ProcessPoolExecutor` worker and the wrapped function is not pickleable under Windows spawn.
- `conflict_file.as_posix()` was used in `git show <commit>:<path>` because Git object paths require `/`, not the `\` emitted by `WindowsPath`.

The final Flask run produced:

- 15 rows in `all_merges.csv`.
- 2 conflicting merges and 2 artifact IDs in `conflict_files.csv`.
- 2 `*.conflict` full files and 2 `*.final_merged` full files.
- 2 conflict blocks detected; 1 block/resolution pair emitted and 1 skipped when the before-context could not be found in the final file.
- 1 question/answer/prompt record in the unfiltered DatasetDict.

The Java run discovered 15 candidates but all 15 checkouts failed on Windows path-length errors inside Builder's copied `.workdir`. This is a platform/runtime obstacle, not evidence of incompatible Java conflict semantics. It was not further optimized under the task timebox.

The optional metrics/filter stage was stopped when it tried to download the `unsloth/DeepSeek-R1-Distill-Qwen-14B` tokenizer merely to count prompt tokens. The final question/answer transformation was run directly on the extracted pair, so this does not affect the raw compatibility result.

## Concrete output samples

### Merge and file record

- Repository: `mitsuhiko/flask`
- Branch: `refs/heads/main`
- Merge index: `8`
- Merge commit: `6a2f545bfd8ed31e19066a299296917e034aca58`
- Parent 1: `36e4a824f340fdee7ed50937ba8e7f6bc7d17f81`
- Parent 2: `30d1c5d6fcbd62d9e902209d7a207f7510e9f5dc`
- Original full path observed during replay: `src/flask/cli.py`
- Raw artifact ID: `8-0`
- Block artifact ID: `8-0-1`

The conflict sides were:

```python
# ours
class CertParamType(click.ParamType[t.Any]):

# theirs
class CertParamType(click.ParamType):  # type: ignore[type-arg]
```

The emitted resolved snippet retained five lines of surrounding context on each side and selected:

```python
class CertParamType(click.ParamType):  # type: ignore[type-arg]
```

The exact QA fingerprint was:

`28f5c1f73e7464a4fb0a8ee2ed78d414040e3853519d8ff844639c247fc90c9c`

The second conflicting merge was `258d68b6ff5e2244386540f48b48bab90d6ab827`, artifact `1-0`, original path `tests/test_reqctx.py`. Builder retained both full files but did not emit a resolved block because its context-matching extraction could not find the pre-conflict anchor in the final file. This failure must be recorded explicitly in integration accounting rather than silently treated as a negative case.

## Full-file-path audit

The full repository-relative path exists when Builder parses `git status --porcelain` into `path_part` and appends `Path(path_part)` to `conflict_files`. It remains available while copying the conflicted file and reading the final blob.

It is lost from durable identity at two points:

- The raw output is renamed to `<merge_idx>-<file_index>.conflict` / `.final_merged` and `conflict_files.csv` stores only that artifact ID.
- The cache writes `conflict_file.name`, which keeps only the basename. Two files such as `src/foo/config.py` and `tests/foo/config.py` can collide in the same merge cache.

A sidecar is sufficient and should be written before the rename/cache step:

```text
repository
repository_url
repository_uid
merge_commit
parent_1
parent_2
branch_ref
conflict_artifact_id
original_file_path
conflict_block_id
block_start_line
block_end_line
replay_exit_code
content hashes
```

The cache key must also use the full repository-relative path (or a collision-safe encoding/hash), not `Path.name`.

## Official Merge-Bench compatibility

Exact matching used the authoritative PACT rule `sha256(question + NUL + answer)` without fuzzy matching.

Pilot result:

- Builder records total: 1
- Exact unique matches: 0
- Ambiguous matches: 0
- No matches: 1
- Exact-match rate: 0.0%

The no-match is not caused by whitespace, marker ordering, prompt formatting, or resolution extraction. `official_cases.parquet` contains no row mentioning `class CertParamType`; the live Builder run selected recent main-branch merges, while the official source and PACT replay use a frozen release candidate set. There was no common merge candidate between Builder's latest 15 Flask merges and the 100 merges in the compared PACT artifact, so a same-merge hunk-boundary comparison was not possible.

The stronger transformation-level check shows that current Builder `build_query(conflict_snippet, language)` reproduces the stored official question exactly for 12,330 of 12,331 official cases (99.9919%). The only exception is a TypeScript row whose stored `conflict_snippet` is truncated to two lines while its stored question contains a larger conflict; this is an inconsistency in the normalized official source row.

For `prompt_json`, current Builder's one-user-message format matches all 7,244 non-Java test rows. The remaining 5,087 Java rows use release-specific system/SFT prompt variants. This does not affect the official content fingerprint, which is defined only over question and answer, but PACT should keep the authoritative `prompt_json` after a case match.

The official source has 12,069 unique hashes among 12,331 rows. There are 212 ambiguous fingerprint groups covering 474 rows, with maximum multiplicity 6. Therefore `case_id`, `official_member`, `official_row_index`, and `split` cannot always be derived uniquely from QA alone; PACT's ambiguity accounting remains necessary.

## Comparison with current PACT replay

The compared PACT Flask artifact inspected 100 merges, replayed 99, and generated 15 Builder-style records. All 15 were `NO_OFFICIAL_MATCH`, so its exact-match rate was also 0%.

More importantly, every one of those 15 PACT records used the entire resolved file as `answer` (`answer == resolved_content`). Answer length ranged from 663 to 53,085 characters, with median 39,832. Upstream Builder emits the resolved snippet aligned to the conflict context; the pilot answer was 346 characters. Official Merge-Bench also stores resolved snippets as answers. Thus Builder is semantically better aligned with the official task than the current custom PACT transformation, even though this small live-selection pilot has no exact official match.

Because the candidate sets did not overlap, the pilot does not claim a direct same-merge comparison of conflict blocks, hunk boundaries, or fingerprints. The mismatch cause is concrete: selection/corpus version differs, and the current PACT answer extraction uses full files rather than Builder's resolved snippets.

## Proposal readiness

Builder can immediately replace:

- merge discovery;
- two-parent replay;
- conflicted full-file extraction;
- final merged full-file extraction;
- conflict-block plus context extraction;
- resolved-snippet extraction;
- question/answer construction.

Builder plus the small sidecar is sufficient for PACT to continue provenance verification, official case mapping, history/co-change analysis, file-level Interaction Graph construction, and later AST/function/test attachment. The necessary raw ingredients are merge/parents, repository identity, full repository-relative path, conflicted and final file contents, block ordering/ranges, and stable hashes.

Fields absent from Builder but not blockers:

- Repository URL and UID: derive/canonicalize from slug and Git remote.
- Snapshot identity: derive from the pinned local repository/ref/object inventory; keep PACT's existing rule.
- Cutoff commit/timestamp: PACT selection input; timestamp derives from Git.
- Resolution commit: explicitly alias the merge commit used for `git show`.
- Replay exit code and evidence: capture with small instrumentation and verify index stages/markers/final blob.
- Full path and line ranges: write the sidecar while these values are already in memory.
- Stable block identity: hash repository + merge + full path + block content/range.
- Official identity/split: exact-match against the authoritative parquet and retain ambiguity status.

There is no fundamental data blocker requiring custom replay. The operational blocker is only running the current upstream code unchanged on this Windows path layout; the recommended production route is Linux, which is also the natural environment assumed by the upstream shell scripts.

## Minimal integration

1. Pin the Builder commit and run it on Linux against PACT's selected, frozen repository snapshot and cutoff.
2. Add one sidecar emission at the point where `git status` yields the full path; make the cache collision-safe.
3. Capture replay exit code, parent topology checks, file/block counts, skipped-block reason, and hashes.
4. Retain `all_merges.csv`, `conflict_files.csv`, raw `*.conflict`, raw `*.final_merged`, block pairs, and generated DatasetDict.
5. Compute the exact QA fingerprint and join to `official_cases.parquet`; never resolve duplicate fingerprints silently.
6. Feed matched/provenanced records to existing PACT history, co-change, AST/test/coverage, and Interaction Graph stages.
7. Do not migrate selection or downstream analysis into Builder.

## Final status

```text
CAN_SWITCH_TO_BUILDER = YES
REQUIRES_CUSTOM_REPLAY = NO
MINIMAL_MISSING_PIECES = [full-path/block sidecar, collision-safe cache key, replay exit/evidence, pinned snapshot/cutoff metadata, exact official mapper with ambiguity accounting, Linux runtime]
OFFICIAL_MATCH_RATE = 0/1 = 0.0% (live pilot); transformation compatibility = 12,330/12,331 questions = 99.9919%; current PACT comparison = 0/15
NEXT_ACTION = Run one Linux confirmation batch on PACT's frozen official candidate list, then replace only raw extraction while retaining PACT verification and downstream layers.
```
