# Publication Figures and Submission Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Biến `manuscript/build/main_revised_2.pdf` từ draft có confirmatory results thành một submission candidate có figure/table trung thực với population thực, provenance fail-closed và audit cuối có bằng chứng tái lập được.

**Architecture:** Giữ nguyên chuỗi analysis hiện tại và sửa tại ba seam nhỏ nhất: repository-level plot summaries trong `render_figures.py`, generated prose/table trong `render_results.py`, và một verifier stdlib chạy trước LaTeX. Figure renderer chỉ được xuất các panel có support đủ; verifier recompute hash từ `artifact_manifest.json`; manuscript chỉ mô tả đúng những checks thật sự được chạy.

**Tech Stack:** Python 3.12 stdlib, NumPy/Matplotlib đã có trong project, pytest, LaTeX `acmart`, BibTeX, Poppler, Make.

**Spec:** `manuscript/plans/2026-09-28-main-revised-2-revision-plan.vi.md`, `docs/PLAN.md`, và baseline audit ghi trong Mục 1 của plan này.

## Global Constraints

- Chỉ `evidence_class=confirmatory` và `reportable=true` được đi vào manuscript.
- Repository là đơn vị generalization; paired cells không được trình bày như independent sample size.
- Không đổi frozen protocol, cohort, estimand, method set hoặc threshold theo kết quả đã thấy.
- Không thêm dependency; dùng stdlib và dependencies đã khóa.
- Không chép tay số liệu vào `main_revised_2.tex`; mọi number/result sentence đi qua renderer.
- Không gọi density association là causal effect hoặc continuous response.
- Giữ static-allocation boundary: không claim throughput, latency, patch correctness hoặc merge-conflict prevention.
- Không reset hoặc ghi đè các thay đổi hiện có; stage named files, không dùng `git add .`.
- Mỗi commit phải chạy targeted tests và `rtk git diff --cached --check`.
- `manuscript/build/main_revised_2.pdf` là PDF canonical để audit cuối; `output/pdf/` không phải nguồn đánh giá của plan này.

## Review Focus

1. **Sparse density support:** cell có dưới 5 repositories phải bị đánh dấu unsupported và không được nối thành trend; Task 2 sở hữu test này.
2. **Task-count confounding:** density estimates phải stratify theo `task_count`; Task 2 kiểm tra không có pooled absolute-cost curve.
3. **Mixed ablation cohorts:** log-linear không được dùng chung visual scale/claim như core cohort mà không tách panel; Task 3 sở hữu test này.
4. **Stale artifact:** sửa một generated output hoặc source sau render phải làm verifier exit 2; Task 5 sở hữu test này.
5. **Partial or wrong-cwd build:** canonical target phải chạy verifier, draft/BibTeX passes và submission gate từ `manuscript/`; Task 8 sở hữu end-to-end check này.

---

## 1. Baseline đã kiểm chứng ngày 2026-09-30

- Canonical draft: `manuscript/build/main_revised_2.pdf`, 20 trang, build lúc 01:10.
- Không còn placeholder trong Results; five result PDFs và generated tables đã được nhúng.
- `artifact_manifest.json` ghi `confirmatory`, `reportable=true`, 20 repositories, 3,888 manifests và 139,968 primary paired cells.
- Tất cả source/output SHA-256 hiện tại khớp manifest.
- `artifact/tests/test_analysis_protocol.py`: 52 tests pass.
- Blocker khoa học: 76/99 exact density levels chỉ có một repository; 96/99 levels chỉ có một task count. Current connected curves không support claim “continuous density trade-off”.
- Blocker provenance: LaTeX macros chỉ kiểm tra file tồn tại; `artifact_manifest.tex` không verify hash/cohort dù prose nói build sẽ dừng khi cohort sai.
- Blocker visual: log-linear làm core ablations co cụm tại zero; Figure 1 trộn best response và log-linear vào cùng convergence flow; Figure 6 và RQ4 prose dùng hai comparator khác nhau.
- Layout debt: Table 4 float trước Results, excess whitespace, một overfull box 3.55331 pt, result tables quá dày, BibTeX còn metadata warnings.

