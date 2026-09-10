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
Proposal/       # project plan
```

Pilot P0 is the feasibility check that runs before the full benchmark. It varies
task, allowed write-footprint and seed without modifying the source checkout.

```powershell
python -m artifact.src.pilot.p0 run --demo --mock --output p0_demo.jsonl
python -m unittest discover -s artifact/tests/pilot -t . -v
```

Read [the Pilot P0 guide](artifact/src/pilot/README.md) for real local-Git and
SWE-smith setup, and [the detailed design](artifact/src/pilot/DESIGN.md) for its
data contracts and evaluation flow.
