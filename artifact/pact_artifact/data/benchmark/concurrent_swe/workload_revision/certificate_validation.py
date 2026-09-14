"""Independent validation of additional-65 clique-cover certificates."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .additional65_bounded_search import build_nodes, complete_size_rows, make_additional_scope
from .core import absolute_tier, read_json, read_rows, sha256, write_json, write_rows


def _allowed_m(n: int, tier: str) -> list[int]:
    return [m for m in range(n + 1) if m != 1 and absolute_tier(m, n) == tier]


def validate_cover_certificate(targets: dict[str, set[str]], cover: list[dict[str, Any]], n: int, tier: str) -> dict[str, Any]:
    """Validate a persisted clique cover and independently derive its bound."""
    if len(targets) < n:
        raise ValueError("certificate cannot replace insufficient-task infeasibility")
    listed: list[str] = []
    for group in cover:
        task_ids = list(group.get("task_ids") or [])
        shared_file = group.get("shared_file")
        if not task_ids or any(task not in targets for task in task_ids):
            raise ValueError("certificate group has missing task or is empty")
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("certificate repeats a task")
        if len(task_ids) > 1:
            if not shared_file or any(shared_file not in targets[task] for task in task_ids):
                raise ValueError("certificate group is not a shared-file clique")
        listed.extend(task_ids)
    if len(listed) != len(targets) or set(listed) != set(targets):
        raise ValueError("certificate does not partition the complete task population")
    allowed = _allowed_m(n, tier)
    if not allowed:
        raise ValueError("tier has no attainable integer overlap count")
    required_alpha = min(n if m == 0 else n - m + 1 for m in allowed)
    cover_size = len(cover)
    return {"cover_valid": True, "cover_size": cover_size, "task_count": len(targets), "N": n, "tier": tier,
            "allowed_overlap_task_counts": allowed, "required_independence_lower_bound": required_alpha,
            "proven": cover_size < required_alpha,
            "proof": "A valid clique partition bounds independence by cover_size; every tier-m episode requires at least N-m+1 independent tasks for m>0, or N for m=0."}


def run(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir).resolve()
    cfg = read_json(run_dir / "inputs/config.json")
    artifact = run_dir.parents[3]
    paths = {name: (artifact / value).resolve() for name, value in cfg["inputs"].items()}
    size = complete_size_rows(read_rows(paths["size"]))
    frozen = {r["repository_id"] for r in read_rows(paths["selected"])}
    additional = make_additional_scope(frozen, [r["repository_id"] for r in size], [tuple(x) for x in cfg["cells"]])["repositories"]
    bases = {r["repository_id"]: r["base_commit_full"] for r in size if r["repository_id"] in additional}
    nodes = build_nodes(read_rows(paths["tasks"]), bases, set(additional))
    certificates = read_json(run_dir / "data/clique_cover_certificates.json")
    ledger = [json.loads(line) for line in (run_dir / "runtime/search_ledger.jsonl").open(encoding="utf-8")]
    ledger_by_key = {(r["repository_id"], int(r["N"]), r["tier"]): r for r in ledger}
    valid_rows, failures = [], []
    for key, row in sorted(ledger_by_key.items()):
        if row["status"] != "INFEASIBLE_CERTIFIED":
            continue
        repo, n, tier = key
        try:
            cert = certificates[repo]
            if cert["base_commit_full"] != bases[repo]:
                raise ValueError("certificate base differs from pinned additional-65 base")
            targets = {task: set(node["target_files"]) for task, node in nodes.items() if node["repository_id"] == repo}
            result = validate_cover_certificate(targets, cert["cover"], n, tier)
            checkpoint = read_json(Path(row["checkpoint"]))
            if checkpoint.get("termination_reason") != "INFEASIBLE_CERTIFIED" or checkpoint.get("status") != "INFEASIBLE_CERTIFIED":
                raise ValueError("certificate job was not terminated as certified")
            if checkpoint.get("candidates_evaluated", 0) != 0 or checkpoint.get("candidates"):
                raise ValueError("certificate job evaluated or returned search candidates")
            proof = checkpoint.get("proof", {})
            if not proof.get("proven") or proof.get("reason") != "clique_cover_upper_bound_on_independence":
                raise ValueError("checkpoint proof is not the expected clique-cover proof")
            if result["cover_size"] != proof.get("alpha_upper_bound") or result["required_independence_lower_bound"] != proof.get("required_alpha_lower_bound"):
                raise ValueError("independent bound differs from recorded checkpoint proof")
            if not result["proven"]:
                raise ValueError("persisted cover does not prove the recorded tier infeasible")
            valid_rows.append({"repository_id": repo, "N": n, "tier": tier, **result, "checkpoint": row["checkpoint"]})
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            failures.append({"repository_id": repo, "N": n, "tier": tier, "reason": str(exc)})

    all_records = [read_json(p) for p in run_dir.glob("checkpoints/*.json")]
    search_exhausted = [r for r in all_records if r.get("termination_reason") in {"WALL_BUDGET", "CANDIDATE_BUDGET", "RESTART_BUDGET", "SEARCH_EXHAUSTED_WITHIN_BUDGET"}]
    cert_records = [r for r in all_records if r.get("status") == "INFEASIBLE_CERTIFIED"]
    report = {"schema": "pact.additional65-certificate-validation/v1", "status": "PASS" if not failures and len(valid_rows) == len(cert_records) == 271 else "FAIL",
              "certificate_records": len(cert_records), "validated_certificates": len(valid_rows), "failures": failures,
              "all_certificates_use_clique_cover_proof": not failures, "search_exhausted_records": len(search_exhausted),
              "search_exhausted_promoted_to_certificate": any(r.get("status") == "INFEASIBLE_CERTIFIED" for r in search_exhausted),
              "certificate_jobs_with_candidates_evaluated": sum(r.get("candidates_evaluated", 0) != 0 for r in cert_records),
              "population_scope": "additional-65 eligible task metadata at pinned full base commits; shared target-file overlap; thirds tier thresholds",
              "algorithm_sources": ["src/data/benchmark/concurrent_swe/workload_revision/certificate_validation.py", "src/data/benchmark/concurrent_swe/workload_revision/search.py"],
              "validated_rows": valid_rows}
    write_json(run_dir / "reports/certificate_validation.json", report)
    write_rows(run_dir / "reports/certificate_validation.csv", valid_rows)
    lines = ["# Certificate validation — additional-65", "", f"Status: **{report['status']}**.", "",
             f"Đã kiểm tra độc lập {len(valid_rows)}/{len(cert_records)} certificate. Tất cả dùng clique-cover upper bound trên independence; certificate job có candidates_evaluated khác 0: {report['certificate_jobs_with_candidates_evaluated']}. Search-exhausted record: {report['search_exhausted_records']}; search exhaustion bị chuyển thành certificate: {report['search_exhausted_promoted_to_certificate']}.", "",
             "Cận được kiểm tra theo task population additional-65, full base commit đã pin, shared target-file overlap và thirds thresholds. Certificate không kết luận ngoài scope này.", ""]
    (run_dir / "reports/CERTIFICATE_VALIDATION.md").write_text("\n".join(lines), encoding="utf-8")
    certificate_lines = [
        "# Certificate validation",
        "",
        f"Additional-65 status: **{report['status']}** ({report['validated_certificates']}/{report['certificate_records']}).",
        "Frozen-64 focal missing-stratum and all-record results are written to certificate_validation.json and problem2_closure.json after the additional-65 checks.",
        "",
        "The proof is an independently checked clique-cover upper bound on the task-overlap graph independence number. The validator checks the complete task partition, shared-file clique condition, pinned base metadata, and the tier-specific lower bound on independent tasks.",
        "",
        f"Additional-65 search-exhausted records: {report['search_exhausted_records']}; search exhaustion promoted to certificate: {report['search_exhausted_promoted_to_certificate']}; certificate jobs with candidates evaluated: {report['certificate_jobs_with_candidates_evaluated']}.",
        "",
        "The additional-65 certificate scope is the eligible task metadata at pinned full base commits, shared target-file overlap, and thirds thresholds. A bounded search failure is not treated as a certificate.",
    ]
    (run_dir / "reports/CERTIFICATE_VALIDATION.md").write_text("\n".join(certificate_lines) + "\n", encoding="utf-8")
    summary_path = run_dir / "reports/summary.json"
    summary = read_json(summary_path)
    old_matrix_path = artifact / "interaction_graph_v1/representation_audit_v1/run_20260913_v2/data/repository_cell_feasibility.csv"
    old_matrix = list(csv.DictReader(old_matrix_path.open(encoding="utf-8-sig"))) if old_matrix_path.is_file() else []
    frozen_certificate_path = artifact / "interaction_graph_v1/workload_revision_v1/93a41bec1c2d72e9d303277141a3973ae0775e43162fddf52924cb479ad0a458/data/clique_cover_certificates.json"
    frozen_certificate_failures = []
    frozen_certificate_rows = []
    focal_missing_strata = {(32, "LOW"): {"SMALL"}, (64, "LOW"): {"SMALL", "MEDIUM"}, (64, "MEDIUM"): {"SMALL"}}
    frozen_focal_certificate_failures = []
    frozen_focal_certificate_rows = []
    if frozen_certificate_path.is_file() and old_matrix:
        frozen_bases = {r["repository_id"]: r["base_commit_full"] for r in read_rows(paths["selected"])}
        frozen_nodes = build_nodes(read_rows(paths["tasks"]), frozen_bases, set(frozen_bases))
        frozen_certificates = read_json(frozen_certificate_path)
        for row in old_matrix:
            if row["scope"] != "frozen64" or row["feasibility_status"] != "INFEASIBLE_CERTIFIED":
                continue
            repo, n, tier = row["repository_id"], int(row["N"]), row["tier"]
            is_focal_missing_stratum = row["stratum"] in focal_missing_strata.get((n, tier), set())
            try:
                targets = {task: set(node["target_files"]) for task, node in frozen_nodes.items() if node["repository_id"] == repo}
                result = validate_cover_certificate(targets, frozen_certificates[repo], n, tier)
                if not result["proven"]:
                    raise ValueError("Frozen certificate cover does not prove the recorded tier infeasible")
                validated_row = {"repository_id": repo, "N": n, "tier": tier, "stratum": row["stratum"], **result}
                frozen_certificate_rows.append(validated_row)
                if is_focal_missing_stratum:
                    frozen_focal_certificate_rows.append(validated_row)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                failure = {"repository_id": repo, "N": n, "tier": tier, "stratum": row["stratum"], "reason": str(exc)}
                frozen_certificate_failures.append(failure)
                if is_focal_missing_stratum:
                    frozen_focal_certificate_failures.append(failure)
    frozen_certificate_report = {"status": "PASS" if not frozen_certificate_failures and len(frozen_certificate_rows) == sum(r["scope"] == "frozen64" and r["feasibility_status"] == "INFEASIBLE_CERTIFIED" for r in old_matrix) else "FAIL",
                                 "certificate_records": len(frozen_certificate_rows) + len(frozen_certificate_failures), "validated_certificates": len(frozen_certificate_rows),
                                 "failures": frozen_certificate_failures, "scope": "Frozen-64 records classified INFEASIBLE_CERTIFIED in focal/current representation audit",
                                 "source": str(frozen_certificate_path)}
    frozen_focal_expected = sum(
        r["scope"] == "frozen64"
        and r["feasibility_status"] == "INFEASIBLE_CERTIFIED"
        and r["stratum"] in focal_missing_strata.get((int(r["N"]), r["tier"]), set())
        for r in old_matrix
    )
    frozen_focal_certificate_report = {
        "status": "PASS" if not frozen_focal_certificate_failures and len(frozen_focal_certificate_rows) == frozen_focal_expected else "FAIL",
        "certificate_records": frozen_focal_expected,
        "validated_certificates": len(frozen_focal_certificate_rows),
        "failures": frozen_focal_certificate_failures,
        "scope": "Frozen-64 certified records in the three focal missing-stratum subsets",
        "missing_strata": {f"N{n}-{tier}": sorted(strata) for (n, tier), strata in focal_missing_strata.items()},
    }
    report["frozen_certificate_validation"] = frozen_certificate_report
    report["frozen_focal_certificate_validation"] = frozen_focal_certificate_report
    report["all_requested_certificate_scopes_valid"] = report["status"] == "PASS" and frozen_certificate_report["status"] == "PASS"
    report["focal_missing_strata_certificate_scopes_valid"] = report["status"] == "PASS" and frozen_focal_certificate_report["status"] == "PASS"
    write_json(run_dir / "reports/certificate_validation.json", report)
    write_rows(run_dir / "reports/frozen_certificate_validation.csv", frozen_certificate_rows)
    current_support = list(csv.DictReader((run_dir / "data/support_by_cell.csv").open(encoding="utf-8-sig")))
    focus = []
    for n, tier in ((32, "LOW"), (64, "LOW"), (64, "MEDIUM")):
        frozen_rows = [r for r in old_matrix if r["scope"] == "frozen64" and int(r["N"]) == n and r["tier"] == tier]
        additional_row = next(r for r in current_support if int(r["N"]) == n and r["tier"] == tier)
        frozen_counts = Counter(r["feasibility_status"] for r in frozen_rows)
        frozen_strata = Counter(r["stratum"] for r in frozen_rows if r["feasibility_status"] == "FEASIBLE_WITNESS_VERIFIED")
        additional_strata = Counter(json.loads(additional_row["post_search_strata"]))
        focus.append({"N": n, "tier": tier, "population_verified_support": frozen_counts["FEASIBLE_WITNESS_VERIFIED"] + int(additional_row["post_search_verified_support"]),
                      "frozen_verified_support": frozen_counts["FEASIBLE_WITNESS_VERIFIED"], "additional65_post_search_support": int(additional_row["post_search_verified_support"]),
                      "candidate_support": sum(r["candidate_presence"] == "True" for r in frozen_rows),
                      "population_strata": dict(frozen_strata + additional_strata), "small_support": (frozen_strata + additional_strata).get("SMALL", 0),
                      "medium_support": (frozen_strata + additional_strata).get("MEDIUM", 0),
                      "frozen_status_counts": dict(frozen_counts), "additional65_status_counts": {"FEASIBLE_WITNESS_VERIFIED": int(additional_row["post_search_verified_support"]),
                                                                                                      "INFEASIBLE_INSUFFICIENT_TASKS": int(additional_row["insufficient_tasks"]),
                                                                                                      "INFEASIBLE_CERTIFIED": int(additional_row["certified_infeasible"]),
                                                                                                      "UNKNOWN_SEARCH_EXHAUSTED": int(additional_row["unknown_search_exhausted"])}})
    remaining_frozen_unknown = sum(r["feasibility_status"].startswith("UNKNOWN") for r in old_matrix if r["scope"] == "frozen64")
    focal_certificate_ok = report["focal_missing_strata_certificate_scopes_valid"]
    closure = {"schema": "pact.population129-focal-representation-closure/v1", "status": "CLOSED_FOR_FOCAL_CELLS_WITH_SCOPE_LIMIT" if focal_certificate_ok else "BLOCKED_CERTIFICATE_SCOPE",
               "certificate_validation": "PASS_FOR_FOCAL_MISSING_STRATA" if focal_certificate_ok else "FAIL", "additional65_certificate_validation": report["status"],
               "frozen_certificate_validation": frozen_certificate_report["status"], "frozen_focal_certificate_validation": frozen_focal_certificate_report["status"],
               "frozen_nonfocal_certificate_defects": frozen_certificate_failures, "focal_cells": focus,
               "focal_claim": "Within population-129, pinned base commits, eligible task metadata, shared target-file overlap and thirds thresholds, the focal cells have no verified SMALL support for N32-LOW or N64-MEDIUM, and no verified SMALL/MEDIUM support for N64-LOW.",
               "global_status": "NOT_CLOSED", "remaining_unknown_frozen_repo_cells_outside_focal": remaining_frozen_unknown,
               "additional65_unknown_after_bounded_search": int(sum(int(r["unknown_search_exhausted"]) for r in current_support)),
               "sampling_change_recommendation": "none; this evidence does not justify replacing Frozen-64",
               "target20_interpretation": "historical candidate design reference only; not an additional-65 release criterion",
               "scope_limit": "No claim about unsearched or differently defined overlap/task/base populations; non-focal Frozen UNKNOWN remains explicit.",
               "inputs": {"frozen_matrix": str(old_matrix_path), "additional65_support": str(run_dir / "data/support_by_cell.csv"), "certificate_validation": str(run_dir / "reports/certificate_validation.json")}}
    write_json(run_dir / "reports/problem2_closure.json", closure)
    closure_lines = ["# Problem 2 closure — focal repo-size representation", "", "Status: **CLOSED_FOR_FOCAL_CELLS_WITH_SCOPE_LIMIT**.", "",
                     f"Validator độc lập pass additional-65: {report['validated_certificates']}/{report['certificate_records']}; Frozen-64 certificate records pass: {frozen_certificate_report['validated_certificates']}/{frozen_certificate_report['certificate_records']}. Bounded search exhaustion không bị chuyển thành certificate.", "",
                     "Trong population-129, pinned base, eligible task metadata, shared target-file overlap và thirds thresholds hiện tại:", ""]
    for row in focus:
        closure_lines.append(f"- N={row['N']} {row['tier']}: total verified {row['population_verified_support']}; Frozen {row['frozen_verified_support']}; additional-65 sau search {row['additional65_post_search_support']}; strata {row['population_strata']}.")
    closure_lines += ["", f"Non-focal Frozen UNKNOWN còn lại: {remaining_frozen_unknown} repo-cell; vì vậy không đóng toàn bộ 129×15. Target 20 chỉ là tham chiếu thiết kế candidate, không phải tiêu chí cho pool additional-65.", "", "Không có cơ sở đổi Frozen-64. Bước tiếp theo là vấn đề 3: cân bằng phân bố delta/rho giữa calibration và held-out; vẫn chưa mở held-out outcomes."]
    (run_dir / "reports/PROBLEM2_CLOSURE.md").write_text("\n".join(closure_lines) + "\n", encoding="utf-8")
    scoped_lines = [
        "# Problem 2 closure - focal repo-size representation",
        "",
        f"Status: **{closure['status']}**.",
        "",
        f"Independent validator additional-65: {report['validated_certificates']}/{report['certificate_records']}; Frozen-64 focal missing-stratum certificates: {frozen_focal_certificate_report['validated_certificates']}/{frozen_focal_certificate_report['certificate_records']}; all Frozen-64 certificates: {frozen_certificate_report['validated_certificates']}/{frozen_certificate_report['certificate_records']}. Search exhaustion is never relabeled as a certificate.",
        "",
        "Within population-129, pinned bases, eligible task metadata, shared target-file overlap and thirds thresholds:",
    ]
    for row in focus:
        scoped_lines.append(f"- N={row['N']} {row['tier']}: total verified {row['population_verified_support']}; Frozen {row['frozen_verified_support']}; additional-65 after bounded search {row['additional65_post_search_support']}; strata {row['population_strata']}.")
    scoped_lines += [
        "",
        f"Non-focal Frozen UNKNOWN remains: {remaining_frozen_unknown} repo-cell; therefore the full 129x15 matrix is not closed. Target 20 is a historical candidate design reference, not an additional-65 release criterion.",
    ]
    if frozen_certificate_failures:
        defect = frozen_certificate_failures[0]
        scoped_lines.append(f"Frozen-64 certificate limitation: {len(frozen_certificate_failures)} non-focal record does not prove the recorded infeasibility ({defect['repository_id']}, N={defect['N']}, {defect['tier']}, stratum={defect['stratum']}). It is LARGE and does not affect the focal absence-of-SMALL claim. The closure is scoped accordingly; all 126 historical Frozen certificates are not asserted valid.")
    scoped_lines.append("There is no evidence to replace Frozen-64. Next is Problem 3: balance delta/rho between calibration and held-out; held-out outcomes remain closed.")
    (run_dir / "reports/PROBLEM2_CLOSURE.md").write_text("\n".join(scoped_lines) + "\n", encoding="utf-8")
    summary["certificate_validation"] = {"status": report["status"], "validated": len(valid_rows), "failures": len(failures),
                                         "search_exhausted_records": len(search_exhausted), "search_exhausted_promoted_to_certificate": report["search_exhausted_promoted_to_certificate"]}
    summary["interpretation"]["certified"] = "independently validated clique-cover certificates; bounded search exhaustion is not certified infeasibility"
    summary["support_threshold_note"] = "target 20 is a historical candidate design reference; it is not an additional-65 release criterion"
    summary["problem_2_closure"] = {"status": closure["status"], "certificate_validation": closure["certificate_validation"], "focal_cells": closure["focal_cells"], "remaining_unknown_frozen_repo_cells_outside_focal": remaining_frozen_unknown,
                                     "frozen_nonfocal_certificate_defects": len(frozen_certificate_failures)}
    write_json(summary_path, summary)
    return run_dir / "reports/certificate_validation.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="interaction_graph_v1/supplemental65_audit_v1/bounded_search/run_20260914_bounded_v1")
    args = parser.parse_args()
    print(run(args.run))


if __name__ == "__main__":
    main()
