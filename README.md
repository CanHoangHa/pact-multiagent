# pact-multiagent

Potential-aligned coordination and repository-derived workload tooling.

The Python package lives under `artifact/pact_artifact`; dataset payloads and generated
outputs live under `artifact/data`, `artifact/runs`, and `artifact/results`.

The confirmatory code is split into `pact_artifact/game` and
`pact_artifact/coordination`. Dataset preparation and graph extraction remain under
`pact_artifact/data` and `pact_artifact/interaction_graph`. Configurations are under
`artifact/configs`, diagnostic scripts under `artifact/scripts`, and canonical run
evidence is kept separate from derived result tables.

Install the lightweight package and test dependencies from the repository root:

```powershell
python -m pip install -e ".[test]"
python -m pytest
```

Large dataset payloads, repository clones, caches, and generated pilot data are ignored
by Git. Commit manifests, provenance metadata, source code, tests, and small contract files.
