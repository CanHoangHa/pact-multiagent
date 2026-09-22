# Manuscript V1 Reviewer Revision Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Revise manuscript v1 from a defensively written protocol-style draft into a persuasive FSE research paper with sharper significance, positioning, theory focus, and finding-led results, without weakening the evidence boundary.

**Architecture:** Keep the current scientific object and equations, but reorganize the story around problem significance, the allocation abstraction, and the two-price insight. Move artifact-internal detail out of the main paper, expand audited related work, and reserve empirical prose for renderer-backed confirmatory findings.

**Tech Stack:** ACM `acmart` LaTeX, BibTeX, existing generated-artifact macros, Poppler PDF inspection.

**Spec:** `manuscript/research/2026-09-21-paper-review-v1.md`

## Global Constraints

- Preserve static placement as the evaluated object; do not introduce scheduling, queueing, throughput, latency, patch-correctness, or end-to-end agent claims.
- Preserve the immutable-demand invariant `pi_i(a_i)=D_i`, the `2 gamma` pair-cost convention, the separation of workload graph `H` from interaction graph `G`, and repository-level inference.
- Main-paper empirical claims may use only generated artifacts with `evidence_class=confirmatory` and `reportable=true`.
- Do not hand-enter measured values, intervals, rankings, or finding labels.
- Keep draft mode readable and submission mode fail-closed when required generated artifacts are absent.
- Every added citation must be verified in `manuscript/reference-audit.md` before it is cited.
- Remove implementation identifiers from the main paper unless they define the scientific method; code paths, registry/checksum names, CLI flags, and test counts belong in artifact documentation.
- Keep the initial submission within 18 content pages plus the permitted reference allowance; remeasure after every structural task.
- Keep Data Availability after Conclusion and preserve double-anonymous wording.

## Target Narrative and Page Budget

| Section | Target | Revision intent |
|---|---:|---|
| Abstract | 0.4 page | Problem, gap, mechanism, strongest finding, one boundary |
| Introduction | 1.3 pages | Importance, users, abstraction, insight, three contributions |
| Background and Related Work | 1.6 pages | Four literature groups plus explicit comparison table |
| Problem Formulation | 1.5 pages | Demand, placement, cost, `H/G`, candidate invariant |
| PACT Mechanism | 1.7 pages | Two prices, activation pseudocode, stopping/tie rules |
| Analysis | 2.0 pages | Alignment result, proof intuition, one non-obvious boundary |
| Experimental Method | 2.3 pages | Workload, baselines, factors, outcomes, inference |
| Results | 3.0 pages | Finding-led RQ answers and figures/tables |
| Discussion and Threats | 1.3 pages | Interpretation, limits, transfer conditions |
| Conclusion | 0.4 page | Positive bounded takeaway |
| Float/buffer | 2.5 pages | Overview, comparison, results, page drift |

## Review Focus

1. **Significance drift:** the rewrite must explain who consumes a placement decision and why it matters before listing boundaries.
2. **Novelty inflation:** related work must distinguish the new combination and abstraction from classical potential games, conflict prediction, schedulers, and coding-agent systems without claiming priority unsupported by citations.
3. **Theory overclaim:** exact alignment must remain conditional; price of stability, convergence, and log-linear claims must not be presented as the main novelty.
4. **Artifact prose leakage:** internal field names, code paths, checksums, registry IDs, and live freeze blockers must not remain in reviewer-facing scientific prose.
5. **Result fabrication:** finding headlines must be generated or written only after confirmatory artifacts exist; draft builds must continue to expose missing evidence.

---

### Task 1: Rewrite the title, abstract, introduction, and contributions

**Files:**
- Modify: `manuscript/main.tex`
- Modify: `manuscript/sections/final_framing.tex`
- Check: `manuscript/research/live-evidence-audit-2026-09-20.md`

**Produces:** A positive opening narrative and exactly three scientific contributions.

- [ ] **Step 1: Choose the precise title**

Use one of these forms and keep “static placement” explicit:

```text
PACT: Potential-Game Coordination for Static Placement of Concurrent Software Tasks
PACT: Pricing Congestion and Conflict in Repository-Aware Task Placement
```

Prefer the first unless the related-work audit shows that “repository-aware” is necessary to distinguish the closest work.

- [ ] **Step 2: Rewrite the abstract around five sentences**

Use this order: software-engineering problem; missing allocation abstraction; PACT mechanism and exact-alignment result; confirmatory design and strongest generated finding; one interpretation boundary. In the pre-results draft, the fourth sentence must state that results are pending rather than synthesize a value.

- [ ] **Step 3: Rewrite the first three introduction paragraphs**

Answer, in order: where the allocation decision occurs; who consumes it; why poor placement matters; why co-change evidence is a plausible structural signal; why local pricing is preferable to a single centralized assignment policy in the intended setting.

