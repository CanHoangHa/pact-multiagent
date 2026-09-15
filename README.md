# pact-multiagent

Potential-Game Coordination of Parallel Coding Agents via Externality Pricing

## Repository layout

```text
artifact/
  pact_artifact/     # Active artifact/research package
  tests/             # Component verification
src/pact/            # Separate event-driven experiment harness and baselines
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

Run the separate runtime suite from the repository root:

```powershell
$env:PYTHONPATH = "src"
python -m pytest tests
```

Run the artifact suite separately:

```powershell
python -m pytest artifact/tests
```

## Pilot P0

Pilot P0 is the feasibility check that runs before the full benchmark. It varies
task, allowed write-footprint and seed without modifying the source checkout.

```powershell
python -m pact_artifact.pilot.p0 run --demo --mock --output p0_demo.jsonl
python -m unittest discover -s artifact/tests/pilot -t . -v
```

Read [the Pilot P0 guide](artifact/pact_artifact/pilot/README.md) for real local-Git and
SWE-smith setup, and [the detailed design](artifact/pact_artifact/pilot/DESIGN.md) for its
data contracts and evaluation flow.
