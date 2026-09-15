"""Supervisor decision artifacts and end-to-end acceptance verification."""
from __future__ import annotations
import csv
import itertools
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from . import SCHEMA
from .core import (NS, TIERS, assignment_key, digest, read_json, read_rows, reuse_audit,
                   sha256, validate_episode, validate_selection, write_json, write_rows)
from .search import check_certificate, infeasibility


def validation_protocol(ctx):
    size = [r for r in read_rows(ctx.inputs["size_evidence"], ["repository_id", "base_commit_full", "source_file_count", "resolution_status"]) if r["resolution_status"] == "COMPLETE"]
    ordered = sorted(size, key=lambda r: (r["source_file_count"], r["repository_id"]))
    split = []
    counts = Counter()
    for rank, row in enumerate(ordered):
        stratum = "SMALL" if rank * 3 < len(ordered) else ("MEDIUM" if rank * 3 < 2 * len(ordered) else "LARGE")
        split.append({**row, "stratum": stratum, "split": "held_out_confirmation" if row["repository_id"] in ctx.bases else "pending"})
    for stratum in ("SMALL", "MEDIUM", "LARGE"):
        group = sorted([r for r in split if r["stratum"] == stratum and r["split"] == "pending"], key=lambda r: digest([ctx.config["seed_namespace"], "validation-split", r["repository_id"]]))
        for index, r in enumerate(group):
            r["split"] = "discovery" if index % 2 == 0 else "calibration"
    write_rows(ctx.out / "data/conflict_validation_split_PROPOSAL.csv", split)
    protocol = {
        "status": "PROPOSED_NOT_EXECUTED", "split_counts": dict(Counter(r["split"] for r in split)),
        "split_hash": digest(sorted((r["repository_id"], r["base_commit_full"], r["split"]) for r in split)),
        "evaluation_reselection": False,
        "discovery": "Only non-Frozen-64 repositories; specify conflict definitions, candidate predictors and toolchain feasibility. No PACT/baseline ranking used to choose workloads.",
        "calibration": "Separate non-Frozen-64 repositories; freeze transformations, any proposed thresholds and statistical model before confirmation. Do not use calibration outcomes to replace evaluation tasks.",
        "held_out_confirmation": "Frozen-64 unchanged; confirmation runs only after workload design approval/freeze; no threshold tuning or workload selection from these outcomes.",
        "outcomes": {
            "textual_conflict": {"definition": "patch application/merge rejects at pinned base and declared order", "status": "NOT_RUN"},
            "build_failure": {"definition": "build result, conditional on toolchain being runnable", "status": "NOT_RUN"},
            "test_failure": {"definition": "separate expected-repair tests and previously passing regression tests, with runnable denominators", "status": "NOT_RUN"},
            "semantic_conflict": {"definition": "independent behavior oracle or blinded adjudication with agreement recorded", "status": "NOT_RUN"}},
        "missingness": ["UNSUPPORTED", "BUILD_UNAVAILABLE", "NOT_RUN"],
        "coverage": "Unsupported instrumentation is missing with its reason; never zero coverage. Report selection/missingness rates by split, N, A and repo-size stratum.",
        "association": "Spearman association for each of delta, rho, degree and component metrics with each separate outcome; report effect size and 95% repository-cluster bootstrap CI (10000 seeded replicates). Ties retained; undefined/constant groups reported UNSUPPORTED, not zero association.",
        "trend": "Prespecified continuous or monotone fit learned on discovery/calibration; assess slope, held-out calibration curve, uncertainty and residuals by N and stratum. Binary failure rates use valid-outcome denominators; semantic count outcomes keep their own family.",
        "uncertainty": "Paired repository bootstrap; episode/seed clustering and shared-task sensitivity; simultaneous intervals or predeclared multiplicity correction across endpoints. No independent-observation CI over repeated slots.",
        "covariates": ["N", "A", "actual_delta", "rho", "repository", "repo_size_stratum", "source_file_count", "CI_capacity", "footprint_size", "task_family", "component_structure"],
        "causality": "Association only. File sharing is a static exposure proxy; actual concurrent accesses and temporal contention require execution telemetry.",
        "current_evidence": "STRUCTURAL_ONLY; thresholds are overlap strata, not observed conflict severity. Sufficient episode support cannot validate thresholds.",
        "decision_gate": "GVHD must approve protocol, reserve split and outcome oracles before any confirmation run. No production execution triggered."}
    write_json(ctx.out / "reports/conflict_validation_protocol.json", protocol)
    return protocol


