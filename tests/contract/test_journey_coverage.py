"""The journey coverage map: every FR-014 item of the layers present maps to a collected test (SC-006).

COVERAGE_MAP is append-only, one entry per line, so layers merge without conflicts. ITEMS is the
independent list of FR-014 items, never derived from the map; each layer appends its own items to
ITEMS (one ``ITEMS += (...)`` statement) and its own entries to COVERAGE_MAP, so an item nobody maps
is reported as unmapped. At the top of the stack the two cover every FR-014 item. test_map_is_complete runs the checker over real
``pytest --collect-only -q`` output and over every test file under tests/.
"""

import subprocess
import sys
from pathlib import Path

from tests.support.coverage_map import check_map

ROOT = Path(__file__).resolve().parents[2]

COVERAGE_MAP = {
    "defect hook": "tests/unit/test_defect_hook.py::test_apply_is_noop_unset_and_idempotent",
    "sensitivity runner": "tests/unit/test_sensitivity_runner.py::test_only_exit_code_1_counts_as_caught",
    "nested deselection": "tests/unit/test_nested_deselect.py::test_nested_run_deselects_meta_tests",
    "coverage-map checker": "tests/unit/test_coverage_map_checker.py::test_flags_unmapped_and_uncollectable",
    "book journey": "tests/journeys/test_book.py::test_six_order_book",
    "reopen check": "tests/journeys/test_book.py::test_reopen_never_appends_an_event",
    "runner marker": "tests/journeys/test_book.py::test_runner_marker_never_stored",
    "edge cases": "tests/journeys/test_book.py::test_refusals_inside_the_book",
    "real clock": "tests/journeys/test_book.py::test_book_with_real_clock_and_ids",
    "two-run comparison": "tests/journeys/test_book.py::test_two_runs_give_same_sequences",
    "file modes": "tests/journeys/test_file_inspection.py::test_modes_journal_and_file_set",
    "settings check": "tests/journeys/test_file_inspection.py::test_store_connection_settings",
    "defect a": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[a]",
    "defect b": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[b]",
    "defect d": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[d]",
    "defect f": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[f]",
    "defect g": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[g]",
    "dispatch killed before commit": "tests/journeys/test_crash_recover.py::test_dispatch_killed_before_commit",
    "dispatch killed after commit": "tests/journeys/test_crash_recover.py::test_dispatch_killed_after_commit",
    "dispatch killed after runner call": "tests/journeys/test_crash_recover.py::test_dispatch_killed_after_runner_call",
    "seal killed before commit": "tests/journeys/test_crash_recover.py::test_seal_killed_before_commit",
    "seal killed after commit": "tests/journeys/test_crash_recover.py::test_seal_killed_after_commit",
    "cancel killed before commit": "tests/journeys/test_crash_recover.py::test_cancel_killed_before_commit",
    "cancel killed after commit": "tests/journeys/test_crash_recover.py::test_cancel_killed_after_commit",
    "resolve found": "tests/journeys/test_crash_recover.py::test_resolve_found_after_kill",
    "resolve not found": "tests/journeys/test_crash_recover.py::test_resolve_not_found_after_kill",
    "resolve lookup error": "tests/journeys/test_crash_recover.py::test_resolve_lookup_error_after_kill",
    "launch grace": "tests/journeys/test_crash_recover.py::test_resolve_within_grace_is_inconclusive",
    "not-launching refusal": "tests/journeys/test_crash_recover.py::test_resolve_refused_when_not_launching",
    "kill modes and event count": "tests/journeys/test_crash_recover.py::test_modes_and_event_count_after_each_kill",
    "dispatch swarm": "tests/journeys/test_swarm_dispatch.py::test_dispatch_swarm_one_launch_each",
    "mixed swarm and races": "tests/journeys/test_swarm_mixed.py::test_mixed_swarm_and_races",
    "observer": "tests/journeys/test_swarm_mixed.py::test_observer_sees_consistent_snapshots",
    "STORE_BUSY": "tests/journeys/test_busy_and_lock.py::test_store_busy_refuses_and_writes_nothing",
    "kill while locked": "tests/journeys/test_busy_and_lock.py::test_kill_while_locked",
    "defect c": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[c]",
    "tamper 1": "tests/journeys/test_tamper_journey.py::test_edited_request_is_refused",
    "tamper 2": "tests/journeys/test_tamper_journey.py::test_planted_dispatch_event_is_reported",
    "unsafe symlinked path": "tests/journeys/test_tamper_journey.py::test_symlinked_store_path_refused",
    "unsafe group-readable file": "tests/journeys/test_tamper_journey.py::test_group_readable_db_refused",
    "late handle": "tests/journeys/test_late_handle.py::test_late_handle_keeps_earlier_handle",
    "defect e": "tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[e]",
}

ITEMS = (
    "defect hook",
    "sensitivity runner",
    "nested deselection",
    "coverage-map checker",
    "book journey",
    "reopen check",
    "runner marker",
    "edge cases",
    "real clock",
    "two-run comparison",
    "file modes",
    "settings check",
    "defect a",
    "defect b",
    "defect d",
    "defect f",
    "defect g",
)

ITEMS += (
    "dispatch killed before commit",
    "dispatch killed after commit",
    "dispatch killed after runner call",
    "seal killed before commit",
    "seal killed after commit",
    "cancel killed before commit",
    "cancel killed after commit",
    "resolve found",
    "resolve not found",
    "resolve lookup error",
    "launch grace",
    "not-launching refusal",
    "kill modes and event count",
)

ITEMS += (
    "dispatch swarm",
    "mixed swarm and races",
    "observer",
    "STORE_BUSY",
    "kill while locked",
    "defect c",
)

ITEMS += (
    "tamper 1",
    "tamper 2",
    "unsafe symlinked path",
    "unsafe group-readable file",
    "late handle",
    "defect e",
)


def _collected_node_ids() -> set[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"collection failed:\n{result.stdout}\n{result.stderr}"
    return {line.strip() for line in result.stdout.splitlines() if "::" in line}


def test_map_is_complete():
    test_files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("*.py")]
    violations = check_map(COVERAGE_MAP, ITEMS, collected=_collected_node_ids(), test_files=test_files)
    assert violations == [], f"FR-014/SC-006: coverage map violations: {violations}"


def test_map_has_no_entry_outside_the_required_items():
    extra = sorted(set(COVERAGE_MAP) - set(ITEMS))
    assert extra == [], f"FR-014/SC-006: map entries that no required item names: {extra}"