- [ ] **Step 4: Consolidate negative scope language**

Keep one compact boundary paragraph in Introduction. Delete repeated “not throughput/not patch correctness/not end-to-end” wording from the rest of Introduction and Positioning; retain the detailed boundary only in Threats.

- [ ] **Step 5: Replace four contributions with three**

Use these contribution classes:

1. a static-placement formulation for fixed software-task demands;
2. the two-price mechanism and its exact-potential characterization, including the meaningful boundary of the result;
3. confirmatory evidence about effectiveness, boundary conditions, and distance to centralized/exact references.

Describe JSONL, provenance, and preregistration as evaluation strengths, not standalone contributions.

- [ ] **Step 6: Verify the narrative contract**

Run:

```bash
rtk rg -n "not throughput|not patch correctness|not an end-to-end|no time axis" manuscript/main.tex manuscript/sections/*.tex
```

Expected: at most one compact occurrence in Introduction and the detailed treatment in Threats; no repeated defensive refrain in Methodology or Conclusion.

### Task 2: Expand and sharpen related work

**Files:**
- Modify: `manuscript/sections/final_framing.tex`
- Modify: `manuscript/references.bib`
- Modify: `manuscript/reference-audit.md`
- Create only if the table cannot fit inline: `manuscript/sections/related_work_comparison.tex`

**Produces:** Four literature groups and one reviewer-readable comparison against the closest work.

- [ ] **Step 1: Build a primary-source shortlist**

Collect and verify sources for:

1. concurrent/parallel software changes and merge-conflict prediction;
2. multi-agent coding and coordination mechanisms;
3. repository-aware task scheduling, workspace isolation, and CI-resource allocation;
4. congestion games, marginal-cost pricing, graph partitioning, and resource allocation.

Target 18--25 audited references in the final bibliography, prioritizing primary papers and surveys only when they provide necessary taxonomy.

- [ ] **Step 2: Audit every new bibliography entry before citation**

For each source, record author, title, venue, year, pages/article number, DOI or canonical primary URL, and verification date in `reference-audit.md`; only then add the BibTeX entry and citation.

- [ ] **Step 3: Rewrite related work by decision problem**

For each group, state: the decision being made, whether it has a time axis, its objective, its evidence/input, and why it is adjacent or directly comparable to PACT.

- [ ] **Step 4: Add one compact comparison table**

Use columns:

```text
Work family | Time axis | Decision | Conflict signal | Objective | Relationship to PACT
```

Use families rather than a long list of systems. Include PACT as the final row. Do not claim “first” unless the audited sources justify it.

- [ ] **Step 5: Make the novelty claim explicit and bounded**

End Related Work with one paragraph identifying the new combination: immutable-demand placement, replica-indexed repository and validation resources, joint congestion/conflict pricing, and a common static-allocation evaluator.

- [ ] **Step 6: Verify citation integrity**

Run:

```bash
rtk bibtex build/main
rtk rg -n "Warning--|undefined" manuscript/build/main.blg manuscript/build/main.log
```

Expected: no invented/missing citation; remaining optional BibTeX metadata warnings are listed for cleanup in Task 7.

### Task 3: Compress theory and foreground the non-obvious insight

**Files:**
- Modify: `manuscript/sections/draft_theory.tex`
- Keep as artifact documentation: `docs/THEORY_IMPLEMENTATION_MAP.md`

**Produces:** A shorter main-paper theory section centered on externality alignment, not theorem count.

- [ ] **Step 1: Preserve the formulation core**

Keep immutable demand, candidate placement, occupancy, pair exposure, `H/G` separation, normalized exposure, and the `2 gamma` social-cost convention.

- [ ] **Step 2: Add compact PACT activation pseudocode**

Use existing LaTeX primitives rather than adding an algorithm package. The pseudocode must show: read local state, score candidates with both prices, deterministic tie-breaking, epsilon-improvement check, commit, and stopping condition.

- [ ] **Step 3: Keep one central proposition and proof sketch**

Retain the two-price unilateral-difference identity and the telescoping/pairwise proof intuition. State clearly why pair exposure makes the extension nontrivial relative to a standard anonymous congestion game.

- [ ] **Step 4: Reduce secondary theory**

Compress necessity, price of stability, convergence, and log-linear behavior into a single “Consequences and boundaries” subsection. Keep formulas only when they support a later empirical interpretation.

- [ ] **Step 5: Remove artifact internals from the main paper**

Delete the theorem-to-implementation table and prose naming Python files, classes, tests, CAS retry machinery, or ticket fallback. Point once to the replication package/theory ledger instead.

- [ ] **Step 6: Retain decision-relevant implementation semantics**

Keep tie-breaking, stopping rule, candidate invariant, per-activation complexity, baseline semantics, and the ILP objective plus principal constraints. Move low-level supervision and solver-process details to artifact documentation.