def write_reproduction(ctx):
    command = "python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision --config config/workload_revision/v1.json"
    commands = {"working_directory": str(ctx.root), "audit": command + " --stage audit", "estimate": command + " --stage dry-run", "resumable_search": command + " --stage search", "optimizer": command + " --stage optimize", "report": command + " --stage report", "verify_and_tests": command + " --stage verify", "full_pipeline": command + " --stage all", "source_design_id": ctx.config["source_design_id"], "revision_design_id": ctx.design_id, "CURRENT_pointer_not_used_for_scientific_input": True}
    write_json(ctx.out / "inputs/reproduction_commands.json", commands)
    source_paths = sorted(Path(__file__).parent.glob("*.py")) + sorted((ctx.root / "tests/workload_revision").glob("*.py")) + [ctx.config_path]
    write_json(ctx.out / "inputs/implementation_provenance.json", {
        "schema": SCHEMA, "files": [{"path": str(p), "sha256": sha256(p)} for p in source_paths],
        "runtime_log_format": "one JSON document per CLI invocation; final_tests.json stores exact test output",
        "initial_read_only_preflight": "Reported source counts independently recomputed before implementation; persisted again by the audited CLI with full metadata.",
        "historical_package_recovery": "Missing benchmark_design .py files were not reconstructed or executed from bytecode; workload_revision is a separate implementation."})
    (ctx.out / "reports/REPRODUCE.md").write_text(
        "# Reproduction\n\nRun from `artifact/` with Python 3.14 and pyarrow 25.0.1 (installed environment). No solver installation or network is required.\n\n"
        + "```powershell\n" + commands["full_pipeline"] + "\n```\n\n"
        + "Run phases separately with `--stage audit`, `dry-run`, `search`, `optimize`, `report`, `verify`. "
        "Search resumes only compatible source/config/algorithm checkpoints; interrupted jobs may be restarted, completed compatible jobs are skipped. "
        "Iteration/candidate budgets are deterministic. A wall-limit termination can vary across machines and is explicitly recorded. "
        "Keep `checkpoints/`, `inputs/` and the complete source package. No command updates CURRENT or production manifests.\n\n"
        "`input_inventory.json` records source paths, bytes and SHA-256; runtime JSON records full bases, freeze identity, seed namespace, config, workers, elapsed time, code hashes and command. "
        "`output_hashes.json` covers outputs excluding the self-hash and append-only runtime logs. Regenerated data must match; wall times and log timestamps intentionally differ.\n",
        encoding="utf-8")
    return commands


