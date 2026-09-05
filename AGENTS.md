# PACT Implementation Guide

- Keep `Agent`, `Coordinator`, `Environment`, and `Evaluator` responsibilities separate.
- Use the same task manifests, tools, budgets, environment, and evaluator for every method.
- Implement milestones in the order listed in `docs/03_IMPLEMENTATION_BLUEPRINT.md`.
- Do not add baseline behavior during M0; empty package markers only reserve later seams.
- Keep game-theoretic calculations pure and independent of LLM or filesystem I/O.
- Treat JSONL events as the canonical raw artifact; headline metrics belong in the common evaluator.
- Never present placeholder or projected values as experiment results.
- Run `make test` and `git diff --check` before committing.
