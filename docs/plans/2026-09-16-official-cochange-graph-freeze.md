# Official COCHANGE graph freeze

User authority: request on 2026-09-16 to promote the existing G and inspect audit-v2 task ownership.

Scope: certify the existing COCHANGE-only interaction-graph input. Preserve the original graph/report, H, task pool, episodes, demands/placements, parameters and all manifest releases. Confirmatory execution remains NOT_RUN.

Steps:

1. Fetch audit-v2 and inspect its handoff/parameter-freeze commits; document workload/data ownership separately from execution-shard ownership.
2. Add an audit that independently reads Git history and verifies resource scope, complete edge coverage, commit membership, counts, Jaccard weights and temporal metadata. Test rejection of missing/extra edges, incorrect weights, future commits and incorrect file marginals.
3. Verify every confirmatory-v3 embedded G view against the audited graph using JSON only, without invoking allocation methods. Record both raw and canonical/LF manifest identities.
4. Hash protected inputs and manifest releases before/after the audit. Publish a separate official freeze lock only when all gates pass. The lock promotes the input by reference; it does not rewrite historical candidate metadata or enable execution.
5. Run focused tests and the full test suite (make test, or the documented Windows equivalent), then git diff --check. Produce a scope/closure handoff. No commit is requested.

The official label applies only to G as an input. It does not imply statistical independence of H and G, readiness of CBC/runtime controls, final promotion of upstream artifacts, or any experimental result.

Outcome: steps 1–3 and verification completed. Full byte preservation passed. Step 4 refused promotion: the chardet replacement ref changes 265 weights compared with raw Git ancestry. Stored rows pass full effective-history validation, but replacement/graft admissibility and provenance are not specified by Decision P2. No official lock exists. See `docs/audits/2026-09-16-audit-v2-workload-data-scope.md` and `artifact/interaction_graph_v2/workload_revision_v2/cochange_graph_official_freeze_v1_20260916/` for the concrete evidence and pending policy decision.
