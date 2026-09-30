# Established-baseline provenance

ALNS is the active additive secondary-family extension. MGM-2 is retained as reviewed
implementation material but is deferred and is not an active baseline or extension
run. Neither path alters the frozen runtime-confirmatory-v5 primary/ablation method
registry, candidate construction, PACT, or the common evaluator.

## ALNS

The solver uses the public `alns==7.0.0` Python framework (MIT license), released by
Niels Wouda and Leon Lan. The framework supplies the ALNS loop, simulated-annealing
acceptance, roulette-wheel operator selection, and iteration statistics. PACT owns the
complete-allocation state adapter, random/congestion/conflict destroy operators,
greedy/regret-2 repair operators, objective wiring, and trace integration.

Reference: Wouda and Lan, “ALNS: A Python implementation of the adaptive large
neighbourhood search metaheuristic”, JOSS 8(81), 5028 (2023),
<https://doi.org/10.21105/joss.05028>.

The exact package version is recorded in `pyproject.toml` and must be captured by the
extension run's package lock/environment metadata. This is an instantiation using the
published framework, not an official ALNS implementation for PACT.

The checked-in ALNS cooling factor (0.89817) is derived to reach approximately the
configured 0.001 end temperature over the 64 completed-iteration horizon; it is a
semantic schedule setting, not a value tuned on confirmatory outcomes. Repair uses
exact incremental marginal scoring on the currently assigned partial allocation.
Candidate scores, completed iterations and canonical full-objective evaluations are
reported separately; they are not interchangeable effort units with DGLS rounds.

## DGLS

DGLS is the second active additive secondary-family extension. It is an
independent clean-room implementation of Yanchen Deng, Xinrun Wang, and Bo An,
“GDBA Revisited: Unleashing the Power of Guided Local Search for Distributed
Constraint Optimization,” AAAI 2026, DOI `10.1609/aaai.v40i35.40179`.

The public behavioural reference is
<https://github.com/ycdeng-ntu/DGLS> at commit
`0c4bc46f715d735e1b52f48538ae45220e515938` (accessed 2026-09-27). No explicit
reuse licence was found; the reference source is not copied, imported, or
vendored. DGLS reuses only PACT’s validated pairwise factorization API. Its
multiplicative modifiers guide search; headline costs are recomputed from the
best original-cost allocation by the common evaluator.

## Deferred MGM-2

MGM-2 is deferred from the baseline set. Its implementation and configuration remain
available for a later, separately approved extension; no MGM-2 results should be
generated or reported under the current baseline protocol.

MGM-2 is a local in-process reimplementation of the published five-cycle protocol:
value, offer, accept/reject, gain, and confirm/deconfirm, followed by the value update.
The pairwise factorization is PACT-owned and is tested against `system_cost`.

Reference: Pearce and Tambe, “Solving Multiagent Networks using Distributed
Constraint Optimization”, AI Magazine 29(4), 2008; the MGM-2 discussion describes
the five communication cycles and coordinated two-agent moves.

The public Orange-OpenSource pyDCOP repository was inspected as a DCOP implementation
reference, but it is not vendored and is not claimed to be author-official MGM-2 code:
<https://github.com/Orange-OpenSource/pyDcop>.

For MGM-2, ``decisions`` means completed synchronous cycles.  Unilateral and joint
candidate-gain evaluations are reported separately as diagnostics; a joint domain is
never truncated halfway through because a shared generic evaluation counter was
exhausted.  These unlike counters must not be described as equal computational effort.
Logical-message diagnostics use point-to-point equivalent deliveries, with payload
units kept separate from message counts.
