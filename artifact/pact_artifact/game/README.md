# Core PACT game engine

This package implements the storage-independent game model and allocation
dynamics from PACT. It operates on resource identifiers, feasible bundles and
aggregate occupancies; it does not execute coding agents or interpret dataset
formats.

## Scope

Core owns:

- immutable game-domain types;
- private, system and potential cost calculations;
- congestion and conflict externality pricing;
- best-response and log-linear dynamics;
- the versioned occupancy ledger, CAS retry and ticket fallback;
- activation orchestration and move-level events.

Candidate generation, interaction-graph construction, delay calibration,
serialization, benchmark execution and baseline policies belong upstream or in
the evaluation layer.

## Game model

Each agent `i` chooses exactly one bundle `a_i` from its finite, non-empty
candidate set `A_i`. An `Allocation` is the joint action mapping every agent to
its current bundle.

The occupancy of resource `r` is:

```text
n_r(a) = number of agents whose selected bundle contains r
```

Resource interaction is separated into direct collision and cross-resource
conflict:

```text
h(r, s) = collision_weight(r)   if r == s
          graph.weight(r, s)    otherwise

c_ij(a_i, a_j) = sum_{r in a_i, s in a_j} h(r, s)
```

The priced agent cost is:

```text
tau_r(n) = 0                                  for n <= 1
           (n - 1) [d_r(n) - d_r(n - 1)]     for n >= 2

c_i^pi(a)
  = sum_{r in a_i} [d_r(n_r) + tau_r(n_r)]
  + 2 gamma sum_{j != i} c_ij(a_i, a_j)
```

The extra copy of the conflict term charges the externality imposed on the
other agent. With both prices enabled, the game is an exact potential game:

```text
Phi^pi(a) = Cost(a)

Delta c_i^pi = Delta Phi^pi = Delta Cost
```

For a version-aligned CAS, the scored delta is also the actual transition
delta. The identity still holds for a ticket's actual transition if recomputed
from the state it replaces, but its stale snapshot delta may differ and the
move need not be improving.

## Module map

| Module | Responsibility |
| --- | --- |
| `types.py` | Opaque IDs, bundles, candidate sets and allocations |
| `contracts.py` | Storage-independent graph and delay Protocols |
| `cost.py` | Untolled private/system costs and potential |
| `pricing.py` | Externality prices, priced costs and priced potential |
| `ledger.py` | Local snapshots, occupancies, versions, CAS and tickets |
| `dynamics.py` | Best-response and log-linear decisions |
| `engine.py` | Agent activation, retry, stopping and run summaries |
| `instrumentation.py` | Activation events and caller-provided event sinks |

`cost.py` and `pricing.py` retain full-allocation functions for theory checks,
metrics and baselines. Runtime activations use the same pricing kernel through
candidate-local ledger snapshots.

## Activation flow

For one activated agent, `PactEngine` performs the following sequence:

1. Build the read set from every resource in `A_i` and each resource's graph
   neighbors.
2. Read only the current bundle plus occupancies and versions in that set.
3. Score every candidate using other-agent occupancy
   `n_s - 1[s in current_bundle]`.
4. Select a candidate according to the configured dynamics.
5. Attempt an atomic version-checked ledger commit.
6. On CAS failure with retries remaining, discard the decision, take a new
   snapshot and recompute.
7. After the retry budget is exhausted, enqueue the last selected candidate
   under per-resource ticket ordering to guarantee progress.

Normal CAS retries never reuse a stale score. Ticket fallback deliberately
carries the final attempted decision forward and may therefore be stale.

### Best response (`temperature == 0`)

The minimum priced-cost candidate is selected, with deterministic bundle order
breaking ties. It is committed only when:

```text
best_cost < current_cost - epsilon
```

Round-robin execution converges after one complete agent round with no commit.
Uniform-random activation does not use this early-stop rule because a fixed
number of random activations need not cover every agent.

### Log-linear (`temperature > 0`)

A candidate is sampled from the Gibbs distribution:

```text
P(a_i') proportional to exp(-c_i^pi(a_i', a_-i) / temperature)
```

The sampled candidate is not filtered by improvement. Uphill moves are part of
the intended Markov dynamics, so log-linear runs continue until
`max_activations`.

## Ledger and concurrency

A `LedgerSnapshot` is immutable and partial. It contains:

- the activated agent's current bundle;
- occupancies for the candidate read set;
- one version per resource in the same set.

`try_commit` succeeds only when the agent still has the snapshotted bundle and
all read versions still match. The bundle change, occupancy deltas and changed
resource versions are applied atomically under the ledger lock.

Ticket fallback assigns queue numbers for the complete read set atomically.
Overlapping fallback requests therefore receive a consistent order and cannot
form a multi-resource wait cycle. When served, a ticket commits without stale
version validation. This guarantees progress but may apply a move that is no
longer improving.

`run()` schedules activations serially. `activate()` may be called concurrently;
concurrent callers are responsible for using graph, delay and RNG
implementations suitable for concurrent access.

The ledger keeps authoritative per-agent bundles internally so it can validate
and apply transitions safely. Agents do not materialize or scan the joint
allocation during candidate scoring.

## Activation events

An optional `ActivationSink` receives one `ActivationEvent` per activation run
by `PactEngine.run()`.

| Field | Meaning |
| --- | --- |
| `scored_current_bundle` | Bundle in the snapshot used to score candidates |
| `selected_bundle` | Candidate selected from that snapshot |
| `committed_from_bundle` | Actual replaced bundle, or scored bundle when no commit occurs |
| `commit_mode` | `none`, `cas` or `ticket` |
| `cas_failures` | Failed CAS attempts before the outcome |

For a normal CAS, scored and committed-from bundles agree and the event records
the exact potential/system-cost delta. A no-commit event records zero state
delta. A ticket event reports both deltas as `None`, because its decision may be
stale when applied.

Persistence is deliberately outside Core. Evaluation code can implement a sink
that writes JSONL, CSV or another experiment format.

## Adapter contract

A data adapter supplies:

- opaque `ResourceId` values that Core never parses;
- an undirected `InteractionGraph` with symmetric non-negative weights, zero
  for missing cross-edges and separate direct-collision weights;
- a `DelayProvider` returning finite, non-negative, nondecreasing `d_r(k)` for
  integer occupancy `k >= 0`;
- a non-empty `CandidateSet` for every participating agent.

Graph storage, canonical edge encoding and delay coefficient formats must stay
behind these contracts.

## Tests

From `artifact/`, run only the Core suite with:

```powershell
python -m unittest discover -s tests/game -t tests -p "test_*.py"
```

The suite covers exhaustive potential identities, full-allocation versus local
snapshot scoring, convergence, seeded stochastic behavior, CAS contention,
ticket fallback, event replay and ledger consistency.
