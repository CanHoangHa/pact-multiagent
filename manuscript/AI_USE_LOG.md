# AI use log

This internal ledger separates writing assistance from research-lifecycle activities that
could affect a paper conclusion. Human authors remain responsible for validating every
claim, citation, dataset, figure, and result artifact.

| Date | Tool class | Activity | Affected artifact | Can affect a conclusion? | Human verification required |
|---|---|---|---|---|---|
| 2026-09-19 | Generative AI assistant | Summarized FSE 2027 submission requirements and drafted the manuscript/runtime implementation plan from repository documents and official CFP sources | `manuscript/plans/` | No: planning and policy summary only | Check each venue requirement against the live CFP before upload |
| 2026-09-19 | Generative AI assistant | Drafted manuscript prose from frozen repository scope, implementation contracts, and proposal material | `manuscript/main.tex` | No: writing assistance; no data, analysis, or result artifact was generated | Human authors must verify all technical statements, scope boundaries, and citations before submission |
| 2026-09-20 | Generative AI assistant | Consolidated audited framing, theory, methods, live-evidence boundaries, and fail-closed result macros into manuscript v1 | `manuscript/main.tex` | No: writing assistance; no confirmatory data or result artifact was generated | Human authors must verify all technical statements, scope boundaries, citations, and generated artifacts before submission |
| 2026-09-29 | Generative AI assistant (OpenAI Codex) | Revised streaming manuscript-rendering, repository-level aggregation, and figure-rendering code; corrected generated-result wording and captions. This revision did not run the renderer or regenerate result artifacts. | `artifact/scripts/render_manuscript.py`, `artifact/scripts/render_results.py`, `artifact/scripts/render_figures.py`, `manuscript/main_revised_2.tex` | Yes: renderer changes can affect manuscript statistics, figures, and interpretation | Human authors must run resource-bounded validation, reconcile every output with confirmatory summaries, and review all claims and disclosure |

If AI is later used for research design, data selection, experiment execution, code,
simulation, analysis, testing, validation, or figure generation that is directly relevant
to a conclusion, add a complete record here and disclose the specific use in the Methods
section as required by the current ACM policy.
