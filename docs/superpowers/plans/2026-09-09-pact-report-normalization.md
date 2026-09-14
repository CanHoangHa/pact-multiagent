# PACT Report Normalization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a Vietnamese Markdown reporting set that normalizes existing PACT logs, summaries, audit reports, and result artifacts without rerunning pipelines or changing research design.

**Architecture:** Add a self-contained `docs/reports/` documentation area with one overview, one reusable template, and focused reports grouped by data/provenance and benchmark/audit phases. Each report preserves source scope, run identity, metric definitions, evidence status, limitations, and relative source links; source artifacts remain read-only.

**Tech Stack:** Markdown, repository-relative links, existing JSON/CSV/Parquet manifests and reports; read-only shell inspection for verification.

**Spec:** User-provided reporting requirements in the conversation.

## Global Constraints

- Do not rerun data-fetch, normalization, benchmark, or audit pipelines.
- Do not modify source logs, manifests, datasets, code, thresholds, benchmark design, or experiment algorithms.
- Keep run scopes separate; do not add counts across runs without an explicit deduplication rule.
- Preserve distinctions between task, episode, slot, repository, snapshot, H, and G.
- Use “Không có thông tin trong nguồn” when a requested field is absent.
- Store generated reports separately under `docs/reports/`.

---

### Task 1: Build the report inventory and template

**Files:**
- Create: `docs/reports/TEMPLATE.md`
- Create: `docs/reports/README.md`

**Interfaces:**
- Consumes: repository instructions, source manifests, audit reports, and output directory names.
- Produces: the common report schema and an overview that links to every generated report.

- [x] **Step 1: Inventory source groups without executing pipelines**

  Inspect repository documentation and existing result directories for dataset provenance, normalization, H/G graph construction, overlap audits, benchmark design, Merge-Bench, and delay-calibration evidence.

- [x] **Step 2: Write the shared Markdown template**

  Include the required metadata block and sections A–F, with explicit wording for missing information and evidence status.

- [x] **Step 3: Write the overview page**

  Add a status table, key confirmed results, open questions for the supervisor, scope notes, and links to the template and each report.

### Task 2: Normalize data provenance and preparation reports

**Files:**
- Create: `docs/reports/01-data-provenance-and-population.md`
- Create: `docs/reports/02-normalization-and-curation.md`

**Interfaces:**
- Consumes: `artifact/DATA.md`, `artifact/NORMALIZATION.md`, `artifact/data/metadata/*.json`, and dataset audit outputs.
- Produces: source-grounded reports for acquisition, normalization, Python curation, and population reconciliation.

- [x] **Step 1: Record pinned dataset identities and observed populations**
- [x] **Step 2: Separate normalized rows, curated tasks, repositories, and source snapshots**
- [x] **Step 3: Document population mismatches and unresolved reconciliation items**
- [x] **Step 4: Link each reported value to its source file and field**

### Task 3: Normalize graph and overlap-audit reports

**Files:**
- Create: `docs/reports/03-frozen-selection-and-graph-h.md`
- Create: `docs/reports/04-overlap-calibration-and-feasibility.md`
- Create: `docs/reports/05-confirmatory-and-population-sensitivity.md`
- Create: `docs/reports/06-threshold-audit-and-protocol-status.md`
- Create: `docs/reports/10-git-history-and-interaction-graph-g.md`

**Interfaces:**
- Consumes: `artifact/interaction_graph_v1/benchmark_sampling/`, `overlap_calibration/`, `overlap_feasibility/`, `overlap_feasibility_confirmatory/`, `overlap_population_sensitivity/`, `overlap_population129_audit/`, and `overlap_threshold_audit/`.
- Produces: separate reports for H construction, structural delta feasibility, adaptive/half-region searches, population sensitivity, and threshold/protocol interpretation.

- [x] **Step 1: Preserve H-versus-G definitions and frozen-selection scope**
- [x] **Step 2: Keep each overlap run and continuation run separate**
- [x] **Step 3: Report delta/rho, support, feasibility, checkpoints, and execution-log coverage with denominators**
- [x] **Step 4: Distinguish evidence from recommendations and pending GVHD decisions**
- [x] **Step 5: Separate preliminary Git-history extraction from production Interaction Graph G readiness**

### Task 4: Normalize remaining benchmark and delay-calibration evidence

**Files:**
- Create: `docs/reports/07-benchmark-design-and-task-freeze.md`
- Create: `docs/reports/08-mergebench-and-replay-status.md`
- Create: `docs/reports/09-travistorrent-and-delay-calibration.md`

**Interfaces:**
- Consumes: `artifact/interaction_graph_v1/benchmark_design_v1/`, `artifact/mergebench_v2/`, `artifact/interaction_graph_v1/mergebench_frozen64_coverage/`, `artifact/data/metadata/`, and relevant protocol documents.
- Produces: reports that distinguish candidate design, deferred replay evidence, and unfinished delay calibration.

- [x] **Step 1: Report task/episode/slot budget status without treating candidates as frozen workloads**
- [x] **Step 2: Separate Merge-Bench official-case coverage from provenance and Java-pilot evidence**
- [x] **Step 3: Record TravisTorrent’s intended delay-calibration role and current evidence boundary**

### Task 5: Verify and hand off

**Files:**
- Modify: `docs/reports/README.md`
- Modify: generated reports only if verification finds a mismatch.

**Interfaces:**
- Consumes: all generated reports and their linked source files.
- Produces: a verified report set with explicit unstandardized sources, conflicts, missing evidence, and files created.

- [x] **Step 1: Check every relative source link exists**
- [x] **Step 2: Recheck reported counts against source fields and scope labels**
- [x] **Step 3: Scan for unsupported claims, placeholder text, and accidental source edits**
- [x] **Step 4: Record unresolved contradictions and unprocessed sources in the overview**