## 2. File map và ownership

| File | Trách nhiệm sau plan |
|---|---|
| `artifact/scripts/render_figures.py` | Tạo đúng năm empirical figures từ repository-level paired summaries và support metadata |
| `artifact/scripts/render_results.py` | Tạo tables, captions và RQ finding prose dùng cùng contrast/coverage với figures |
| `artifact/scripts/render_manuscript.py` | Transactional render, manifest schema và source/output binding |
| `artifact/scripts/verify_manuscript_artifacts.py` | Verifier read-only cho reportability, content hash, source hashes và output hashes |
| `artifact/tests/test_analysis_protocol.py` | Regression tests cho aggregation, support gates, cohorts, captions và generated claims |
| `artifact/tests/test_manuscript_artifact_verifier.py` | Unit tests riêng cho verifier fail-closed |
| `manuscript/figures/system_overview.tex` | Vector source duy nhất cho conceptual system figure |
| `manuscript/main_revised_2.tex` | Call-sites, captions, float/layout, precise submission-workflow wording |
| `manuscript/generated/*` | Generated outputs; tuyệt đối không sửa tay |
| `manuscript/figures/generated/*` | Generated empirical figures; conceptual PNG cũ không còn được include |
| `manuscript/README.md` | Canonical verify/build/audit commands |
| `manuscript/AI_USE_LOG.md` | Ghi việc AI sửa renderer/figures và human verification thực tế |
| `Makefile` | Một entry point fail-closed cho verify và build |

## 3. Dependency graph

```text
Task 1 preserve baseline
  -> Task 2 density/support contract
  -> Task 3 empirical figure redesign
  -> Task 4 conceptual figure and manuscript alignment
  -> Task 5 artifact verifier
  -> Task 6 tables/layout/prose sync
  -> Task 7 deterministic regeneration
  -> Task 8 final submission audit
```

Tasks 2 và 5 có thể được review độc lập, nhưng regeneration chỉ chạy sau khi Tasks 2--6 đều pass.

---

### Task 1: Preserve the reviewed baseline

**Files:**
- Create: `manuscript/research/2026-09-30-publication-remediation-baseline.md`
- Read only: named files trong Mục 2

**Interfaces:**
- Consumes: current dirty worktree và `manuscript/build/main_revised_2.pdf`.
- Produces: inventory/hash record để chứng minh regeneration không làm mất work ngoài scope.

- [ ] **Step 1: Record named status and diffs**

Ghi `git status --short`, `git diff --stat` và SHA-256 của canonical PDF, manifests, five result PDFs và generated `.tex` vào baseline note. Không paste raw confirmatory rows.

- [ ] **Step 2: Record current validation evidence**

Run:

```bash
rtk .venv/bin/pytest -q artifact/tests/test_analysis_protocol.py
rtk git diff --check
```

Expected: 52 tests pass; whitespace check pass. Nếu fail, dừng và ghi failure trước khi sửa.

- [ ] **Step 3: Commit only the baseline note**

```bash
rtk git add manuscript/research/2026-09-30-publication-remediation-baseline.md
rtk git diff --cached --check
rtk git commit -m "docs: record publication remediation baseline"
```

---

### Task 2: Replace the invalid continuous-density contract

**Files:**
- Modify: `artifact/scripts/render_figures.py:158-314`
- Modify: `artifact/scripts/render_manuscript.py:109-210`
- Modify: `artifact/tests/test_analysis_protocol.py`

**Interfaces:**
- Consumes: primary confirmatory rows with `repository`, `task_count`, `interaction_density`, paired method outcomes.
- Produces: `_density_bin(value: float) -> str`, `_paired_density_slices(...) -> list[dict[str, object]]`, support metadata stored in the artifact manifest.

- [ ] **Step 1: Write failing unit tests for fixed density bins**

