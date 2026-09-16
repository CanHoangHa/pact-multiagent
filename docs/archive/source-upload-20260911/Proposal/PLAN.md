# PLAN.md — PACT: Potential-Game Coordination of Parallel Coding Agents via Externality Pricing

**Last updated: 2026-08-24**

**Format note (round 7):** the manuscript is in FSE's mandated `acmsmall` single-column template,
targeting **FSE 2027**. Total 21pp: body **18** against an 18pp limit and references **~3.2** against 4 --- **within
budget**, closed by a line-by-line tightening pass (widow elimination plus de-duplicating the
progress-invariance discussion that appeared at length in both §3 and §7) after the structural
relocations. RQ4 and the graph-noise axis were also relocated to supplement Appendix K, restated there as
RQ5/H5. Figure 1 and Table 1 remain in the main body. Long proofs, the
strategic-agent results, the untolled-game results, baseline specifications, the ablation table, both
figures beyond Figure 1, and the design-model equations now live in `manuscript/supplement.tex` (15pp,
12 appendices A–L, standalone, submitted separately as the CFP requires).

**Figure 1 (final form).** Figure 1 is **two-tier**, matching the sibling paper P4 (StackRepair): the
abstract five-stage PACT pipeline on top, and below it — connected by dotted leader lines — a concrete
three-agent instance in exact arithmetic under $d(k)=3k$ (Nav/Fix/Test all on `auth.py` + `ci-1`; Cost
$54 \to 30$, a 44\% drop; $\Delta\Phi_\pi = \Delta c^\pi_{\text{Test}} = -24$). The worked-example tier had
been demoted to a supplement appendix during the compression pass; it is back in the body, paid for by
relocating §4.2's Milchtaich prior-work boundary paragraph into supplement Appendix C (a 5-line summary
plus a pointer remains in the body). Old supplement Appendix M (design-sensitivity generating model) is
now Appendix L; the old Appendix L (worked instance) is gone, its content having moved into the figure.

Plan to replace every assumed number in `manuscript/` with a measured one. See `others/notes.md` for the
generating model behind each assumed value (and for the list of numbers *deleted* during the review loop),
and `reviews/final-review.md` for the adversarial critique this plan is meant to address.

**Updated after the four-round internal loop, then again after the external review and rounds 5–6
(2026-08-24).** Changes since the four-round version: the baseline set grew from 10 to **14**, three of
them **real published systems** (CoAgent, HiveMind, CONCUR) plus a worktree+lock+OCC arm; the theory
section gained a corrected heterogeneity treatment (Props. 4.4/4.5 replacing the withdrawn
rank-consistency/Milchtaich claim) and a corrected higher-order necessity result (Cor. 4.3 + Remark 1);
five externally verified citations were added; and the longest proofs plus the strategic-agents
subsection moved to a standalone, separately-submitted `manuscript/supplement.tex`. Holm correction is
now over **13** contrasts, not 9, which changes every MDE number in §6.3. The inventory below reflects
the current manuscript.

## 1. Artifact inventory (every table/figure -> the experiment that would produce it)