- [ ] **Step 7: Check the theory page budget**

Compile and inspect the pages covering Problem Formulation, PACT, and Analysis. Expected combined length: at most 5.2 pages before result figures are added.

### Task 4: Rewrite Methodology as scientific design rather than runtime specification

**Files:**
- Modify: `manuscript/sections/final_methods.tex`
- Modify: `manuscript/sections/final_data_availability.tex`
- Reference only: `artifact/configs/runtime_protocol_v5.yaml`
- Reference only: `docs/PLAN.md`

**Produces:** A method section organized around validity and estimands, with audit details moved out of the narrative.

- [ ] **Step 1: Reorder Methodology**

Use this sequence: workload construction; placement space; methods/baseline semantics; experimental factors; outcomes; estimands and statistics; reproducibility statement.

- [ ] **Step 2: Delete internal governance prose**

Remove live freeze blockers, protocol-version narration, registry/checksum field names, internal evidence fields, full JSONL inventory, and package handoff status from the main text.

- [ ] **Step 3: Replace audit prose with one evidence sentence**

Use the scientific equivalent of:

```text
All reported values are generated from preregistered confirmatory traces; pilot and diagnostic executions are excluded.
```

Keep exact field names and validation rules in the artifact documentation, not in the paper.

- [ ] **Step 4: Strengthen methodological rationale**

Explain why co-change supplies `G`, why target overlap supplies `H`, why repository is the unit of generalization, why the 10% SESOI is meaningful, and why ILP is restricted to verified small instances.

- [ ] **Step 5: Present baselines as scientific contrasts**

For each baseline, state the mechanism dimension it isolates. Avoid internal method IDs in running prose; put exact registered names in an artifact table or footnote only if needed for reproduction.

- [ ] **Step 6: Shorten Data Availability**

State what the anonymous package contains and what will be released. Remove current-checkout status narration from the reviewer-facing section.

- [ ] **Step 7: Scan for implementation leakage**

Run:

```bash
rtk rg -n "\.py|CoordinationMethod|evidence_class|reportable|checksum|registry|NOT_RUN|k_max|runtime-confirmatory|CLI|--" manuscript/main.tex manuscript/sections/*.tex
```

Expected: no artifact-internal identifier in scientific prose unless it is essential to reproduce a registered method.

### Task 5: Convert Results into finding-led RQ answers

**Files:**
- Modify: `manuscript/sections/final_methods.tex`
- Modify only after confirmatory generation: `manuscript/generated/*.tex`
- Modify only through renderers: `manuscript/figures/generated/*`

**Consumes:** Sealed confirmatory statistics and generated artifacts.

**Produces:** One evidence-backed finding block per RQ, with no hand-entered result.

- [ ] **Step 1: Define the generated finding contract before data arrive**

Each RQ artifact must provide: finding sentence, effect size, 95% interval, strongest comparator, mechanism explanation input, and boundary/null/negative condition. Missing fields must make submission build fail.

- [ ] **Step 2: Use a fixed four-part RQ structure**

For each RQ:

1. bold finding headline;
2. effect size and uncertainty;
3. comparison with the strongest relevant baseline and mechanism interpretation;
4. boundary, null, negative, or failure-status result.

- [ ] **Step 3: Keep figures subordinate to findings**

Introduce each table/figure as evidence for the finding. Do not write a sequence of “Table X shows” or “Figure Y shows” paragraphs.

- [ ] **Step 4: Preserve fail-closed generation**

Draft mode may show explicit missing-artifact messages. Submission mode must fail if any workload, primary, optimality, ablation, scaling, or finding artifact is absent.

- [ ] **Step 5: Reconcile Abstract and Conclusion only after Results stabilize**

Copy no number manually. Use generated macros for the primary effect and interval, then write the abstract/conclusion interpretation against those macros.

- [ ] **Step 6: Verify provenance**

Run the repository reproduction entry point and confirm every manuscript result descends from confirmatory JSONL through episode CSV and statistics output. Expected: no pilot, candidate, audit-only, or builder-smoke row reaches the paper.

### Task 6: Consolidate Discussion, Threats, and Conclusion

**Files:**
- Modify: `manuscript/sections/final_threats_conclusion.tex`
- Modify: `manuscript/sections/final_framing.tex`

**Produces:** One interpretation section, one non-repetitive threat section, and a positive bounded conclusion.

- [ ] **Step 1: Add a short Discussion lead**

Interpret what joint pricing reveals about allocation, when centralized methods retain an advantage, and which workload properties delimit PACT's benefit.

- [ ] **Step 2: Keep each limitation in one place**

Introduction gets one scope paragraph; Threats owns the detailed construct/internal/external/conclusion limitations; Conclusion gets one boundary sentence only.