Add `test_density_bins_are_fixed_and_cover_endpoints` asserting exactly:

```text
[0.00, 0.25), [0.25, 0.50), [0.50, 0.75), [0.75, 1.00]
```

Assert `0`, `0.25`, `0.5`, `0.75`, and `1.0` map deterministically; no outcome-dependent binning.

- [ ] **Step 2: Write failing support/confounding test**

Add `test_density_slices_stratify_task_count_and_reject_sparse_repository_support` using synthetic rows across two task counts. Assert:

- grouping key contains both `task_count` and density bin;
- paired outcome is PACT minus/reference versus `independent_choice`;
- `repository_count < 5` yields `supported=False`;
- unsupported cells are returned for reporting but not for connected plotting.

Run the two tests; expected FAIL because helpers do not exist.

- [ ] **Step 3: Implement the minimum support helpers**

Implement fixed bins and repository-level paired aggregation by reusing `render_results._paired_repo_means`; do not add a dataframe abstraction. Each returned record contains:

```text
task_count, density_bin, density_midpoint, repository_count,
mean_relative_total, ci_low, ci_high, supported
```

Use the registered repository bootstrap: 10,000 resamples, seed 2027. `MIN_REPOSITORIES_PER_SLICE = 5` is a scientific display guard, not a significance filter.

- [ ] **Step 4: Bind support metadata into the artifact manifest**

Add a `figure_support.density` section containing fixed bin definitions, minimum support, repository count per cell and unsupported cells. Do not place this detail in the paper body.

- [ ] **Step 5: Verify**

Run the new tests and the complete `test_analysis_protocol.py`; expected all pass.

- [ ] **Step 6: Commit**

```bash
rtk git add artifact/scripts/render_figures.py artifact/scripts/render_manuscript.py artifact/tests/test_analysis_protocol.py
rtk git diff --cached --check
rtk git commit -m "analysis: guard density figures against sparse support"
```

---

### Task 3: Redesign the empirical figures

**Files:**
- Modify: `artifact/scripts/render_figures.py:241-391`
- Modify: `artifact/scripts/render_results.py:497-550`
- Modify: `artifact/tests/test_analysis_protocol.py`

**Interfaces:**
- Consumes: Task 2 density slice records and existing `_paired_repo_means`/`_repo_interval`.
- Produces: five renderer-owned PDFs with one consistent visual contract.

- [ ] **Step 1: Add a renderer contract test**

Add `test_submission_figures_use_registered_contrasts_and_cohort_separation`. Monkeypatch plotting primitives or inspect returned plot metadata; assert:

- `primary_effect`: PACT vs Independent Choice; aggregate uses 10,000-repository bootstrap.
- `density_tradeoff`: paired cost/exposure differences, stratified by task count; no absolute-cost connected curve; sparse cells omitted/marked.
- `optimality_gap`: exact-eligible summary only.
- `ablation`: core deterministic variants and log-linear occupy separate panels/scales.
- `scaling`: PACT vs Independent Choice for both task-count and capacity panels; shared y-axis.

- [ ] **Step 2: Make `primary_effect.pdf` publication-stable**

Keep ordered R01--R20 plus aggregate, zero line and `-10%` SESOI. Replace the undocumented 2,000-draw within-repository bootstrap with one of two explicit choices:

1. preferred: show repository point estimates only plus aggregate 10,000-draw CI;
2. only if retained: use 10,000 draws and state that within-repository intervals are descriptive, not the generalization interval.

Choose option 1 unless the authors explicitly request within-repository uncertainty.

- [ ] **Step 3: Redesign `density_tradeoff.pdf`**

Use two panels:

- total paired relative modeled-cost difference vs Independent Choice;
- paired normalized-exposure difference vs Independent Choice.

Show task counts as four labeled series over fixed density bins. Plot points/error bars only for supported cells; never connect across an unsupported cell. Caption must call this a stratified descriptive association, not a continuous response.

- [ ] **Step 4: Refine `optimality_gap.pdf`**

