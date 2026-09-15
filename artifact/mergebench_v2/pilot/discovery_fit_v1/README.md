# Discovery-fit v1

This versioned directory contains the full-suite root-cause audit and the
discovery-only CLI implementation contract. A real scoring run is intentionally
not materialized yet: the task input contains the literal placeholder
`[DÁN NGUYÊN CÔNG THỨC INTERACTION GRAPH CỦA TÔI VÀO ĐÂY]`, not an Interaction
Graph formula.

Run after supplying the approved formula configuration:

```text
python -m src.data.mergebench_v2.pilot discovery-fit `
  --modeling-table F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\modeling\canonical_merge_modeling.jsonl `
  --feature-table F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\feature_support\graph_feature_table.jsonl `
  --readiness F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\readiness\pilot_readiness.json `
  --output-dir F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\discovery_fit_v1 `
  --split-field split --group-field repository_uid `
  --formula <approved-formula-config.json>
```

The runner rejects missing/unsupported/leakage-rejected features instead of
turning them into zero, scores discovery repositories only, and records source
hashes and repository-grouped metrics. It does not run held-out evaluation,
coverage execution, delay workloads, or Git replay.
