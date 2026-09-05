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
- `budget.seed` is the only experiment-provided source of randomness.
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
