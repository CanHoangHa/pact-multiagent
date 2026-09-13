# pact-multiagent

Potential-aligned decentralized coordination for concurrent software-engineering
tasks.

## Repository layout

```text
docs/                  # Canonical plan, protocols, proposal and research notes
manuscript/            # Paper source, generated tables and figures
artifact/              # Code, tests, configs, data, runs and evaluated results
```

The active submission plan is [docs/PLAN.md](docs/PLAN.md). The older proposal is
retained under `docs/proposal/` and `docs/archive/` for provenance only.

## Baseline harness

The event-driven harness currently includes NoCoord, FIFO,
ConflictSerialize and Git-worktree execution paths. Install its lightweight
development dependencies with:

```powershell
python -m pip install -e ".[test]"
python -m pip install -r artifact/requirements-data.txt
```

Run both the baseline suite and the existing artifact suites from the
repository root:

```powershell
python -m pytest
```

## Pilot P0

Pilot P0 is the feasibility check that runs before the full benchmark. It varies
task, allowed write-footprint and seed without modifying the source checkout.

```powershell
python -m artifact.src.pilot.p0 run --demo --mock --output artifact/runs/p0_demo.jsonl
python -m unittest discover -s artifact/tests/pilot -t . -v
```

Read [the Pilot P0 guide](artifact/pact_artifact/pilot/README.md) for real local-Git and
SWE-smith setup, and [the detailed design](artifact/pact_artifact/pilot/DESIGN.md) for its
data contracts and evaluation flow.
