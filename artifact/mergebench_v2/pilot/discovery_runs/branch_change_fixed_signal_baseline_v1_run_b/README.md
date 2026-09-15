# Fixed signal baseline

Reproduce with `python -m src.data.mergebench_v2.pilot fixed-signal-baseline --input-bundle <bundle> --output-dir <run> --git-root F:\PACT_RUNTIME\mergebench\git --seed 20260913`.

The command reads only the materialized discovery bundle, scores the fixed branch-change signal, excludes ambiguous multi-base rows, and never reads held-out rows for scoring.