Keep dot/interval form and exact N. Use one neutral color family; labels already encode methods. If Fixed-order Greedy compresses the other intervals, add a small inset for `[0, 0.35%]` rather than changing to log scale, because zero is scientifically meaningful.

- [ ] **Step 5: Split `ablation.pdf` by cohort**

Panel A: three deterministic core variants with an x-range tight enough to distinguish their near-zero CIs. Panel B: log-linear outcome with its own x-range and explicit `separate cohort; budget-exhausted included` subtitle. Component deltas move to Table 7 unless they remain legible without shrinking text below the current figure font.

- [ ] **Step 6: Align `scaling.pdf` and RQ4 prose**

Use shared y-limits and PACT-vs-Independent Choice in both panels. Generate the RQ4 “smallest/weakest effect” sentence from the same contrast; do not insert the PACT-vs-Centralized result next to a different figure.

- [ ] **Step 7: Apply a shared style**

Use existing Matplotlib only: color-blind-safe colors, minimum 7 pt embedded text, zero and SESOI lines consistent, display names rather than identifiers, vector PDF, no chart title duplicating captions.

- [ ] **Step 8: Verify and commit**

Run targeted tests. Render to a temporary directory first; use `pdffonts` to confirm embedded fonts and Poppler PNGs to review at 100% scale.

```bash
rtk git add artifact/scripts/render_figures.py artifact/scripts/render_results.py artifact/tests/test_analysis_protocol.py
rtk git diff --cached --check
rtk git commit -m "results: redesign publication figures"
```

---

### Task 4: Simplify and source the conceptual figure

**Files:**
- Create: `manuscript/figures/system_overview.tex`
- Modify: `manuscript/main_revised_2.tex:181-189`
- Modify: `manuscript/main_revised_2.tex:1031-1047`
- Keep but stop including: `manuscript/figures/generated/figure_1.png`, `figure_2.png`

**Interfaces:**
- Consumes: theorem boundary in Sections 5--6 and the existing TikZ dependency.
- Produces: one editable vector overview included with `\input{figures/system_overview.tex}`.

- [ ] **Step 1: Define the semantic acceptance check**

The figure must show:

```text
fixed demand + candidates -> state/prices -> epsilon-improving best response
-> no profitable move -> static placement
```

Log-linear appears only as a dashed separate ablation branch labelled finite-budget stochastic response; it must not point to Nash convergence.

- [ ] **Step 2: Implement one compact TikZ figure**

Reuse current `pactbox`/`pactarrow` styles. Keep at most seven boxes and no paragraph-length text. Preserve workspace replicas and validation workers as distinct resources.

- [ ] **Step 3: Remove the duplicate motivating figure from the appendix**

Delete the appendix figure environment and keep at most one short prose example if it contributes information not visible in the overview. Do not delete PNG files in this task; they may be removed later after reviewer approval.

- [ ] **Step 4: Verify**

Build draft PDF, render the overview page at 150 dpi, and require all labels legible without zoom. Confirm `pdftotext` contains the diagram labels and `\Description` explains the best-response/log-linear distinction.

- [ ] **Step 5: Commit**

```bash
rtk git add manuscript/figures/system_overview.tex manuscript/main_revised_2.tex
rtk git diff --cached --check
rtk git commit -m "docs(manuscript): simplify the PACT system figure"
```

---

### Task 5: Add a real fail-closed artifact verifier

**Files:**
- Create: `artifact/scripts/verify_manuscript_artifacts.py`
- Create: `artifact/tests/test_manuscript_artifact_verifier.py`
- Modify: `Makefile`
- Modify: `manuscript/README.md`
- Modify: `manuscript/main_revised_2.tex:853-858`

**Interfaces:**
- Produces CLI:

```text
verify_manuscript_artifacts.py
  --manifest manuscript/generated/artifact_manifest.json
  --generated-dir manuscript/generated
  --figures-dir manuscript/figures/generated
```

