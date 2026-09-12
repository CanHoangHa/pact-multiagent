"""Pinned TravisTorrent raw schema and normalization contract."""

from __future__ import annotations

RAW_COLUMNS = (
    "tr_build_id", "gh_project_name", "gh_is_pr", "gh_pr_created_at", "gh_pull_req_num", "gh_lang", "git_merged_with", "git_branch", "gh_num_commits_in_push", "gh_commits_in_push", "git_prev_commit_resolution_status", "git_prev_built_commit", "tr_prev_build", "gh_first_commit_created_at", "gh_team_size", "git_all_built_commits", "git_num_all_built_commits", "git_trigger_commit", "tr_virtual_merged_into", "gh_num_issue_comments", "gh_num_commit_comments", "gh_num_pr_comments", "git_diff_src_churn", "git_diff_test_churn", "gh_diff_files_added", "gh_diff_files_deleted", "gh_diff_files_modified", "gh_diff_tests_added", "gh_diff_tests_deleted", "gh_diff_src_files", "gh_diff_doc_files", "gh_diff_other_files", "gh_num_commits_on_files_touched", "gh_sloc", "gh_test_lines_per_kloc", "gh_test_cases_per_kloc", "gh_asserts_cases_per_kloc", "gh_by_core_team_member", "gh_description_complexity", "gh_pushed_at", "gh_build_started_at", "gh_repo_age", "gh_repo_num_commits", "tr_job_id", "tr_build_number", "tr_log_lan", "tr_log_status", "tr_log_setup_time", "tr_log_analyzer", "tr_log_frameworks", "tr_log_bool_tests_ran", "tr_log_bool_tests_failed", "tr_log_num_tests_ok", "tr_log_num_tests_failed", "tr_log_num_tests_run", "tr_log_num_tests_skipped", "tr_log_num_test_suites_run", "tr_log_num_test_suites_ok", "tr_log_num_test_suites_failed", "tr_log_tests_failed", "tr_log_testduration", "tr_log_buildduration", "tr_original_commit", "tr_duration", "tr_status", "tr_jobs",
)

SCHEMA_VERSION = "pact.travistorrent.raw/v1"
NORMALIZATION_VERSION = "pact.travistorrent.normalized/v2"
EXPECTED_ROWS = 3_881_992
EXPECTED_PROJECTS = 948
EXPECTED_SHA256 = "d04ad99ddfb2220ca8d7e7fdae63820a853d2b4a022705d46550691471fee0dc"

REASON_CODES = (
    "missing_project", "missing_build_id", "missing_job_id", "missing_duration",
    "non_positive_duration", "invalid_timestamp", "duplicate_job_key",
    "inconsistent_build_metadata", "status_conflict",
)


def validate_header(columns: list[str] | tuple[str, ...]) -> None:
    observed = tuple(columns)
    if observed != RAW_COLUMNS:
        missing = [column for column in RAW_COLUMNS if column not in observed]
        extra = [column for column in observed if column not in RAW_COLUMNS]
        raise ValueError(
            f"TravisTorrent header mismatch: expected 66 ordered columns, "
            f"missing={missing[:5]}, extra={extra[:5]}"
        )