def run_report(ctx):
    audit = read_json(ctx.out / "reports/audit_summary.json")
    quantile = read_json(ctx.out / "reports/quantile_validation_report.json")
    search = read_json(ctx.out / "reports/search_summary.json")
    budget = read_json(ctx.out / "reports/task_budget_optimization_report.json")
    common = read_json(ctx.out / "reports/common_support.json")
    protocol = validation_protocol(ctx)
    write_reproduction(ctx)
    comparisons = [
        {"design": "absolute", "semantics": "fixed breadth thresholds 1/3 and 2/3", "across_N": "same mathematical scale, different feasible populations and delta distributions", "support": "three target-20 cells proven impossible in the fixed search space", "repo_size_bias": "N64 LOW only LARGE; positivity/common-support limits", "common_repo_support_all15": 11, "search_sensitivity": "witness counts can increase; certified support upper bounds remain", "contention_interpretation": "static overlap breadth only; no outcome or temporal validation", "misreading_risk": "LOW/HIGH mistaken for conflict severity", "statistics": "tiers discard within-cell delta information; unequal support and repeated slots require clustered analysis"},
        {"design": "quantile_within_N", "semantics": "relative ranking in searched witness pool at each N", "across_N": "same labels do not mean equal actual delta; N64 LOW includes 47/64", "support": "all unweighted cells >=20; frequency-weighted N4 HIGH empty", "repo_size_bias": "still size selective, not balanced by equal episode quantiles", "common_repo_support_all15": 23, "search_sensitivity": "thresholds depend on source weighting, dedup, targeted search and pool", "contention_interpretation": "within-N relative overlap, unvalidated conflict severity", "misreading_risk": "relative LOW confused with globally low overlap", "statistics": "must freeze reference pool/cutpoints and ties; compare using actual delta and common repos; sensitivity only"},
        {"design": "continuous_delta", "semantics": "observed fraction of tasks overlapping any other task", "across_N": "same observed fraction, with N and rho separately controlled", "support": "no fabricated cells; analysis limited to observed support", "repo_size_bias": "adjust repository effects/stratum and use explicit common support; cannot remove absent strata by regression", "common_repo_support_all15": None, "search_sensitivity": "pool affects exposure distribution but not metric meaning", "contention_interpretation": "breadth exposure; rho captures density, neither alone measures conflict", "misreading_risk": "lower if called overlap breadth, not conflict severity", "statistics": "primary continuous f(delta), factor(N), A, rho, repo clustering and covariates; predeclare interactions and positivity limits"}]
    write_json(ctx.out / "reports/design_comparison.json", comparisons)
    decisions = {
        "recommended_primary": "continuous actual delta analysis; absolute labels retained as overlap strata for construction/reporting where feasible",
        "sensitivities": ["existing absolute strata with explicit shortfalls", "fixed unweighted within-N quantiles with source-weight/leave-origin-out sensitivity", "common repository and exact actual-delta matched analysis", "rho/component structure and reuse dependence"],
        "approval_required": ["replace unattainable universal target-20 absolute design with a documented support-aware design while keeping Frozen-64", "approve continuous-delta primary analysis and prespecified model", "approve whether six seed slots intentionally reuse one episode", "specify A independently of N and CI capacity", "approve 2999-task candidate and its task reuse/diversity loss", "approve conflict validation splits, oracles, missingness and uncertainty plan"],
        "release_status": "BLOCKED_DESIGN_APPROVAL_AND_EXECUTION_HARNESS", "current_target20_changed": False,
        "next_minimal_action": "GVHD reviews proposal and unpromoted 2999-task manifest; no broader search can recover 20 absolute-support repos under certified bounds. Optional bounded search of mozillazg/python-pinyin N64 MEDIUM only resolves 18 versus 19, not target20.",
        "missing_data": ["registered SWE-smith harness and A control", "discovery/calibration outcomes for four separate conflict endpoints", "held-out confirmation after design freeze", "observed paired method contrast variance/power; simulation projections are not evidence"]}
    write_json(ctx.out / "reports/decision_gate.json", decisions)
    modes = {r["mode"]: read_json(ctx.out / "reports" / ("optimization_" + r["mode"] + ".json")) for r in budget["modes"]}
    chosen = modes["balanced"]
    before, after = chosen["reuse_before"], chosen["reuse_after"]
    null = list(csv.DictReader((ctx.out / "data/random_null_summary.csv").open(encoding="utf-8")))
    common_counts = {r["scope"]: len(r["all_15_cells"]) for r in common}
    # Task families are metadata proxies only, never task difficulty outcomes.
    family_before = Counter(t.split(".")[-1].split("__")[0] for t in {t for e in ctx.original for t in e["task_ids"]})
    chosen_rows = read_rows(ctx.out / "data/candidates/balanced/episode_manifest.parquet")
    family_after = Counter(t.split(".")[-1].split("__")[0] for t in {t for e in chosen_rows for t in e["task_ids"]})
    write_json(ctx.out / "reports/task_family_sensitivity.json", {"before": dict(family_before), "after": dict(family_after), "definition": "task generator family parsed from instance ID, not measured task difficulty", "difficulty_validation": "NOT_RUN"})
    lines = ["# SWE-smith workload: audit, giới hạn support và candidate budget", "",
             f"Revision `{ctx.design_id}`; source design `{ctx.config['source_design_id']}`. Báo cáo phục vụ GVHD, candidate chưa promote. Giữ Frozen-64 và full base commit.", "",
             "## 1. Các số đầu vào có đúng không?", "",
             f"Có. Tái tính trực tiếp từ target_files và task metadata: {audit['H_nodes']:,} task trong H, {audit['H_edges']:,} cạnh; toàn bộ cạnh khớp graph lưu sẵn (symmetric difference 0). Frozen-64 khớp bản chọn trước task sampling và fingerprint. Không dùng HEAD.", "",
             "Candidate hiện tại có **288 assignment = 288 episode unique**, **1.728 workload slot**, **5.184 scenario**, **3.090 task unique**. Mỗi episode dùng lại ở sáu seed slot; ba CI-capacity factor tạo scenario. Target đầy đủ 300 assignment/1.800 slot vẫn còn thiếu 12 assignment/72 slot; không hạ target để gọi candidate đầy đủ.", "",
             f"Pool canonical có {audit['canonical_unique_episodes']:,} episode unique thuộc Frozen-64, với {audit['canonical_weighted_source_witness_count']:,} source witness theo metadata tần suất. Audit {audit['all_existing_storage_rows_frozen']:,} dòng lưu trữ của artifact/checkpoint cho {audit['all_existing_unique_episodes']:,} episode unique: bổ sung {audit['additional_existing_unique_episodes']:,}. Dòng lưu trữ trùng không phải witness độc lập. Các hash nguồn và metric canonical đều khớp; không có witness invalid/stale phát hiện. Xem `mismatch_report.json`, `source_witness_ledger.csv`.", "",
             "Mã nguồn Python của package historical benchmark_design không còn trong checkout (chỉ còn cache). Pipeline mới độc lập, có source và tests; không tuyên bố tái chạy được builder cũ. Upload parquet từng được tham chiếu không có ở checkout; chỉ xác nhận snapshot local đã pin, không xác nhận local/upload byte-equivalence.", "",
             "## 2. Thiếu support do budget hay bất khả thi?", ""]
    for cell in search["cells"]:
        lines.append(f"- **N{cell['N']}–{cell['tier']}**: tìm được {cell['support_repositories']}/20; upper bound chứng nhận {cell['support_upper_bound_certified']}. Target 20: `{cell['status']}`.")
    lines += ["", "Đây là chứng minh trên **mọi N-subset của task population hợp lệ hiện tại, trong từng Frozen-64 repo tại base pin, với overlap = giao target_files khác rỗng**. Không phải chứng minh cho dữ liệu tương lai hay định nghĩa overlap khác. Với m task overlap, N−m task cô lập cộng một task overlap tạo independent set có ít nhất N−m+1 đỉnh (m>0); nếu m=0 thì cần N đỉnh. Một partition thành C clique cho α(H)≤C. Mỗi clique có shared-file certificate được kiểm lại; repo có dưới N task bị loại bằng cardinality. Xem `clique_cover_certificates.json` và ledger.", "",
              "N64–MEDIUM còn một repo chưa giải quyết: `mozillazg/python-pinyin`, best bounded witness δ=43/64 (HIGH), qua 2.457 candidate. Trạng thái repo là SEARCH_EXHAUSTED_WITHIN_BUDGET, không gọi repo này infeasible. Nhưng upper bound tổng 19 đã đủ chứng minh không thể đạt 20. Search mặc định một worker, có checkpoint/config/hash/seed và dry-run estimate.", "",
              "## 3. Định nghĩa overlap và khuyến nghị", "",
              "**Khuyến nghị primary: phân tích actual δ liên tục.** Giữ absolute thresholds 1/3, 2/3 như overlap strata cho construction/reporting trong miền có support; giữ absolute-tier analysis và quantile theo N làm sensitivity. Đây là đề xuất, chưa sửa protocol. Absolute strata có cùng nghĩa toán học giữa N nhưng không có cùng repo support; không thể giữ yêu cầu đủ 20 repo cho mọi cell dưới constraints hiện tại. Không đổi Frozen-64, không tự chuyển quantile thành primary.", "",
              "δ đo breadth/prevalence (tỷ lệ task có ít nhất một overlap), còn ρ=2q/[N(N−1)] đo density/intensity cấu trúc. Hai episode có cùng δ=1 có thể là nhiều cặp tách rời hoặc một clique; ρ và component structure rất khác. Static file overlap chưa đo thời gian tranh chấp, conflict probability hay severity.", "",
              "Quantile unweighted có đủ support riêng từng N và 23 repo chung cho cả 15 cell trong witness pool. Nhưng N64 LOW có thể gồm 47/64=0,734375 task overlap (absolute HIGH). Có 157 chuyển HIGH→LOW. Threshold phụ thuộc dedup, loại search và trọng số: tần suất witness làm q2(N4)=1, khiến HIGH rỗng. Quantile không tự tạo cân bằng repo-size, không cho phép đọc LOW như một mức overlap nhỏ toàn cục. Cutpoint/tie rule phải pin trước đánh giá. Xem `quantile_validation_report.json` và `design_comparison.json`.", "",
              "Không gọi threshold được validate chỉ vì tạo đủ episode. Bằng chứng hiện tại chỉ là cấu trúc; gọi LOW/MEDIUM/HIGH là **overlap strata**, không gọi conflict severity. Chưa có outcome textual/build/test/semantic nào để xác nhận association.", "",
              "## 4. N, overlap, thành phần repo và A", "",
              "Uniform random-null độc lập dùng cùng 57 repo đủ N64, 32 permutation/repo; các N lấy nested prefixes, không dùng outcome và không bổ sung null sample vào support pool:", ""]
    for r in null:
        if r["scope"] == "same_repositories_all_N":
            lines.append(f"- N={r['N']}: mean δ={float(r['delta_mean']):.4f}; P(có ít nhất một overlap)≈{float(r['probability_any_overlap_MC']):.4f}.")
    lines += ["", "`random_null_analytic.csv` còn có E[δ] tính chính xác từ degree toàn repo theo sampling không hoàn lại; ước lượng Monte Carlo của P(any overlap) không phải conflict rate. LOW support SMALL/MEDIUM/LARGE thay đổi từ 8/20/22 (N4) xuống 0/0/11 (N64). Thành phần repo vì thế thay đổi cùng N/stratum, kể cả trước execution.", "",
              f"Trong witness pool, absolute có {common_counts['canonical_absolute']} repo chung cả 15 cell; quantile có {common_counts['canonical_quantile']}. Nhưng các assignment đã chọn của manifest hiện tại có **{common_counts['current_manifest']} repo chung cả 15 cell**. Ma trận pairwise và nhóm common support cụ thể được xuất ra; common support của pool không tự suy ra pairing của manifest.", "",
              "Sensitivity exact actual-δ ghép trên repository×δ, theo từng cặp N/tier, báo số nhóm/repo còn lại và ρ mỗi phía; nhóm rỗng được giữ rõ. Chưa có outcome nên không ước lượng treatment effect hay CI giả. So sánh cần N, actual δ, ρ, repo effect/stratum, source-file count, footprint/task family, CI capacity và cấu trúc component; xử lý đồng tuyến tính, giới hạn positivity và clustering/reuse. Dùng repository-cluster paired bootstrap cho outcome khi có, không lấy 1.728 slot làm số quan sát độc lập.", "",
              "**N = số task trong episode; A = giới hạn agent chạy đồng thời.** Run manifest chỉ có N và CI capacity factor, không có A; harness chưa registered/checked. README cũ dùng từ concurrency khi nói N, nên tồn tại nguy cơ confounding, nhưng không có implementation để khẳng định execution đã chạy N=A. Đề xuất giữ A=4 khi nghiên cứu N≥4; nếu nghiên cứu cả hai, thiết kế factorial có A≤N và đo concurrency thực hiện. Không tự sửa execution protocol.", "",
              "## 5. Budget 3.000 task và cái giá", "",
              "Tối ưu chọn nguyên episode trong cùng repo/base/N/absolute-tier. Pool lịch sử hiện có chỉ giúp heuristic đạt 3.086 task; không tuyên bố pool đó bất khả thi. Bounded candidate generation tạo 184 structural-twin episode (thay task bằng task có cùng target-file set), sau đó chạy lại ba mode với reuse/diversity guards:", ""]
    for name, r in modes.items():
        lines.append(f"- **{name}**: {r['unique_tasks_after']:,} task; {r['changed_assignments']} assignment thay; diversity {r['effective_diversity_change_fraction']:+.2%}; mean within-repo Jaccard {r['mean_within_repo_jaccard_change']:+.6f}; dừng `{r['termination_reason']}`.")
    lines += ["", "Minimal-churn và balanced chọn cùng tập episode trong lượt này; hai mode là cấu hình khác nhau, không giả lập sự khác biệt. Minimum-unique-task bị chặn ở 40 bước, chưa tối ưu toàn cục. Không có solver chính xác được cài; heuristic deterministic có relaxation lower bound 2.521 task trên pool đã mở rộng. Gap incumbent 2.999 là 478 task (15,94% của incumbent); không dùng tên mode để tuyên bố minimum đã chứng minh.", "",
              f"Phương án đề xuất để GVHD xem: **balanced, {chosen['unique_tasks_after']:,} task**. Giữ 288 assignment, 1.728 slot, 5.184 scenario và nguyên repo/stratum mỗi cell. δ, ρ, q, degree và component sizes đều giữ nguyên; drift bằng 0 ở các metric này. Đổi 29/288 episode (~10,07%). Effective diversity (inverse Simpson theo task episode-memberships) từ {before['effective_diversity_inverse_simpson']:.2f} xuống {after['effective_diversity_inverse_simpson']:.2f}; đây không phải effective sample size của outcome.", "",
              f"Max reuse vẫn {before['max_episode_reuse']}→{after['max_episode_reuse']} episode/task. Task dùng ở nhiều N: {before['tasks_multiple_N']}→{after['tasks_multiple_N']}; nhiều tier: {before['tasks_multiple_tiers']}→{after['tasks_multiple_tiers']}. Có histogram, per-task count, mọi pairwise Jaccard trong repo (cross-repo bằng 0 do task identity), từng episode diff và lý do. Các task đều xuất hiện ở sáu seed slot do thiết kế giữ nguyên. Structural twins giữ graph nhưng không chứng minh task difficulty/test behavior tương đương; task-family proxy được báo riêng, outcomes không dùng để chọn candidate.", "",
              "Reuse guards: count_after(task)≤count_before(task)+2; effective diversity loss≤15%; mean within-repo Jaccard tăng≤0,08. Balanced còn chặn |Δδ|≤0,125 và |Δρ|≤0,15 từng assignment. Kết quả thực tế tốt hơn các giới hạn này; đây là guard cấu trúc đề xuất, chưa phải tiêu chuẩn thống kê đã validate. Task budget giải quyết được trên assignment hiện tại; **không làm cho thiết kế đủ 20 repo/cell**.", "",
              "## 6. Validation conflict và dữ liệu thiếu", "",
              f"Đã xuất split **đề xuất** gồm {protocol['split_counts'].get('discovery', 0)} repo discovery và {protocol['split_counts'].get('calibration', 0)} calibration ở ngoài Frozen-64; 64 Frozen repo dành cho held-out confirmation sau khi protocol/workload được duyệt và freeze. Chưa chạy các split này, không thay evaluation population.", "",
              "Trên discovery/calibration mới chọn biến/threshold nếu cần; held-out chỉ xác nhận. Đo association và monotonic trend của δ, ρ, degree/components với từng outcome riêng: textual conflict, build failure, test failure, semantic conflict. Báo 95% cluster-bootstrap CI, uncertainty theo N/repo-size; missing toolchain/coverage là UNSUPPORTED/BUILD_UNAVAILABLE/NOT_RUN và mẫu số runnable được nêu riêng. Không gộp bốn outcome; không suy luận causal. Chi tiết nằm trong `conflict_validation_protocol.json`.", "",
              "Thiếu để chốt benchmark: A/harness thực thi độc lập; outcome discovery/calibration và confirmation; semantic oracle; paired variance/power. Không thể tuyên bố conflict calibration từ audit này.", "",
              "## 7. Decision gate và bước nhỏ nhất", "",
              "GVHD cần duyệt: continuous-δ primary và model; cách trình bày coverage khi universal absolute target20 đã bất khả thi; seed-slot reuse; A riêng N; candidate 2.999 task và trade-off diversity; split/oracle/uncertainty của conflict validation. Sau duyệt mới xem xét freeze/promote. Không đổi CURRENT, Frozen-64, manifest cũ hay production batch.", "",
              "Bước nhỏ nhất hiện tại là review decision gate và candidate balanced. Không cần mở rộng search toàn Frozen-64 để cứu target20. Nếu cần xác định chính xác N64–MEDIUM support là 18 hay 19, search riêng mozillazg/python-pinyin; việc đó vẫn không đạt 20. Nếu muốn tiến gần minimum task hơn, tăng bounded optimizer steps trong config phiên bản mới, đo lại reuse và drift.", "",
              "## 8. Tái lập và artifact", "",
              "Xem `REPRODUCE.md` và `inputs/reproduction_commands.json`. `inputs/` chứa config, hashes, full bases; `data/` chứa metrics/support/candidate/diff; `reports/` chứa audit, quantile, common support, optimizer và decision gate; `runtime/` chứa JSON log chuẩn hóa; `checkpoints/search/` chứa checkpoint tương thích. Source thuộc package workload_revision, tests thuộc tests/workload_revision. Không có script ở root.", "",
              "Trạng thái kiểm thử và acceptance cuối cùng nằm trong `completion_verification.json`, kèm output test thực tế. Báo cáo chỉ là quyết định thiết kế/candidate; không phải production benchmark result.", ""]
    path = ctx.out / "reports/BAO_CAO_GVHD.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return {"report": str(path), "recommended_candidate": "balanced", "design_approval": "PENDING", "promoted": False}


