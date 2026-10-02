# Staging v9 handoff — PROPOSED_NOT_RC1

## Scope and identities

This derived revision starts from the immutable `package-staging-v8.zip`:

- ZIP SHA-256: `adb4a5cf915f92a37456144e3ef7ce84f3b7323fd5b0ef1706154b2b2bf4cd36`.
- Original manifest SHA-256: `2de281a0104321e3a9e9cfb51399986af55f517ba575a35204a9735e88a9ac8b` (matches the supplied handoff).
- Tooling base: branch `feat/reproducibility-tooling`, commit `a72d46e`.
- V9 manifest SHA-256: `907622552a18176dc4a9869a86cfcaff672f40aa89ccc4626808b0d941c563cf`.
- V9 checksum-list SHA-256: `ece842365490e397f8956f8d09863c0941018cbba00aa620f49a2e7febebdd0c`.
- V9 ZIP SHA-256: `ef7a013f98f0392b39a25c4d7690149c38f9f4687cbe0ff0a0bd7a2b799a372e`.
- V9 ZIP size: `4164657167` bytes.

Neither the ZIP filename nor the tooling revision is a final submission identity.

## Packaging corrections

- Verified SHA-256/size when copying every manifested V8 payload.
- Omitted generated Python caches only in the derived directory; the original V8 ZIP is unchanged.
- Preserved all 16 operator closure archives, four runtime TARs, released CSVs/journals, raw-availability declarations and all family identities.
- Retained Established evaluated rows and the independently supplied expected summary.
- Assigned `release_archive` to the canonical Log-linear ZIP and `docker_image_sidecar` to its sidecar.
- Added four byte-preserved Log-linear locks, descriptors and runlists plus `release_set.json` from the checksum-bound canonical archive.
- Overlaid only Git-tracked reproduction tooling from `a72d46e`; previous tooling and stale intake metadata are retained under `reports/historical-v8/`.
- Updated the proposed blocker list instead of repeating resolved V5/V7 blockers.
- Regenerated the manifest and checksums without self-hashes or unmanifested files.

## Verification performed

`v9-readiness-checked.json` is a deep **proposed** audit, not final verification:

- 160 files / 18,976,744,924 bytes checked against manifest and checksum inventory.
- Four OCI TARs checked, including nested index/platform manifest/config/layers.
- All four result families scanned with the current family-specific verifier:
  Primary 703,728; Core 559,872; Log-linear 11,664; Established 17,496 rows.
- No data/image/count/duplicate/non-finite identity errors reported.
- Status remains `INCOMPLETE`, with seven missing final requirements.
- 47 focused tests: zero failures/errors/skips. Additional analysis-protocol tests passed separately.
- `git diff --check` passed. No full suite, full benchmark, final source freeze,
  analysis comparison, smoke execution, paper build or clean-room PASS is claimed.

Original raw-status declarations are preserved. This turn did not independently
re-intake the contents of all 16 closure archives.

`v9-archive-verification.json` independently re-read all 160 ZIP payloads:
manifest SHA/size and ZIP CRC passed, no unmanifested files or Python caches.
Its `INCOMPLETE` result is the expected missing final requirements, not a data
corruption finding. Consult the deep readiness report separately for OCI/row
verification; the ZIP audit itself does not perform those checks.

## Small source patch for the reproduction stream

`reproduction-entrypoints.patch` and its regression test are **local changes on
the tooling branch**, not changes already contained in `a72d46e` or a final
submission archive:

1. `analyze.py` permits the already-supported historical `LOG_LINEAR` exact-lock
   route without demanding an exploratory selection package. The distinct
   `LOG_LINEAR_EXPLORATORY` route still requires that selection package.
2. `render_manuscript.py` reads episode JSON only under `manifests/`, excluding
   `freeze_lock.json` and audit/report JSONs from EpisodeManifest parsing.

No analysis scope, statistical settings, algorithm, budget or scientific label
was changed. In particular, this compatibility fix does **not** approve the
historical LOG_LINEAR classification for a new exploratory claim. Compare to
the released reference JSON and approved manuscript before final source freeze.

Review/apply the patch and the supplied regression test in the reproduction
stream. Run focused tests; run `make test` and `git diff --check` before committing.
Then merge the approved paper/tooling changes and choose the final source commit.
Do not point the package at a dirty checkout or pretend this patch is in `a72d46e`.

## Exact inputs still needed from the team

1. The original released reference JSON files, not newly generated self-reference:
   - `summary.json` → `expected_primary_summary`;
   - `core_ablation.json` → `expected_core_ablation_summary`;
   - `log_linear.json` → `expected_log_linear_summary`;
   - `pact_reference_consistency.json` → `expected_pact_reference_report`.
2. A team-approved final commit after paper/tooling/patch integration. Compute
   its tree identity with the repository's source-provenance convention and
   export its exact source archive; do not simply fill TBD with a Git tree SHA-1.
3. Approved smoke/full argv contracts bound to that final commit. Smoke sample,
   counts, image identities, output postconditions and resource/time limits must
   be explicit. A full rerun is optional; smoke and full-plan dry-run are gates.

Only then assemble a new immutable RC, run final verification, reproduce and
compare analyses, run smoke, build the approved paper and perform clean-room
acceptance. Do not rename this proposal to RC1 or create the final tag now.

## Tin nhắn gửi nhóm

Đã sửa đóng gói thành v9, vẫn là PROPOSED_NOT_RC1. Deep audit errors=[];
4 image và toàn bộ CSV đã kiểm tra, 16 closure gốc không đổi. Có patch nhỏ
cho CLI log-linear exact-lock và renderer đọc frozen ZIP, kèm regression test.
Nhờ gửi 4 JSON analysis tham chiếu đã dùng cho paper; chốt commit sau khi
merge paper/tooling/patch và chốt smoke/full contract. Không cần chạy lại full
benchmark để bổ sung các hồ sơ này. Chưa có final/clean-room PASS.