- [ ] **Step 3: Remove protocol-status prose from Threats**

Threats should discuss scientific failure modes, not current pilot/freeze readiness or internal artifact statuses.

- [ ] **Step 4: Rewrite Conclusion around the research insight**

Lead with what the formulation and evidence teach about repository-aware placement. Mention reproducibility as support, not as the final takeaway.

- [ ] **Step 5: Check repetition**

Search the built PDF text for repeated boundary phrases and remove near-duplicates while preserving the two required placements: Introduction and Threats.

### Task 7: Clean submission presentation and enforce the page budget

**Files:**
- Modify: `manuscript/main.tex`
- Modify: `manuscript/references.bib`
- Modify as needed: `manuscript/sections/*.tex`
- Verify: `manuscript/build/main.pdf`

**Produces:** A clean anonymous ACM draft with no placeholder metadata or layout defect.

- [ ] **Step 1: Confirm the official ACM/FSE settings**

Recheck the live FSE 2027 CFP immediately before editing. Record the verified template, page limits, reference allowance, and Data Availability treatment in the manuscript plan notes.

- [ ] **Step 2: Add verified CCS concepts**

Use ACM's CCS tool; do not invent concept IDs. Keep keywords aligned with the final title and contribution statement.

- [ ] **Step 3: Remove placeholder publication metadata**

Eliminate fake volume/article/DOI footer content without disabling required anonymous review metadata. Use the venue's documented `acmart` review configuration.

- [ ] **Step 4: Resolve bibliography warnings**

Complete required publisher/address fields only from verified primary records; do not guess missing metadata.

- [ ] **Step 5: Rebalance pages**

Cut artifact detail and repeated defensive prose before shortening motivation, proof intuition, related-work comparison, findings, or threats. Target at most 17.5 content pages before upload to retain reflow margin.

- [ ] **Step 6: Run the full build**

Run from `manuscript/`:

```bash
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex
rtk bibtex build/main
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main.tex
rtk pdfinfo build/main.pdf
```

Expected: exit code 0, no undefined citation/reference, correct page size, and content-page count within the verified limit.

- [ ] **Step 7: Inspect every rendered page**

Render with Poppler and inspect title metadata, tables, equations, captions, section transitions, references, headers, and footers. Expected: no clipping, unreadable table, fake DOI, author identity, or placeholder string.

### Task 8: Run the final adversarial paper gate

**Files:**
- Verify: all manuscript sources and generated artifacts
- Update: `manuscript/AI_USE_LOG.md`
- Update if citations changed: `manuscript/reference-audit.md`

**Produces:** A submission candidate whose claims, evidence, anonymity, and presentation have independent gates.

- [ ] **Step 1: Run the claim-to-evidence audit**

For every Abstract claim and contribution, record the theorem, generated artifact, or implementation evidence that supports it. Remove or weaken any row without evidence.

- [ ] **Step 2: Run submission mode**

```bash
rtk pdflatex -interaction=nonstopmode -halt-on-error -jobname=submission-check '\def\submissionbuild{1}\input{main.tex}'
```

Expected after confirmatory generation: exit code 0. Before confirmatory generation: a deliberate error naming the first missing generated artifact.

- [ ] **Step 3: Run anonymity and leakage scans**

Scan LaTeX, generated tables/figures, PDF metadata, and the reviewer package for author names, email/domain, institution/lab, username, home path, hostname, repository namespace, public project URL, `.git`, remotes, and commit metadata.

- [ ] **Step 4: Run repository hygiene checks**

```bash
rtk git diff --check
rtk git status --short
```

Expected: no whitespace error; every changed file is intentional; build output and local worktrees remain excluded from the reviewer package.

- [ ] **Step 5: Conduct a fresh reviewer pass**

Score originality, significance, soundness, evaluation, presentation, and related work without using implementation context unavailable to reviewers. The revision is ready for submission review only if no category remains below 3/5 and no claim depends on non-confirmatory evidence.

## Recommended Execution Order

1. Task 1: narrative and contributions.
2. Task 2: related work and positioning.
3. Task 3: theory compression and scientific pseudocode.
4. Task 4: methodology rewrite.
5. Task 6: discussion/threats/conclusion de-duplication.
6. Task 7 steps 1--5: format and page-budget stabilization.
7. Task 5: result findings, only after confirmatory artifacts are sealed.
8. Task 7 steps 6--7 and Task 8: final build and adversarial gate.

## Self-Review Result

- Review items 1--8 are each mapped to a task.
- Result-dependent work is isolated in Task 5; no other task requires fabricated or projected values.
- Main-paper versus artifact boundaries are explicit.
- The plan creates no new tooling dependency; pseudocode and comparison tables reuse existing LaTeX primitives.
- The plan preserves the current evidence guard while removing its internal vocabulary from reviewer-facing prose.
