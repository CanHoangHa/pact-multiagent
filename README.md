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

## Submission navigation

- [SUBMISSION.md](SUBMISSION.md) records the submission-facing entry points and
  frozen external package identities without embedding experiment outcomes.
- [docs/RUNBOOK_INDEX.md](docs/RUNBOOK_INDEX.md) distinguishes active runbooks
  from superseded and historical/audit-only instructions.
- [docs/submission/CLEANUP_INVENTORY.md](docs/submission/CLEANUP_INVENTORY.md)
  records the pre-submission repository inventory and cleanup boundaries.

Do not infer that a numbered `R1` or `R2` document is current. Follow the
status index and the identity gates in the selected runbook.

## Confirmatory allocation artifact

The submission path includes all six primary allocation methods
(`independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`,
`central_greedy`, `ilp`, and `pact`) plus the four additional PACT ablations.
The older real-agent NoCoord/FIFO/ConflictSerialize harness is frozen and is not used
for confirmatory evidence.

Install a complete run environment and verify it before assigning experiment cells:

```powershell
python -m pip install -e ".[all]"
python artifact/scripts/check_setup.py --protocol artifact/configs/runtime_protocol.yaml --require-solver --manifest <frozen-manifest.json>
```

Run the primary methods (repeat `--manifest` for a batch):

```powershell
python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --manifest <frozen-manifest.json> `
  --methods primary `
  --run-id <globally-unique-run-id> `
  --output artifact/results/episode_level/<teammate-or-cell>.csv
```

Use `--methods ablations` for the four additional RQ3 arms; the deterministic `pact`
control comes from the primary batch. Raw traces are append-only, so a rerun needs a
new run ID. Analysis accepts repeated `--input` arguments; teammates do not need to
merge CSVs manually. Full commands and evidence safeguards are documented
in [artifact/README.md](artifact/README.md).

Run the test suite from the repository root:

```powershell
python -m pytest
```

## Pilot P0

Pilot P0 is the feasibility check that runs before the full benchmark. It varies
task, allowed write-footprint and seed without modifying the source checkout.

```powershell
python -m pact_artifact.pact.cli.pilot run --demo --mock --output artifact/runs/p0_demo.jsonl
python -m unittest discover -s artifact/tests/pilot -t . -v
```

Read [the Pilot P0 guide](artifact/pact_artifact/pilot/README.md) for real local-Git and
SWE-smith setup, and [the detailed design](artifact/pact_artifact/pilot/DESIGN.md) for its
data contracts and evaluation flow.
