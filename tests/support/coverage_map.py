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