| Manuscript artifact | Label | Current assumed headline | Producing experiment |
|---|---|---|---|
| Figure 1 — Framework + worked example | `fig:overview` | **Nothing to replace.** The example is exact arithmetic under d(k)=3k (Cost 54→30, ΔΦ_π = Δc^π = −24), not an estimate | none — it is a derivation |
| Table 1 — Baselines | `tab:baselines` | (descriptive, no numbers) | B1–B14 below (fourteen baseline implementations) |
| Table 2 — Operating points, N=32 | `tab:operating-points` | PACT: 28.2 tasks/hr, PoA 1.18; CoAgent 23.9 / 1.38; learned central 24.9 / 1.34; conflict-predict 21.7 / 1.54 | E1: full factorial run, N=32 medium-overlap cells, all 14 methods |
| Table 2, row **CoAgent (MTPO)**\* | `tab:operating-points` | 23.9 tasks/hr, 22.6 / 29.4 min, 2.2 conflicts/100, 7.4% dup, 198 wasted-min, 71.5% util, PoA 1.38 — **projected**, anchored to CoAgent's reported 1.4× speedup over serial / within-5%-of-serial correctness / near-serial token cost (arXiv 2606.15376), transposed onto our FIFO arm's 17.05 tasks/hr | **E1-CoAgent**: re-implement MTPO (launch-time serialization order, order-filtered reads, speculative in-place writes, notify-and-repair rather than abort) against the same testbed and run every N×overlap×capacity cell. Until then the row is an anchored projection, **not** a measurement of CoAgent |
| Table 2, row **HiveMind**\* | `tab:operating-points` | 14.0 tasks/hr, repository-contention columns held **equal to no-coordination by construction** — **projected**, anchored to HiveMind's reported 48–100% wasted-compute elimination (arXiv 2604.17111) applied to an assumed 8% residual endpoint-error loss | **E1-HiveMind**: re-implement the proxy's five primitives (admission control, rate-limit tracking, AIMD backpressure + circuit breaking, token budgets, priority queues) in front of the agent harness and run the same cells. This row encodes a **falsifiable prediction** (an API-channel controller does not fix file/CI contention); the run is what tests it |
| Table 2, row **CONCUR**\* | `tab:operating-points` | 15.8 tasks/hr, conflict columns held at no-coordination's — **projected**, anchored to CONCUR's conservative reported 1.9× batch-inference throughput (arXiv 2601.22705) passed through an Amdahl form at inference fraction f=0.35 → 1.20× episode-level | **E1-CONCUR**: re-implement KV-cache-pressure-driven agent admission control at the inference layer and run the same cells. Same falsifiable prediction as HiveMind |
| Table 2, row **Worktree + lock + OCC** | `tab:operating-points` | 18.1 tasks/hr, 1.9 conflicts/100 (**best in column**), 15.3% dup | **E1-OCC**: per-agent checkout, two-phase locks on contested resources, optimistic validate-and-retry on commit |
| Figure 2 — Throughput vs N (bar) | `fig:throughput-bar` | PACT 8.66→31.75; CoAgent 8.21→24.10 across N (CoAgent's **shape** is the design model's, only its N=32 point is anchored) | E1, all N in {4,8,16,32,64} |
| Figure 3 — PoA vs N (line) | `fig:poa-line` | PACT PoA 1.09→1.28; CoAgent 1.13→1.66 across N | E1 + E3 (ILP exact optimum, N<=16 only; ratios at N in {32,64}) |
| Table 3 top — Ablation | `tab:ablation` | PoA 1.18 / 1.31 / 1.35 / 1.42 / 1.29 / 1.24 | E4: re-run PACT ablating **each price separately** (not one "no tolls" arm), the dependency term, and asynchrony, on the same N=32 cells |
| Table 3 bottom — Graph noise | `tab:ablation` | PoA 1.18 (eta=0) → 1.49 (eta=50%) | E5: rewire interaction-graph edges at eta in {0,10,25,50}% and re-run |
| §6.1 log-log elasticity | (inline) | PACT 0.06, no-coordination 0.38 | S4: OLS of log(P95/reference) vs log(N) on real per-episode data |
| §5.3 potential monotonicity (T=0) | (inline) | 100% in the T=0, abort-free regime only | S5: instrument Algorithm 1 to log sign(ΔΦ_π) at every committed move; **scope to T=0 and abort-free** — the log-linear branch raises Φ_π by design and the CAS fallback admits non-improving moves |
| §5.3 stationary check (T>0) | (inline) | visit-frequency ratio = exp(−ΔCost/T) | S6: **new** — log allocation visit frequencies under log-linear dynamics and test against the Gibbs ratio Corollary 4.6 predicts |
| §6.2 Remark 1 point prediction | (inline) | gap = γ·Σ_{i<j} c_ij(a) exactly, at every allocation | S7: **new, primary theory test** — in the "− conflict price" arm, log Φ and Cost at every move and check the identity per move |
| §6.3 minimum detectable effect | (inline) | MDE ≈ **0.83**·SD_d (13 contrasts, not 9) | S8: estimate SD_d from the TravisTorrent calibration subsample **before** the run; fire the pre-specified two-stage expansion — 20→40 repositories if SD_d > 16.2%, 40→56 if > 22.9% |
| §6.1 anchoring derivations | (inline) | 1.4×17.05=23.9; 13.2×1.059=14.0; 13.2×1.20=15.8 | **Nothing to replace by re-derivation** — these are transpositions of *other papers'* real numbers into our metric space. Only E1-CoAgent / E1-HiveMind / E1-CONCUR replace them, and replacing them is the point |
| **Progress-invariance validation** | Assumption 3.1, §8 | *no number exists* | **P0 (new, must precede E1)**: pilot measuring task success as a function of realized footprint size on held-out repositories. If success is monotone in footprint, Assumption 3.1 fails, the game analysed is not the game played, and §4's guarantees do not apply to the deployment. The paper now says this explicitly |

