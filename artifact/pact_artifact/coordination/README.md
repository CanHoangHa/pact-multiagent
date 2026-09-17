# Coordination method contract

This package is the common allocation-level boundary between PACT, baselines
and evaluation code. A baseline implements `CoordinationMethod`; it does not
import or imitate `PactEngine`.

```python
class BaselineMethod:
    @property
    def name(self) -> str:
        return "baseline-id"

    def run(
        self,
        instance: CoordinationInstance,
        budget: RunBudget,
    ) -> CoordinationResult:
        ...
```

Evaluation code invokes every implementation through:

```python
result = run_coordination(method, instance, budget)
```

The runner verifies that the result respects the shared agent set, feasible
candidate bundles and decision budget.

`CoordinationResult` has deliberately few common fields:

| Field | Meaning |
| --- | --- |
| `final_allocation` | Feasible allocation produced by the method |
| `decisions` | Method-level allocation decisions consumed |
| `termination` | Completed, converged, budget exhausted or timed out |
| `diagnostics` | Finite scalar values specific to the method |

## Fair-comparison invariants

- Every method receives the same immutable candidate mapping, graph, delays,
  game configuration and explicit initial allocation.
- Under the runtime protocol, `RuntimeRunSpec` supplies the effective runtime
  seed and activation order. `budget.seed` is populated from that contract;
  it is never taken from a frozen manifest's legacy `seed` field.
- The final allocation must contain exactly the input agents, each assigned a
  bundle from its own `CandidateSet`.
- Evaluators derive cost and outcome metrics from `final_allocation`; methods do
  not self-report authoritative system cost.
- Method-specific values belong in configuration or scalar `diagnostics`, not
  in the common Protocol.

PACT-specific settings such as temperature, epsilon, activation policy and CAS
retry count live in `PactMethodConfig`. `PactMethod` translates its engine
result into the neutral result and exposes CAS/fallback counters only as
diagnostics.

```python
method = PactMethod(PactMethodConfig(temperature=0.0, epsilon=0.0))
result = run_coordination(
    method,
    instance,
    RunBudget(seed=2027, max_decisions=1_000),
)
```

`RunBudget` v0 standardizes seed and decision count. Solver wall-clock limits
remain method configuration until the episode harness has a common timeout and
cancellation model.

This interface covers allocation-level methods. Workflow, inference-proxy and
real-agent baselines require a higher-level episode harness and should not be
forced to masquerade as bundle allocators.

## Construction/runtime separation

Schema-v2 manifests retain `seed` and `activation_order` as immutable legacy
construction/canonical provenance because those fields are part of the frozen
manifest checksum. The new adapter requires an explicit `RuntimeRunSpec` and
uses its validated order to build `CoordinationInstance`; `AllocationRunner`
uses its runtime seed for `RunBudget` and stamps both runtime and construction
identities into the trace. The only path that uses the legacy fields
operationally is the explicitly named `adapt_legacy` compatibility adapter.
