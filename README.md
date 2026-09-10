# pact-multiagent

Potential-Game Coordination of Parallel Coding Agents via Externality Pricing

## Repository layout

```text
artifact/
  src/data/          # Dataset preparation and interaction-graph inputs
  src/game/          # Core PACT cost model and allocation dynamics
  src/coordination/  # Shared method runner contract
  src/pilot/         # Pilot P0 runner and adapters
  tests/             # Component verification
src/pact/              # Event-driven experiment harness and baselines
tests/                 # Baseline unit and integration tests
configs/               # Dataset, method, model and experiment configs
docs/                  # Baseline research and implementation notes
Proposal/              # Project plan
```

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
python -m pytest tests artifact/tests
```

## Pilot P0

Pilot P0 is the feasibility check that runs before the full benchmark. It varies
task, allowed write-footprint and seed without modifying the source checkout.

```powershell
python -m artifact.src.pilot.p0 run --demo --mock --output p0_demo.jsonl
python -m unittest discover -s artifact/tests/pilot -t . -v
```

Read [the Pilot P0 guide](artifact/src/pilot/README.md) for real local-Git and
SWE-smith setup, and [the detailed design](artifact/src/pilot/DESIGN.md) for its
data contracts and evaluation flow.
