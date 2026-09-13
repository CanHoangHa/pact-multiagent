# Manuscript workspace

This directory contains only submission-facing sources and generated presentation
artifacts. The scientific protocol and implementation live in `docs/` and
`artifact/`, respectively.

Planned structure:

```text
manuscript/
├── main.tex
├── references.bib
├── sections/
├── generated/          # tables and macros generated from evaluator output
└── figures/
    ├── scripts/        # deterministic rendering code
    └── generated/      # rendered figures
```

Rules:

- Do not hand-type experimental results into section files.
- Generate tables, figures and numeric macros from `artifact/results/`.
- Keep projected and placeholder values out of submission text.
- Verify every reference before submission.
- Keep trace-driven scheduling claims separate from any exploratory real-agent run.

See `docs/PLAN.md` for the active FSE 2027 scope and claim gates.