\* Rows marked \* in the manuscript carry a per-row `$^\ast$` marker and a caption sentence stating they
are projections anchored to those systems' own reported figures, not measurements taken here. **These are
illustrative numbers anchored to each baseline's reported real-world performance characteristics; they
were not measured on PACT's benchmark and each transposition crosses a change of workload, metric space
and bottleneck.** They must be replaced by E1-CoAgent / E1-HiveMind / E1-CONCUR before any comparative
claim is made.

### Removed from the inventory during the loop (do not reinstate)
`§6.4 mixed-effects coefficient +11.2 [9.8,12.6]`, `§6.4 paired bootstrap 39.6%/53.2%`, `§6.4
negative-binomial IRR 0.11/0.51`, and `Figure 2's ±1 bootstrap SE bands`. These were hand-chosen intervals
presented as statistics on data that does not exist. The analysis plan in §5.4 still specifies the
estimators (mixed-effects, paired bootstrap, NB-GLMM, Holm), so they will be computed **when there is data
to compute them from** — but they no longer appear in the manuscript as numbers, and reinstating them
before the run would re-introduce the defect the loop removed.

## 2. Data acquisition plan

| Dataset | Source/URL (public) | Version/snapshot | Curation needed | License/ethics |
|---|---|---|---|---|
| Merge-Bench | arXiv:2605.25890 (Schesch & Ernst); repo linked from paper | pin to the ICPR 2026 camera-ready release commit once available, else the arXiv v1 dataset release | filter to repos with >=3 concurrent-conflict-eligible PRs for the replay arm | Public, original per-repo OSS licenses; no PII (code/commit data only) |
| SWE-smith | arXiv:2504.21798 (Yang et al.); swesmith.com, 50,000 instances / 128 repos | pin dataset release hash | sample 3,000 instances across 64 repos (stratified by repo size); verify each instance's test harness still builds | Public, MIT-family per swesmith.com |
| TravisTorrent | Beller et al. 2017, MSR; travistorrent.testroots.org | the standard 2.64M-build release | subsample 50,000 builds stratified by project size/era for delay-function calibration; discard builds with missing duration fields | Public research dataset |

## 3. Baselines (exact systems/configs)

- **No coordination / Random / FIFO / Static partition / Greedy critical-path**: implemented directly in
  `artifact/src/baselines/` as deterministic scheduling policies over the same resource/load model PACT
  uses (no external dependency).
- **Central ILP**: MILP formulation of the true `Cost(a)` minimization, solved with an open solver
  (CBC via PuLP, or Gurobi if a license is available) with a 1-hour wall-clock timeout per cell; exact only
  for N<=16, LP-relaxation lower bound used as the PoA-denominator surrogate for N in {32,64}.
