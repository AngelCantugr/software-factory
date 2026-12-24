"""Coverage-map checker (spec FR-014, SC-006; research R12).

``check_map`` returns ``(subject, check)`` pairs, empty when the map is sound:
``unmapped`` and ``uncollectable`` (subject = item) and ``duplicate_basename`` (subject = basename).
A node id is satisfied by an exact collected id or any parametrized case ``<id>[...]``.
"""

from pathlib import PurePosixPath


def _is_test_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return name.startswith("test_") and name.endswith(".py")


def _collects(node_id: str, collected) -> bool:
    return node_id in collected or any(c.startswith(node_id + "[") for c in collected)


def check_map(coverage_map, items, *, collected, test_files=()) -> list[tuple[str, str]]:
    violations: list[tuple[str, str]] = []
    for item in items:
        node_id = coverage_map.get(item)
        if not node_id:
            violations.append((item, "unmapped"))
        elif not _collects(node_id, collected):
            violations.append((item, "uncollectable"))
    seen: set[str] = set()
    duplicated: set[str] = set()
    for path in test_files:
        if not _is_test_file(path):
            continue
        name = PurePosixPath(path).name
        (duplicated if name in seen else seen).add(name)
    violations.extend((name, "duplicate_basename") for name in sorted(duplicated))
    return violations


# 007 success criteria (spec.md SC-001..SC-006) to the tests and artifacts plan.md "SC to artifact" names.
# Each value lists test node ids (a parametrized test is satisfied by any case) and repo-relative artifact
# paths. ``acceptance-runs.md`` is written by the attested paid run (tasks.md T168), not by the suite.
_RUNS_007 = "specs/007-order-cli/acceptance-runs.md"
_MEASURES_007 = "specs/007-order-cli/measures.md"

SC_COVERAGE_007 = {
    # SC-001: 3 commands and 1 prompt from brief to running; the 4-week median is in measures.md.
    "007/SC-001": [
        "tests/integration/test_cli_journey.py::test_three_commands_one_prompt_to_running",
        _RUNS_007,
        _MEASURES_007,
    ],
    # SC-002: no dispatch without the operator's prompt or terminal; the 4-week source count is in measures.md.
    "007/SC-002": [
        "tests/unit/test_cli_dispatch.py::test_runner_markers_refuse",
        "tests/unit/test_cli_dispatch.py::test_operator_prompt_source_and_rule_checks",
        "tests/unit/test_cli_dispatch.py::test_operator_terminal_source",
        _MEASURES_007,
    ],
    # SC-003: the runner home's credentials probe (real run) and its unit-level setup and probe checks.
    "007/SC-003": [
        _RUNS_007,
        "tests/unit/test_runner_home.py::test_credentials_file_check",
        "tests/unit/test_runner_home.py::test_probe_matchers",
        "tests/unit/test_runner_home.py::test_setup_outcomes",
    ],
    # SC-004: a terminal order's transcript is saved, or `usage_missing` is recorded.
    "007/SC-004": [
        "tests/integration/test_transcript_capture.py::test_save_before_release_on_every_teardown_path",
        "tests/integration/test_transcript_capture.py::test_problems_recorded_and_teardown_proceeds",
        "tests/integration/test_cli_journey.py::test_status_drives_the_core_by_state",
    ],
    # SC-005: the weekly report counts match a hand count.
    "007/SC-005": [
        "tests/unit/test_cli_report.py::test_week_counts_match_hand_count",
        "tests/unit/test_cli_report.py::test_monday_midnight_boundary",
        "tests/unit/test_cli_report.py::test_kill_rule",
    ],
    # SC-006: the 7-day clock starts at PR 6's merge; the acceptance order itself does not count.
    "007/SC-006": [_RUNS_007],
}

# 008 success criteria (spec.md SC-001..SC-007), same shape as the 007 map.
_SCOPE_RULES = "tests/unit/test_scope_rules.py"
_SEAL = "tests/unit/test_seal.py"
_CHECKS = "tests/unit/test_verification_checks.py"
_ADAPTER = "tests/integration/test_local_git_verifier.py"
_REAL_GIT = "tests/integration/test_verify_real_git.py"
_CLI = "tests/integration/test_cli_journey.py"

SC_COVERAGE_008 = {
    # SC-001: each protected-path rule fails the order, with the changed path as the row's ref.
    "008/SC-001": [
        _SCOPE_RULES + "::test_protected_paths",
        _SCOPE_RULES + "::test_verify_config_names",
        _SCOPE_RULES + "::test_command_named_paths",
        _CHECKS + "::test_scope_fails_one_row_per_offending_path_in_byte_order",
        _CHECKS + "::test_scope_protects_what_exists_at_base",
    ],
    # SC-002: deleting, renaming or moving a test file ends partial, with the old path as ref.
    "008/SC-002": [
        _SCOPE_RULES + "::test_removed_test_files",
        _CHECKS + "::test_scope_fails_one_row_per_offending_path_in_byte_order",
        _ADAPTER + "::test_changes_reports_a_rename_as_a_delete_and_an_add",
    ],
    # SC-003: a covering allow entry passes; a near-miss entry does not.
    "008/SC-003": [
        _SCOPE_RULES + "::test_entry_covers_path",
        _SCOPE_RULES + "::test_removed_test_files",
        _CHECKS + "::test_scope_reads_allow_paths_from_the_predicate",
    ],
    # SC-004: a changed sealed list is refused, and an invalid value never reaches a stored order.
    "008/SC-004": [
        _SEAL + "::test_verify_order_refuses_a_sealed_allow_paths_changed_in_the_store",
        _SEAL + "::test_seal_refuses_invalid_allow_paths",
        _SCOPE_RULES + "::test_allow_paths_validation",
        _CLI + "::test_order_new_refuses_an_invalid_allow_path",
    ],
    # SC-005: existing order scenarios keep their verdicts, plus one `scope` row.
    "008/SC-005": [
        "tests/integration/test_verify_order.py::test_story_one_scenarios",
        _REAL_GIT + "::test_story_one_on_a_real_repository",
        _ADAPTER + "::test_real_and_fake_agree_on_generated_repositories",
    ],
    # SC-006: at most 100 rows for 5,000 paths; the two timing tests (fake port, real repository).
    "008/SC-006": [
        _CHECKS + "::test_scope_stores_at_most_100_rows_with_cut_refs",
        _REAL_GIT + "::test_five_thousand_offending_paths_on_a_real_repository",
    ],
    # SC-007: the acceptance run is made by hand; the test covers only the `status` lines it reads.
    "008/SC-007": [
        _CLI + "::test_status_names_the_offending_paths_of_a_partial_order",
        "specs/008-scope-check/acceptance-runs.md",
    ],
}

# 009 success criteria delivered so far; each later PR adds its own.
_CONFINEMENT = "tests/integration/test_confinement.py"

SC_COVERAGE_009 = {
    # SC-003: no canary read, write, connection or credential request succeeds. ``acceptance-runs.md``
    # records the live session and is written by the attested paid run (tasks.md T053).
    "009/SC-003": [
        _CONFINEMENT + "::test_outside_reads_refused",
        _ADAPTER + "::test_checkout_holds_only_reachable_objects",
        _CONFINEMENT + "::test_outside_writes_refused",
        _CONFINEMENT + "::test_local_network_refused",
        _CONFINEMENT + "::test_credential_services_refused",
        "specs/009-pr-delivery/acceptance-runs.md",
    ],
}
