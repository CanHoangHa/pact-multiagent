# Theory-to-implementation map

**Status:** executable audit for the narrowed FSE static-allocation manuscript.  A row
marked `not instantiated` must not be presented as an implementation guarantee or an
empirical finding.

| Analysis claim | Required hypotheses | Implementation path | Executable evidence | Verdict / manuscript treatment |
|---|---|---|---|---|
| Theorem 4.2(a): untolled finite congestion/conflict game admits an exact potential | finite candidate sets; symmetric, nonnegative interaction; common delay functions; uniform pair charging | `game/cost.py::untolled_potential`, `private_cost` | exhaustive deviation cases in `tests/game/test_potential.py`; symmetry/invalid-input tests in the game suite | holds for the frozen bundle model |
| Proposition 4.4: both externality prices align a unilateral priced-cost change with system-cost change | nondecreasing delays; symmetric interaction; serialized state scored at commit; uniform conflict charge | `game/pricing.py`, `game/cost.py`, snapshot pricing in `game/ledger.py` | exhaustive delta test plus independent telescoping/conflict oracle and 100 generated cases in `tests/game/test_theory_gates.py` | holds for aligned CAS commits; ticket fallback excluded |
| Proposition 4.4 corollary: priced potential and social-cost minimizers coincide | Proposition 4.4 hypotheses | `priced_potential`, `system_cost` | exhaustive equality in `tests/game/test_potential.py`; independent oracle in `test_theory_gates.py` | holds for the frozen cost convention |
| Theorem 4.5: price of stability is one | positive optimum for ratio wording; global minimizer exists in finite space | common candidate sets and system objective | exhaustive check that every global minimizer is a priced pure Nash equilibrium in `test_theory_gates.py` | holds; state equality of minima when optimum is zero, not a ratio |
| Corollary 4.6: Gibbs/log-linear stationary concentration | positive temperature; unfiltered serialized updates; irreducible finite chain; no ticket fallback | `game/dynamics.py::log_linear_*`; `PactLogLinear` | Gibbs probability-ratio, stability and seeded sampling tests in `tests/game/test_log_linear.py` | holds with stated restriction; RQ3 uses a fixed-budget final state and does not claim measured stationarity |
| Proposition 4.7: affine-cost price-of-anarchy upper bound | affine delays and the proposal's conflict-degree assumptions | no dedicated bound calculator in the artifact | none | not instantiated; omit from the narrowed main-paper contribution set or state as idealized prior analysis only |
| Theorem 4.8(a-b): finite-step convergence of serialized improving core | temperature zero; fair serial activation; aligned commit; finite action space; epsilon-improving moves | round-robin `PactEngine.run`, best response and convergence detector | potential monotonicity/exhaustive deltas plus finite-range bound test in `test_theory_gates.py` | holds for deterministic fallback-free PACT |
| Theorem 4.8(c): degradation with at most F ticket fallbacks | all preceding hypotheses between fallbacks; each fallback changes potential by at most its finite range | bounded CAS attempts and ticket commit in `game/engine.py`; structured fallback trace | CAS retry/fallback stress tests and fallback counts; no adversarial exhaustive F-fallback sequence generator | holds with stated restriction as an idealized finite-state bound; do not claim fallback improves quality |
| Proposition 4.9: per-activation complexity independent of repository size | at most K candidates, bundle size B, graph degree Delta; indexed snapshot reads | candidate read sets and snapshot scoring | read-set and integration tests in `tests/game/test_ledger.py` | holds with stated restriction; report `O(K B Delta)`, not constant time |
| Remark 1: non-uniform conflict charging can break exact alignment | asymmetric charging coefficients | intentionally not supported by configuration | explicit non-uniform counterexample in `test_theory_gates.py` | holds as a negative result |
| Heterogeneous-agent additive-offset result and load-dependent counterexample | heterogeneity model from proposal section 4.2 | frozen implementation exposes no heterogeneous delay/charge API | none | not instantiated; remove from narrowed manuscript analysis |
| Strategic manipulation bounds from proposal section 4.6 | declared reporting/action game and strategic agent model | static allocation runner has truthful frozen manifests and no strategic reporting action | none | not instantiated; related theory only, not an artifact guarantee |

## Cross-layer cost-convention check

The common system objective is enumerated once per unordered task pair at `2 gamma`.
`coordination/evaluator.py` recomputes that convention, and
`coordination/methods/ilp.py` uses it in the MILP objective and re-scores incumbents with
the common function. Tiny-instance enumeration tests and the evaluator discrepancy
field prevent an ILP/evaluator drift from being reported silently.
