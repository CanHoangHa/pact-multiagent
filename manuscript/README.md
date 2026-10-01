# Manuscript workspace

This directory contains only submission-facing sources and generated presentation
artifacts. The scientific protocol and implementation live in `docs/` and
`artifact/`, respectively.

Planned structure:

```text
manuscript/
├── main.tex
├── references.bib
├── AI_USE_LOG.md
├── reference-audit.md
├── plans/              # manuscript/runtime/submission implementation plans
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
- Keep every new manuscript-facing plan under `manuscript/plans/`; historical repository implementation plans remain under `docs/`.
- Follow the current FSE 2027 Research Track requirements recorded in
  `plans/2026-09-19-runtime-v5-manuscript.md` (detailed English plan) or
  `plans/2026-09-19-runtime-v5-manuscript.vi.md` (readable Vietnamese plan), and
  recheck the official CFP before submission.

See `docs/PLAN.md` for the active FSE 2027 scope and claim gates.

Command to build latex manuscript:

```bash
mkdir -p build
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex && \
bibtex build/main && \
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex && \
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex
```

```Shell
mkdir -p build
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex && \
bibtex build/main_revised_2 && \
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex && \
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
```