- **Learned central scheduler**: a small policy (gradient-boosted trees or a shallow MLP) trained on
  simulated allocation outcomes to predict a joint allocation from all agents' pending requests; trained
  once per (overlap density, capacity) regime, evaluated out-of-sample.
- **Fixed multi-agent workflow (ChatDev/MetaGPT-style)**: a reimplementation of the published role-pipeline
  structure (designer/coder/tester roles per ChatDev; SOP-encoded roles per MetaGPT), instantiated as
  concurrent independent pipelines whose *resource requests* (not internal LLM reasoning) are fed into the
  same testbed; validated against the original open-source repos' documented behavior where feasible
  (flagged as a threat to validity if full parity isn't achievable — see `reviews/final-review.md`).
- **DRF fair share** (added during the review loop): Dominant Resource Fairness over the multi-resource
  pool (Ghodsi et al., NSDI 2011), implemented directly; fair rather than efficient by construction, which
  is what makes it informative in both directions.
- **Conflict-predict + serialize** (added during the review loop; the single most important comparator):
  a lightweight repository-feature conflict predictor in the style of Owhadi-Kareshk et al. (ESEM 2019),
  used to serialize exactly the predicted-conflicting agent pairs. This is what a team could build today
  out of the SE conflict-prediction literature, and a pricing mechanism that does not beat it has no
  practical case. Report the predictor's own precision/recall alongside the scheduling result, since the
  comparison is only meaningful conditional on the predictor being competent.
- **Worktree + lock + OCC** (added round 5): each agent in its own checkout; two-phase locks on contested
  resources; optimistic validate-and-retry on commit (Kung & Robinson). Isolates how much of any PACT gain
  is simply isolation rather than pricing.
- **CoAgent / MTPO** (added round 6; *the strongest real comparator*): re-implementation of the Monotonic
  Trajectory Pre-Order protocol of Lyu et al. (arXiv:2606.15376) — serialization order fixed at launch,
  reads served order-filtered, writes applied speculatively in place, an affected reader notified to
  re-judge and patch its plan rather than aborted, with saga-style inverses to undo and reorder misplaced
  writes. Report its own quiescence-serializability rate alongside the scheduling result, since the
  comparison is only meaningful if the re-implementation actually achieves what the paper reports.
- **HiveMind** (added round 6; *negative comparator*): re-implementation of the five OS-inspired proxy
  primitives of Agyemang et al. (arXiv:2604.17111) — admission control, rate-limit tracking, AIMD
  backpressure with circuit breaking, token-budget management, priority queuing — placed in front of the
  agent harness. Included to test the paper's own claim that the API channel and the repository channel are
  not interchangeable; a result in which HiveMind *does* reduce file/CI contention would falsify §2.1.
- **CONCUR** (added round 6; *negative comparator*): re-implementation of the KV-cache-pressure-driven
  agent admission control of Chen et al. (arXiv:2601.22705) at the inference layer. Same falsifiable
  prediction as HiveMind, one layer down.
- **PACT**: Algorithm 1 exactly as specified in `manuscript/sections/03-method.tex`, with **both** prices
  per §3.3 — the congestion price of Eq. 3 and the conflict price. Note the two branches differ: the T=0
  branch filters moves by the epsilon-improvement test, the log-linear branch commits unconditionally
  (filtering it would break the reversibility Corollary 4.6 depends on). Implement them separately.

## 4. Metrics & protocol
Definitions match `manuscript/sections/05-experimental-setup.tex` §5.3 exactly (throughput, mean/P95
completion time, conflict rate, duplicated tool calls, wasted test-minutes, utilization, PoA, convergence
steps, potential monotonicity). Protocol: factorial design over N in {4,8,16,32,64} x overlap density
{low,medium,high} x CI capacity {0.5x,1x,2x} x graph noise eta in {0,10,25,50}% x 6 seeds (raise to >=12
seeds for any P95-sensitive comparison per the Threats to Validity §8 caveat). Significance testing exactly
as specified in §5.4 (**thirteen** baseline contrasts of the fourteen baselines; central ILP is the PoA
reference, not a contrast): linear/negative-binomial mixed-effects models (repository as random intercept),
paired bootstrap (10,000 resamples), Holm correction across baseline contrasts, McNemar for binary
per-episode outcomes.

## 5. Pipeline steps (-> `artifact/` scripts)

1. `src/data/fetch_mergebench.py`, `fetch_sweSmith.py`, `fetch_travistorrent.py` — download/cache raw data.
2. `src/data/build_interaction_graph.py` — construct G=(R,E,w) per sampled repo from imports/call
   graph/co-change/coverage.
3. `src/data/build_concurrent_bench.py` — sample and assign SWE-smith tasks into the 1,800-episode
   ConcurrentSWE-Bench design.
4. `src/data/replay_overlapping_prs.py` — construct the Merge-Bench historical-PR replay arm.
5. `src/data/calibrate_delay_functions.py` — fit affine d_r(k) and C_max from the TravisTorrent subsample.
6. `src/game/*.py` — implement the cost/potential/toll model (Eq. 1-4) and Algorithm 1.
7. `src/baselines/*.py` — implement all 14 baselines, including the three published-system
   re-implementations (`coagent_mtpo.py`, `hivemind_proxy.py`, `concur_admission.py`), the
   worktree/lock/OCC stack, DRF fair-share, and conflict-predict+serialize.
7b. `src/pilot/progress_invariance.py` — **P0**, runs before everything else: vary realized footprint size
   on held-out repositories and measure task success against it. If Assumption 3.1 fails, stop and rescope
   the paper rather than running E1.
8. `src/eval/run_all_cells.py` — execute the full factorial grid, emit `results/raw_episodes.csv`.
9. `src/eval/stats.py` — compute mixed-effects/bootstrap/NB-GLMM/log-log/Holm/McNemar results ->
   `results/stats_summary.json`.
10. `src/render/render.py` — CSV/JSON -> `manuscript/generated/{tab_*.tex,fig_*.tex,macros.tex}`.
11. Wire `manuscript/main.tex` to `\input{generated/macros.tex}` and replace hardcoded tables/figures with
    `\input{generated/...}`.
12. Recompile (`pdflatex -> bibtex -> pdflatex x2`), confirm 0 undefined refs, report page count.

## 6. Compute budget, timeline, risks

- **Compute**: dominated by the central-ILP baseline (minutes/cell x ~1,000 N<=16 cells); everything else
  is CPU-only scheduling simulation, estimated 1-2 days wall-clock on a single multi-core machine
  (see `artifact/README.md`). A follow-on "real agent harness" run (actual OpenHands/SWE-agent/ChatDev
  instances executing SWE-smith tasks concurrently, rather than a scheduling-level simulation of their
  resource requests) is explicitly out of scope for this first full run and would require substantial LLM
  inference budget; flagged as future work in the paper's Conclusion.
- **Timeline**: data acquisition/calibration (2-3 days) -> testbed construction (2-3 days) -> baseline/PACT
  implementation (1 week) -> full factorial run (1-2 days compute, can overlap with implementation of later
  cells) -> stats/render/paper wiring (2-3 days) -> re-run self-review against real numbers (1 day).
  Total: roughly 3 weeks of focused effort, not 9-12 months (the original proposal's estimate covers the
  full research program including the dynamic re-routing extension and large-scale replay study; this plan
  covers only what is needed to make the current paper's numbers real).
- **Risks**:
  - *Central ILP infeasibility even at N=16* on some cells (large B, dense G) — mitigate with a tighter
    per-cell timeout and fall back to the LP-relaxation surrogate universally if needed, updating the
    paper's optimality claims accordingly (honest downgrade, not silently substituted).
  - *Learned scheduler / fixed-workflow baseline fidelity* — the self-review (item 5) already flags this;
    mitigate by validating against the original open-source ChatDev/MetaGPT/OpenHands/SWE-agent repos on a
    small subset before trusting the full-scale comparison.
  - *Progress invariance fails in the pilot (P0)* — the single largest scientific risk, promoted here from
    a footnote after the external review. If task success is monotone in footprint size, the induced game
    is not the cost-minimization game §4 analyses and PACT is a heuristic, not a mechanism with guarantees.
    Mitigation is honest rescoping (report PACT as a heuristic and the theory as a statement about a class
    of resource-allocation games), not a modelling patch.
  - *Published-baseline re-implementation fidelity* — CoAgent/HiveMind/CONCUR would be our
    re-implementations from published descriptions, not the original artifacts. Validate each against its
    own paper's headline number on its own reported workload before trusting the cross-workload
    comparison; if a re-implementation cannot reproduce its source's reported result, report that and
    downgrade the comparison rather than proceeding.
  - *Separability/symmetry assumption violation* (self-review item 4) — the real repository interaction
    data may violate Proposition 4.1's pairwise-separable, symmetric-weight assumption; if so, either (a)
    report the resulting *ordinal-only* or *approximate-potential* regime honestly (the paper's own
    "successively richer models" framing from the original proposal anticipates this), or (b) quantify the
    approximation error empirically as a new robustness axis alongside graph noise.
  - *Six seeds too few for P95/tail claims* — raise to >=12 seeds specifically for latency-tail and
    conflict-count comparisons before trusting those numbers.
  - *Negative or weak results*: if PACT does not in fact outperform the learned central scheduler at scale,
    or if the toll ablation does not show the predicted PoA gap, investigate against the theory (is
    Proposition 4.1's separability actually violated in the real data? is the toll formula implemented
    correctly per Eq. 4?) and either fix the implementation or update the paper's claims — never force the
    numbers to match the current illustrative projections (per the project's honesty gate).

## 6b. Explicitly deferred (requires real work, not writing)

These came out of the external review and rounds 5–6 and are **not** closeable by revision. Each is
recorded here so it is not silently dropped.

| Deferred item | Why deferred |
|---|---|
| Build ConcurrentSWE-Bench; run any agent | Requires constructing the benchmark and buying LLM inference; no experiment has been run |
| Progress-invariance pilot (P0) | Requires running real repair tasks at varying footprint sizes on held-out repositories |
| Compatibility audit of co-assigned SWE-smith tasks | Requires inspecting instance target states pairwise across the sampled repositories |
| Calibrate and validate h, d_r, price scale, graph uncertainty on held-out repos | Requires the TravisTorrent fit plus a held-out evaluation; none exists |
| Measure whether real alternative footprints exist per task | Requires a pilot; the paper now states this is unvalidated rather than assuming it |
| Ledger contention / staleness / fault behaviour under load | Requires an implemented ledger and a load test; currently an unmeasured external-validity threat |
| Tightness of the 3+2√2 priced bound | Requires a matching lower-bound instance; the paper now labels it an upper bound only |
| Bundle-level condition between Props. 4.4 and 4.5 | Open theoretical question; searched for, not found, and stated as open |
| Bounding residual (timing) manipulability | Open mechanism-design question; explicitly not evaluated |

## 7. Definition of done
Every row in the artifact inventory (§1) traces to a `results/*.csv` cell or `stats_summary.json` field;
`manuscript/generated/macros.tex` defines every inline number currently hand-typed in §5-§6; the paper
recompiles cleanly; `STATUS.md`'s REAL-vs-PLACEHOLDER line is flipped to "generated from the artifact run"
with a dated RUN LOG; `reviews/self-review.md` is re-run against the real numbers and any negative/weakened
claims are reflected honestly in the paper rather than hidden.