Return `0` only when all checks pass; return `2` with one concise stderr reason otherwise.

- [ ] **Step 1: Write verifier failure tests**

Create minimal temporary manifest fixtures. Add tests asserting refusal for:

- `evidence_classes != ["confirmatory"]`;
- `reportable is not True`;
- invalid recomputed `content_sha256`;
- missing output;
- modified output hash;
- missing source;
- modified source hash;
- figure-manifest output hash differing from artifact manifest.

Add one green fixture that passes.

- [ ] **Step 2: Run tests and confirm failure**

Expected: import/CLI missing.

- [ ] **Step 3: Implement verifier with stdlib only**

Use `argparse`, `hashlib`, `json`, `pathlib`. Recompute `content_sha256` from the manifest after removing that field using the renderer's canonical JSON encoding. Resolve source paths from repository root; output paths by extension and manifest key. Do not mutate any artifact.

- [ ] **Step 4: Add canonical Make targets**

Add `.PHONY` targets:

```text
manuscript-verify
manuscript-build
manuscript-submission-check
```

`manuscript-build` depends on `manuscript-verify` and runs the documented pdflatex/bibtex/pdflatex/pdflatex sequence from `manuscript/`. `manuscript-submission-check` depends on the verifier and builds with `\submissionbuild` from the same cwd.

- [ ] **Step 5: Correct the manuscript claim**

State that the **submission workflow** verifies hash/cohort binding before LaTeX; LaTeX itself only fails on missing required includes. Do not claim `\IfFileExists` validates provenance.

- [ ] **Step 6: Verify and commit**

```bash
rtk .venv/bin/pytest -q artifact/tests/test_manuscript_artifact_verifier.py
rtk make manuscript-verify PYTHON=.venv/bin/python
rtk git add artifact/scripts/verify_manuscript_artifacts.py artifact/tests/test_manuscript_artifact_verifier.py Makefile manuscript/README.md manuscript/main_revised_2.tex
rtk git diff --cached --check
rtk git commit -m "build: verify manuscript artifact provenance"
```

---

### Task 6: Align tables, captions, prose and layout

**Files:**
- Modify: `artifact/scripts/render_results.py:355-600`
- Modify: `artifact/scripts/render_manuscript.py:109-210`
- Modify: `artifact/tests/test_analysis_protocol.py`
- Modify: `manuscript/main_revised_2.tex:716-1025`

**Interfaces:**
- Consumes: final figure contrasts/support metadata from Tasks 2--3.
- Produces: T4--T7 and RQ1--RQ4 prose that name the same estimand, comparator, cohort and exclusions as their figures.

- [ ] **Step 1: Add table/prose contract tests**

Assert generated fragments include:

- repository N and paired-cell N with distinct labels;
- exact-reference exclusions;
- density language `stratified descriptive association`;
- core/log-linear cohort distinction;
- RQ4 comparator `Independent Choice` matching Figure 6;
- explicit statement that gamma/topology/activation-order sensitivities are untested.

- [ ] **Step 2: Fix workload-table promises**

Either add excluded-task and source/strict/sampled counts from frozen archives, or remove prose claiming the table reports them. Prefer deletion if those counts are not already present in the frozen input contract.

- [ ] **Step 3: Reduce table precision and density**

Use a consistent precision policy generated from code:

- headline relative effects: two decimals unless an effect is below `0.01%`;
- near-zero ablations: four decimals;
- cost components: three decimals;
- counts: integers with separators.

Do not let rounding turn a nonzero CI into `[0.0, 0.0]`.

- [ ] **Step 4: Fix float order and whitespace**

Prevent workload/table floats from appearing before the Results heading. Keep each table adjacent to its RQ where possible; avoid `[H]` for every generated figure if it creates empty half-pages. Use normal `[t]` floats and explicit barriers only at section boundaries if already-supported packages suffice.

- [ ] **Step 5: Fix accessibility descriptions**

Write `\Description` text that conveys comparison, axes, uncertainty and key visual result; do not merely repeat the caption.