def verify(ctx):
    started = time.perf_counter()
    errors = []
    inventory = read_json(ctx.out / "inputs/input_inventory.json")
    for row in inventory:
        if not Path(row["path"]).is_file() or sha256(row["path"]) != row["sha256"]:
            errors.append({"kind": "SOURCE_MUTATION", "path": row["path"]})
    covers = read_json(ctx.out / "data/clique_cover_certificates.json")
    for repo, cover in covers.items():
        targets = {t: r["target_files"] for t, r in ctx.nodes.items() if r["repository_id"] == repo}
        if not check_certificate(targets, cover):
            errors.append({"kind": "INVALID_CERTIFICATE", "repository": repo})
    ledger = [json.loads(line) for line in (ctx.out / "data/search_ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    if len(ledger) != 64 * len(ctx.config["search"]["cells"]):
        errors.append({"kind": "MISSING_SEARCH_JOB"})
    for row in ledger:
        if row["status"] == "SEARCH_SPACE_PROVEN_INFEASIBLE":
            targets = {t: r["target_files"] for t, r in ctx.nodes.items() if r["repository_id"] == row["repository_id"]}
            proof = infeasibility(targets, row["N"], row["tier"], covers[row["repository_id"]])
            if not proof["proven"]:
                errors.append({"kind": "UNSUPPORTED_INFEASIBILITY", "row": row})
    pools = [ctx.out / "data/all_validated_witnesses.parquet", ctx.out / "data/post_search_witnesses.parquet", ctx.out / "data/targeted_budget_candidates.parquet"]
    validated = 0
    for path in pools:
        if path.exists():
            for e in read_rows(path):
                validate_episode(e, ctx.nodes, ctx.bases)
                if not e["source_refs"]:
                    errors.append({"kind": "MISSING_PROVENANCE", "episode": e["episode_id"]})
                validated += 1
    original_counts = Counter(t for e in ctx.original for t in e["task_ids"])
    reference_reuse, _, _ = reuse_audit(ctx.original, ctx.slots)
    mode_checks = []
    for mode in ctx.config["optimizer"]["modes"]:
        dest = ctx.out / "data/candidates" / mode
        selected = read_rows(dest / "episode_manifest.parquet")
        result = validate_selection(ctx.original, selected, ctx.nodes, ctx.bases, ctx.config["task_budget"])
        runs = read_rows(dest / "run_manifest.parquet")
        expected = {r["scenario_id"]: r for r in ctx.runs}
        if len(runs) != len(expected) or len({r["scenario_id"] for r in runs}) != len(expected):
            errors.append({"kind": "SCENARIO_CARDINALITY", "mode": mode})
        selection_ids = {e["episode_id"]: e for e in selected}
        for run in runs:
            old = expected[run["scenario_id"]]
            for key in ("workload_slot_id", "repository_id", "base_commit", "N", "tier", "seed_slot", "execution_seed", "ci_capacity_factor"):
                if old[key] != run[key]:
                    errors.append({"kind": "SLOT_PROTOCOL_MUTATION", "field": key, "mode": mode})
            if run["episode_id"] not in selection_ids or assignment_key(run) != assignment_key(selection_ids[run["episode_id"]]):
                errors.append({"kind": "INVALID_EPISODE_REFERENCE", "mode": mode})
        slots = list({r["workload_slot_id"]: r for r in runs}.values())
        reuse, _, _ = reuse_audit(selected, slots)
        counts = Counter(t for e in selected for t in e["task_ids"])
        settings = ctx.config["optimizer"]
        if any(count > original_counts[t] + settings["max_reuse_increase"] for t, count in counts.items()):
            errors.append({"kind": "REUSE_LIMIT", "mode": mode})
        if reuse["effective_diversity_inverse_simpson"] < reference_reuse["effective_diversity_inverse_simpson"] * (1 - settings["max_effective_diversity_loss_fraction"]):
            errors.append({"kind": "DIVERSITY_LIMIT", "mode": mode})
        if reuse["pairwise_jaccard_within_repo"]["mean"] > reference_reuse["pairwise_jaccard_within_repo"]["mean"] + settings["max_mean_within_repo_jaccard_increase"]:
            errors.append({"kind": "JACCARD_LIMIT", "mode": mode})
        if {r["task_id"] for r in read_rows(dest / "task_pool_candidate.parquet")} != set(counts):
            errors.append({"kind": "CANDIDATE_TASK_POOL", "mode": mode})
        for a, b in zip(ctx.original, selected):
            if a["stratum"] != b["stratum"]:
                errors.append({"kind": "STRATUM_CHANGED", "mode": mode})
            if mode == "balanced" and (abs(a["delta"] - b["delta"]) > settings["max_delta_change_balanced"] or abs(a["rho"] - b["rho"]) > settings["max_rho_change_balanced"]):
                errors.append({"kind": "BALANCED_DRIFT_LIMIT", "mode": mode})
        mode_checks.append({"mode": mode, **result, "workload_slots": len(slots), "scenarios": len(runs)})
    suites = ["tests.workload_revision.test_core", "tests.workload_revision.test_search", "tests.workload_revision.test_optimizer", "tests.workload_revision.test_integration", "tests.test_build_concurrent_sampling", "tests.test_overlap_calibration", "tests.test_overlap_feasibility", "tests.test_confirmatory_adaptive", "tests.test_population_sensitivity", "tests.test_data_common"]
    test = subprocess.run([sys.executable, "-m", "unittest", *suites], cwd=ctx.root, text=True, capture_output=True)
    write_json(ctx.out / "runtime/final_tests.json", {"command": [sys.executable, "-m", "unittest", *suites], "exit_code": test.returncode, "stdout": test.stdout, "stderr": test.stderr})
    if test.returncode:
        errors.append({"kind": "TEST_FAILURE", "output": test.stderr})
    for path in (ctx.out / "reports/audit_summary.json", ctx.out / "reports/quantile_validation_report.json"):
        if read_json(path)["status"] != "PASS":
            errors.append({"kind": "AUDIT_GATE", "path": str(path)})
    required = ["reports/BAO_CAO_GVHD.md", "reports/task_budget_optimization_report.json", "reports/common_support.json", "reports/conflict_validation_protocol.json", "inputs/reproduction_commands.json", "data/metric_distributions_N_tier.csv", "data/repository_intersection_matrix.csv", "data/actual_delta_matched_groups.csv"]
    errors.extend({"kind": "MISSING_DELIVERABLE", "path": p} for p in required if not (ctx.out / p).is_file())
    result = {"schema": SCHEMA, "status": "COMPLETE" if not errors else "BLOCKED", "errors": errors,
              "protected_source_files_verified": len(inventory), "source_artifacts_modified": bool(any(e["kind"] == "SOURCE_MUTATION" for e in errors)),
              "candidate_pool_rows_revalidated": validated, "certified_repository_covers_checked": len(covers), "mode_checks": mode_checks,
              "tests_exit_code": test.returncode, "tests_summary": test.stderr.strip().splitlines()[-4:],
              "scope": "audit, implementation and unpromoted design alternatives complete; benchmark release still requires supervisor decisions and execution validation",
              "target20_preserved_but_not_met": True, "promoted": False, "runtime_seconds": time.perf_counter() - started}
    write_json(ctx.out / "reports/completion_verification.json", result)
    hashes = {str(p.relative_to(ctx.out)): sha256(p) for p in sorted(ctx.out.rglob("*")) if p.is_file() and "runtime" not in p.relative_to(ctx.out).parts and p.name != "output_hashes.json"}
    write_json(ctx.out / "reports/output_hashes.json", hashes)
    if errors:
        raise ValueError("BLOCKED: completion_verification.json")
    return result
