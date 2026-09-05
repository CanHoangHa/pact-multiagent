# Data module organization

`sources/` contains raw dataset acquisition and normalization.

`benchmark/concurrent_swe/` contains repository/task sampling, the temporary
Task-Overlap Graph H, and episode constructability audits.

`graph/interaction/` contains the PACT Interaction Graph G model and builder.
H and G are intentionally separate implementations.

`pipeline/` contains cross-dataset orchestration.

`maintenance/` contains repository management and validation utilities.

`legacy/` contains non-production historical utilities retained for audit and
recovery provenance.