- [ ] **Step 6: Resolve build warnings owned by this revision**

Fix the 3.55331 pt overfull paragraph and result-area underfull pages. Bibliography metadata warnings are handled only where authoritative metadata is already available; do not invent publisher/pages.

- [ ] **Step 7: Verify and commit**

Run targeted tests and a draft build. Grep log for `Overfull`, `undefined`, `Error`, and placeholder phrases.

```bash
rtk git add artifact/scripts/render_results.py artifact/scripts/render_manuscript.py artifact/tests/test_analysis_protocol.py manuscript/main_revised_2.tex
rtk git diff --cached --check
rtk git commit -m "docs(manuscript): align result tables and claims"
```

---

### Task 7: Regenerate all manuscript artifacts transactionally

**Files:**
- Regenerate: `manuscript/generated/*`
- Regenerate: five empirical PDFs and `manuscript/figures/generated/figure_manifest.json`
- Modify: `manuscript/AI_USE_LOG.md`

**Interfaces:**
- Consumes: four primary CSV shards, four core-ablation shards, four log-linear shards, three statistics summaries, four workload archives, four log-linear locks and runtime protocol v5.
- Produces: one internally consistent artifact transaction plus updated manifests.

- [ ] **Step 1: Verify inputs before regeneration**

Run the current manifest verifier/hash check. Confirm all input hashes match the pre-regeneration manifest and preserve the Task 1 baseline note.

- [ ] **Step 2: Render to temporary directories first**

Invoke `artifact/scripts/render_manuscript.py` with explicit repeated paths; output to `/tmp/pact-manuscript-generated` and `/tmp/pact-manuscript-figures`. Do not use broad globs in any delete/copy command.

- [ ] **Step 3: Compare temporary outputs**

Require output contract completeness, new manifest verification, expected population counts and no input-hash drift. Render every PDF to PNG and inspect labels, clipping, color distinction and sparse-cell treatment.

- [ ] **Step 4: Run canonical transactional render**

Only after Step 3 passes, rerun with `--generated-dir manuscript/generated` and `--figures-dir manuscript/figures/generated`. The renderer's staging/`os.replace` transaction owns replacement; do not copy individual outputs manually.

- [ ] **Step 5: Update AI-use record**

Add the actual regeneration, tests, human visual review and whether any scientific interpretation changed. Do not claim human verification until named checks are complete.

- [ ] **Step 6: Verify and commit generated outputs**

```bash
rtk make manuscript-verify PYTHON=.venv/bin/python
rtk .venv/bin/pytest -q artifact/tests/test_analysis_protocol.py artifact/tests/test_manuscript_artifact_verifier.py
rtk git add manuscript/generated manuscript/figures/generated/primary_effect.pdf manuscript/figures/generated/density_tradeoff.pdf manuscript/figures/generated/optimality_gap.pdf manuscript/figures/generated/ablation.pdf manuscript/figures/generated/scaling.pdf manuscript/figures/generated/figure_manifest.json manuscript/AI_USE_LOG.md
rtk git diff --cached --check
rtk git commit -m "results: regenerate verified manuscript artifacts"
```

Do not stage `figure_1.png`/`figure_2.png` unless they are intentionally removed in a separate reviewed commit.

---

### Task 8: Run the final submission audit

**Files:**
- Regenerate: `manuscript/build/main_revised_2.pdf`
- Create: `manuscript/research/2026-09-30-main-revised-2-final-audit.md`
- Read only: submission sources, build logs, generated manifests and reviewer-package inventory

**Interfaces:**
- Consumes: committed outputs from Tasks 2--7.
- Produces: GO/NO-GO audit with exact evidence; no claim of readiness without every gate below.

- [ ] **Step 1: Clean only named build products through the documented build target**

Do not recursively delete `manuscript/build`. Let build commands overwrite their named `.aux/.bbl/.log/.out/.pdf` products.

- [ ] **Step 2: Run automated gates**

