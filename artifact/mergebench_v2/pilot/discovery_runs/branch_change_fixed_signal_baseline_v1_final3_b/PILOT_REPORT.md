# Branch-change fixed signal discovery baseline

This is a `FIXED_SIGNAL_BASELINE`: `score = branch_change_file_jaccard`. No parameter, weight, feature, or threshold was fitted or selected.

- Candidates/eligible/scored: **1359 / 1359 / 1350**.
- Scored repositories: **20**; labels: `{'CLEAN': 1216, 'CONFLICT': 134}`.
- Pooled AP: **0.31276563747628466**; pooled ROC-AUC: **0.8900941427729773**.
- Macro repository AP: **0.43688700306078726** (`n=11`); macro ROC-AUC: **0.885441276709686** (`n=11`).
- Positive prevalence: **0.09925925925925926**; tie groups: **48**; zero-score rows: **986**.
- Metric implementation: AP uses distinct-score threshold groups; ROC-AUC uses pairwise ranking with half credit for ties.
- Cohort explanation: the manifest has 24 discovery repositories; 20 contribute modeling rows. The remaining repositories have no eligible discovery modeling rows and were not substituted.
- Multiple-base primary exclusions: **9**; no zero imputation.

The score is a resource-overlap signal, not conflict probability or textual overlap. This discovery-only result is not evidence of scheduler resource-allocation benefit.

Held-out evaluation, coverage experiment, delay calibration, and full Interaction Graph formula are not run.