```bash
rtk make test PYTHON=.venv/bin/python
rtk make manuscript-verify PYTHON=.venv/bin/python
rtk make manuscript-build PYTHON=.venv/bin/python
rtk make manuscript-submission-check PYTHON=.venv/bin/python
rtk git diff --check
```

Expected: all exit 0. Report full-suite pass/skip counts exactly; do not summarize a focused test as the full suite.

- [ ] **Step 3: Audit build logs**

Require zero:

- missing/undefined citations or references;
- `PackageError`, fatal error, placeholder text;
- overfull boxes in manuscript-owned content;
- stale rerun warnings after the final pass.

Record remaining benign underfull/BibTeX warnings individually with disposition.

- [ ] **Step 4: Visual QA every page**

Render all pages with Poppler at 150 dpi. Inspect:

- figure text legible at page scale;
- tables not clipped and precision readable;
- captions adjacent to correct artifacts;
- no empty half-pages caused by float policy;
- density sparse cells visibly absent/marked;
- ablation cohorts visually separated;
- no red/green-only encoding;
- page headers, numbering, references and appendix transitions.

- [ ] **Step 5: Recompute manuscript provenance independently**

Run verifier, then independently `sha256sum -c` both source/output maps from the JSON manifest using raw `jq` output. Confirm PDF creation time is newer than source and all embedded result artifacts.

- [ ] **Step 6: Audit claim-to-evidence consistency**

For every RQ, record:

```text
claim -> generated fragment -> statistics summary -> CSV cohort -> manifest hash
```

Explicitly recheck the primary `-10%` threshold, exact-reference eligibility, price-ablation null finding, sparse density interpretation and untested gamma/topology/order boundaries.

- [ ] **Step 7: Audit anonymity and package hygiene**

Scan manuscript source, PDF metadata and intended reviewer package for names, emails, institution/lab, usernames, home paths, hostnames, public repository URLs, Git/remotes/history and author-revealing artifact paths. Distinguish credential leakage from double-anonymous identity leakage.

- [ ] **Step 8: Write the final verdict**

The audit note begins with exactly one of:

```text
GO — publication-ready figure/table and submission artifact
NO-GO — blockers remain
```

Then list passed gates, remaining blockers, exact commands and PDF SHA-256. A successful PDF compile alone cannot produce GO.

- [ ] **Step 9: Commit the audit separately**

```bash
rtk git add manuscript/research/2026-09-30-main-revised-2-final-audit.md
rtk git diff --cached --check
rtk git commit -m "docs: record final manuscript submission audit"
```

---

## 4. Final Definition of Done

- [ ] Density figure no longer implies an unsupported continuous effect and discloses sparse repository support.
- [ ] Primary, optimality, ablation and scaling figures use the registered comparator/cohort and repository-level uncertainty.
- [ ] Core ablations remain legible despite the larger log-linear effect.
- [ ] Conceptual figure distinguishes deterministic best-response convergence from log-linear finite-budget behavior.
- [ ] Generated tables and RQ prose use the same contrast, N, exclusions and boundaries as figures.
- [ ] A real verifier catches changed source/output hashes, non-confirmatory evidence and manifest divergence before LaTeX.
- [ ] Canonical build uses `manuscript/build/main_revised_2.pdf` and passes both draft and submission workflows.
- [ ] No placeholder, undefined reference/citation, overfull content or material layout defect remains.
- [ ] AI-use log reflects actual renderer changes, regeneration and human validation.
- [ ] Final audit says GO with reproducible evidence, or NO-GO without softening the blocker.

## 5. Recommended execution model

Use **Native execution** for Tasks 1--7 because renderer, generated prose and manuscript call-sites share tight interfaces and the worktree already contains overlapping edits. Before Task 8, request one fresh whole-branch reviewer focused on statistical validity and publication presentation. Do not parallelize edits to `render_results.py`, `render_figures.py`, `render_manuscript.py` or `main_revised_2.tex` across independent worktrees unless ownership is split by non-overlapping commits.
