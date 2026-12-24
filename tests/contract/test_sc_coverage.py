"""Every success criterion of 001 (SC-001 to SC-006) and 002 (SC-001 to SC-008), keyed ``001/SC-nnn``
and ``002/SC-nnn``, is held by named tests that exist in the suite.

The mapping below is explicit and written by hand. A listed node id is satisfied by an exact
collected id or, for a parametrized test, by any collected case of that function. Node ids are
checked against real pytest collection, so a renamed or deleted test fails here.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HASHING = "tests/unit/test_hashing.py::test_canonical_encoding_and_every_field_covered"
SEALED_FIELDS = (
    "order_id",
    "intent",
    "brief",
    "repo",
    "base_sha",
    "runner_id",
    "launch_description",
    "launch_description.model",
    "deliverable_predicate",
    "memories",
    "conventions",
    "target_branch",
)

SC_TESTS = {
    # 001 SC-001: 0 orders receive more than one launch, including 100 concurrent dispatches.
    "001/SC-001": [
        "tests/integration/test_dispatch_concurrency.py::test_hundred_concurrent_dispatches_one_launch",
        "tests/integration/test_dispatch_concurrency.py::test_second_dispatch_refused_while_launch_in_flight",
    ],
    # 001 SC-002: no launch without a recorded approval whose hash equals the sealed hash.
    "001/SC-002": [
        "tests/integration/test_dispatch_concurrency.py::test_launch_log_joins_dispatched_events",
        "tests/integration/test_crash_points.py::test_dispatched_event_lands_with_the_commit_and_passes_join",
        "tests/unit/test_dispatch_checks.py::test_each_bad_approval_signal_refused",
        "tests/contract/test_approval_surface.py::test_only_dispatch_accepts_approval",
    ],
    # 001 SC-003: one test per sealed field, each changing the request hash.
    "001/SC-003": [f"{HASHING}[{name}]" for name in SEALED_FIELDS]
    + ["tests/unit/test_hashing.py::test_request_hash_key_excluded_from_hash"],
    # 001 SC-004: every refusal returns its named code and leaves the state unchanged.
    "001/SC-004": [
        "tests/integration/test_refusal_sweep.py::test_every_refusal_leaves_state_unchanged",
        "tests/integration/test_refusal_sweep.py::test_dispatch_after_cancel",
        "tests/unit/test_dispatch_checks.py::test_refused_dispatch_event_and_unchanged_state",
        "tests/unit/test_errors.py::test_reason_codes_exact_and_error_is_structured",
    ],
    # 001 SC-005: a crash at each dispatch step leaves a valid state and no relaunch.
    "001/SC-005": [
        "tests/integration/test_crash_points.py::test_crash_before_commit",
        "tests/integration/test_crash_points.py::test_dead_marker_resolved_by_lookup",
        "tests/integration/test_seal_crash.py::test_crash_before_seal_commit",
        "tests/integration/test_store_crash.py::test_kill_around_create_and_commit",
    ],
    # 001 SC-006: the lifecycle table and its documentation come from one source.
    "001/SC-006": [
        "tests/contract/test_lifecycle_doc.py::test_doc_matches_table",
        "tests/contract/test_lifecycle_doc.py::test_rendered_table_follows_the_table_data",
        "tests/contract/test_lifecycle_doc.py::test_doc_block_names_every_status",
    ],
    # 002 SC-001: a kill at every write point leaves orders and events in step.
    "002/SC-001": [
        "tests/integration/test_core_crash_points.py::test_kill_at_every_write_point_leaves_the_store_consistent",
        "tests/integration/test_store_crash.py::test_kill_around_create_and_commit",
        "tests/integration/test_store_crash.py::test_kill_around_event_only_append",
        "tests/integration/test_store_crash.py::test_kill_around_clear_marker",
        "tests/integration/test_store_crash.py::test_kill_during_initialisation",
    ],
    # 002 SC-002: 100 racing dispatches over 20 orders give one launch and one approval each.
    "002/SC-002": [
        "tests/integration/test_core_concurrency.py::test_hundred_racing_dispatches_one_launch_each",
        "tests/integration/test_store_concurrency.py::test_two_process_race_leaves_one_attempt_each",
    ],
    # 002 SC-003: attempts to change what must not change are refused.
    "002/SC-003": [
        "tests/unit/test_store_immutability.py::test_second_approval_or_attempt_refused",
        "tests/unit/test_store_immutability.py::test_event_update_and_delete_refused",
        "tests/unit/test_store_immutability.py::test_replace_route_closed",
        "tests/unit/test_store_immutability.py::test_sealed_request_is_write_once",
    ],
    # 002 SC-004: an out-of-band edit of a sealed request refuses dispatch with HASH_MISMATCH.
    "002/SC-004": [
        "tests/integration/test_tamper.py::test_tampered_sealed_field_refused",
        "tests/unit/test_store_immutability.py::test_read_request_tampered_body_refused",
    ],
    # 002 SC-005: the 001 suite passes on the new store and this map is complete.
    "002/SC-005": [
        "tests/contract/test_sc_coverage.py::test_every_success_criterion_has_a_test",
        "tests/unit/test_core_store.py::test_core_runs_on_sqlite_store",
    ],
    # 002 SC-006: the core touches no store internals.
    "002/SC-006": [
        "tests/contract/test_store_seam.py::test_create_update_seal_use_public_store_operations",
        "tests/contract/test_store_seam.py::test_dispatch_uses_public_store_operations",
        "tests/contract/test_store_seam.py::test_remaining_operations_use_public_store_operations",
    ],
    # 002 SC-007: the questions return the known answers on a seeded store.
    "002/SC-007": [
        "tests/integration/test_store_seeded_questions.py::test_seeded_store_known_answers",
        "tests/integration/test_store_seeded_questions.py::test_core_get_events_equals_the_exported_history",
    ],
    # 002 SC-008: unsafe or foreign files are refused when opened.
    "002/SC-008": [
        "tests/unit/test_store_open.py::test_symlinked_paths_refused",
        "tests/unit/test_store_open.py::test_broad_permissions_refused",
        "tests/unit/test_store_open.py::test_newer_schema_refused_without_side_files",
        "tests/unit/test_store_open.py::test_corrupt_or_foreign_file_refused",
        "tests/integration/test_store_open_race.py::test_two_process_first_open",
    ],
}


def _collected_node_ids() -> set[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"collection failed:\n{result.stdout}\n{result.stderr}"
    )
    return {line.strip() for line in result.stdout.splitlines() if "::" in line}


def test_every_success_criterion_has_a_test():
    # 001 SC-001..SC-006: each criterion is mapped to at least one node id, and every mapped id exists.
    assert sorted(SC_TESTS) == [f"001/SC-00{n}" for n in range(1, 7)] + [
        f"002/SC-00{n}" for n in range(1, 9)
    ]
    collected = _collected_node_ids()
    assert len(collected) > 100, "collection looks truncated"
    for criterion, node_ids in SC_TESTS.items():
        assert node_ids, f"{criterion} maps to no test"
        assert len(set(node_ids)) == len(node_ids), f"{criterion} lists a node id twice"
        for node_id in node_ids:
            exists = node_id in collected or any(
                c.startswith(node_id + "[") for c in collected
            )
            assert exists, f"{criterion}: {node_id} is not in the collected suite"


# 004 success criteria (spec.md SC-001..SC-006) to the artifact plan.md "SC to artifact" names.
# ``SC_COVERAGE_004`` maps each criterion to its node ids and artifact paths; the test below reads it by name.
SC_COVERAGE_004 = {
    "004/SC-001": [
        "tests/integration/test_claude_local_crash.py::test_crash_between_launch_and_commit_finds_the_session",
        "tests/integration/test_claude_local_crash.py::test_late_handle_race_ends_with_the_listed_id",
    ],
    "004/SC-002": [
        "tests/integration/test_claude_local_text.py::test_launch_failures_never_carry_runner_text",
        "tests/integration/test_claude_local_text.py::test_lookup_failures_never_carry_runner_text",
    ],
    "004/SC-003": [
        "tests/integration/test_claude_local_launch.py::test_core_dispatch_records_handle",
        "tests/integration/test_claude_local_launch.py::test_refusals_start_nothing_and_leave_no_branch",
    ],
    "004/SC-004": ["specs/004-claude-local-runner/timings.md"],
    "004/SC-005": ["specs/004-claude-local-runner/acceptance-runs.md"],
    "004/SC-006": ["specs/004-claude-local-runner/s4-findings.md"],
}

_ARTIFACTS_004 = {
    "004/SC-001": "tests/integration/test_claude_local_crash.py",
    "004/SC-002": "tests/integration/test_claude_local_text.py",
    "004/SC-003": "tests/integration/test_claude_local_launch.py",
    "004/SC-004": "specs/004-claude-local-runner/timings.md",
    "004/SC-005": "specs/004-claude-local-runner/acceptance-runs.md",
    "004/SC-006": "specs/004-claude-local-runner/s4-findings.md",
}


def test_every_004_success_criterion_has_named_tests():
    # 004/SC-001..SC-006: the module holds the mapping, keyed exactly by the six criteria.
    mapping = globals().get("SC_COVERAGE_004")
    assert mapping is not None, (
        "tests/contract/test_sc_coverage.py must define SC_COVERAGE_004"
    )
    assert sorted(mapping) == sorted(_ARTIFACTS_004), (
        "SC_COVERAGE_004 must hold exactly 004/SC-001 to 004/SC-006"
    )
    collected = _collected_node_ids()
    for criterion, artifact in _ARTIFACTS_004.items():
        entries = mapping[criterion]
        assert entries, f"{criterion} maps to no test or artifact"
        assert len(set(entries)) == len(entries), f"{criterion} lists an entry twice"
        # Each criterion is mapped to the artifact plan.md names for it.
        if artifact.endswith(".py"):
            assert any(e.startswith(artifact + "::") for e in entries), (
                f"{criterion} must map to a test in {artifact}"
            )
        else:
            assert artifact in entries, f"{criterion} must map to {artifact}"
            if not artifact.endswith(
                "timings.md"
            ):  # timings.md is generated by `task runner:time` and git-ignored
                assert (ROOT / artifact).is_file(), (
                    f"{criterion}: {artifact} does not exist"
                )
        # Every listed node id exists in real collection (artifact paths are checked above).
        for entry in entries:
            if "::" not in entry:
                continue
            exists = entry in collected or any(
                c.startswith(entry + "[") for c in collected
            )
            assert exists, f"{criterion}: {entry} is not in the collected suite"


SC_COVERAGE_005 = {
    "005/SC-001": [
        "tests/integration/test_observe.py::test_observe_refusals",
        "tests/integration/test_observe.py::test_before_limit_nothing_changes",
        "tests/integration/test_observe.py::test_unreadable_poll_changes_nothing",
        "tests/integration/test_observe.py::test_finished_is_recorded_once",
        "tests/integration/test_observe.py::test_failed_run_keeps_checkout",
        "tests/integration/test_observe.py::test_timeout_records_then_stops",
    ],
    "005/SC-002": [
        "tests/integration/test_run_concurrency.py::test_twenty_concurrent_calls_record_once",
        "tests/integration/test_run_concurrency.py::test_conflict_while_recording_release",
    ],
    "005/SC-003": [
        "tests/integration/test_claude_local_text.py::test_observation_failures_never_carry_runner_text",
        "tests/integration/test_observe.py::test_unreadable_poll_changes_nothing",
        "tests/integration/test_observe.py::test_each_teardown_failure_has_its_own_single_event",
    ],
    "005/SC-004": [
        "tests/integration/test_observation_release.py::test_release_removes_sessions_and_checkout_keeps_branch",
        "tests/integration/test_observation_release.py::test_cancel_kills_processes_in_the_checkout",
        "tests/integration/test_observation_release.py::test_cancel_raises_when_processes_unconfirmed",
    ],
    "005/SC-005": ["specs/005-claude-local-observation/acceptance-runs.md"],
    "005/SC-006": ["specs/005-claude-local-observation/timings.md"],
    "005/SC-007": [
        "tests/integration/test_observation_commit.py::test_collect_runs_no_hook_and_ignores_rewritten_gitfile",
        "tests/integration/test_observation_commit.py::test_collect_commits_leftover_work_once",
    ],
}


# 005 success criteria (spec.md SC-001..SC-007) to the artifacts plan.md "SC to artifact" names.
_ARTIFACTS_005 = {
    "005/SC-001": ("tests/integration/test_observe.py",),
    "005/SC-002": ("tests/integration/test_run_concurrency.py",),
    "005/SC-003": (
        "tests/integration/test_claude_local_text.py",
        "tests/integration/test_observe.py",
    ),
    "005/SC-004": ("tests/integration/test_observation_release.py",),
    "005/SC-005": ("specs/005-claude-local-observation/acceptance-runs.md",),
    "005/SC-006": ("specs/005-claude-local-observation/timings.md",),
    "005/SC-007": ("tests/integration/test_observation_commit.py",),
}


def test_every_005_success_criterion_has_named_tests():
    # 005/SC-001..SC-007: the module holds the mapping, keyed exactly by the seven criteria.
    mapping = globals().get("SC_COVERAGE_005")
    assert mapping is not None, (
        "tests/contract/test_sc_coverage.py must define SC_COVERAGE_005, mapping 005/SC-001 "
        "to 005/SC-007 to the tests and artifacts that hold them"
    )
    assert sorted(mapping) == sorted(_ARTIFACTS_005), (
        "SC_COVERAGE_005 must hold exactly 005/SC-001 to 005/SC-007"
    )
    collected = _collected_node_ids()
    for criterion, artifacts in _ARTIFACTS_005.items():
        entries = mapping[criterion]
        assert entries, f"{criterion} maps to no test or artifact"
        assert len(set(entries)) == len(entries), f"{criterion} lists an entry twice"
        for artifact in artifacts:
            if artifact.endswith(".py"):
                assert any(e.startswith(artifact + "::") for e in entries), (
                    f"{criterion} must map to a test in {artifact}"
                )
            else:
                assert artifact in entries, f"{criterion} must map to {artifact}"
                # timings.md is generated by `task observation:time` and git-ignored.
                if not artifact.endswith("timings.md"):
                    assert (ROOT / artifact).is_file(), (
                        f"{criterion}: {artifact} does not exist"
                    )
        for entry in entries:
            if "::" not in entry:
                continue
            exists = entry in collected or any(
                c.startswith(entry + "[") for c in collected
            )
            assert exists, f"{criterion}: {entry} is not in the collected suite"


# 007 success criteria (spec.md SC-001..SC-006) to the artifacts plan.md "SC to artifact" names
# (plan-sourced, plan.md "SC to artifact"; tasks.md T166/T167). The mapping itself is chosen by the
# GREEN task: ``SC_COVERAGE_007`` in tests/support/coverage_map.py, keyed ``007/SC-nnn``, each value a
# list of test node ids and artifact paths.
_ARTIFACTS_007 = {
    "007/SC-001": (
        "tests/integration/test_cli_journey.py",
        "specs/007-order-cli/acceptance-runs.md",
        "specs/007-order-cli/measures.md",
    ),
    "007/SC-002": (
        "tests/unit/test_cli_dispatch.py",
        "specs/007-order-cli/measures.md",
    ),
    "007/SC-003": (
        "specs/007-order-cli/acceptance-runs.md",
        "tests/unit/test_runner_home.py",
    ),
    "007/SC-004": (
        "tests/integration/test_transcript_capture.py",
        "tests/integration/test_cli_journey.py",
    ),
    "007/SC-005": ("tests/unit/test_cli_report.py",),
    "007/SC-006": ("specs/007-order-cli/acceptance-runs.md",),
}


def test_007_success_criteria_are_mapped():
    # 007 SC-001..SC-006: the coverage map holds exactly these six criteria, each mapped to the
    # artifacts plan.md names for it, and every listed node id exists in real collection.
    from tests.support import coverage_map

    mapping = getattr(coverage_map, "SC_COVERAGE_007", None)
    assert mapping is not None, (
        "tests/support/coverage_map.py must define SC_COVERAGE_007, mapping 007/SC-001 to "
        "007/SC-006 to the tests and artifacts that hold them"
    )
    assert sorted(mapping) == sorted(_ARTIFACTS_007), (
        "SC_COVERAGE_007 must hold exactly 007/SC-001 to 007/SC-006"
    )
    collected = _collected_node_ids()
    for criterion, artifacts in _ARTIFACTS_007.items():
        entries = mapping[criterion]
        assert entries, f"{criterion} maps to no test or artifact"
        assert len(set(entries)) == len(entries), f"{criterion} lists an entry twice"
        for artifact in artifacts:
            if artifact.endswith(".py"):
                assert any(e.startswith(artifact + "::") for e in entries), (
                    f"{criterion} must map to a test in {artifact}"
                )
            else:
                assert artifact in entries, f"{criterion} must map to {artifact}"
                # acceptance-runs.md is written by the attested paid run (T168), not by this PR's code.
                if not artifact.endswith("acceptance-runs.md"):
                    assert (ROOT / artifact).is_file(), (
                        f"{criterion}: {artifact} does not exist"
                    )
        for entry in entries:
            if "::" not in entry:
                continue
            exists = entry in collected or any(
                c.startswith(entry + "[") for c in collected
            )
            assert exists, f"{criterion}: {entry} is not in the collected suite"


# 008 success criteria (spec.md SC-001..SC-007). The mapping itself is chosen by the GREEN task:
# ``SC_COVERAGE_008`` in tests/support/coverage_map.py, keyed ``008/SC-nnn``, each value a list of
# test node ids and repo-relative artifact paths.
_CRITERIA_008 = tuple(f"008/SC-{n:03d}" for n in range(1, 8))
# Only what a source document pins: plan.md "Design notes" places SC-006's timing tests in these two
# files, and SC-007 is an acceptance run, recorded in acceptance-runs.md.
_ARTIFACTS_008 = {
    "008/SC-006": (
        "tests/unit/test_verification_checks.py",
        "tests/integration/test_verify_real_git.py",
    ),
    "008/SC-007": ("specs/008-scope-check/acceptance-runs.md",),
}


def test_every_008_success_criterion_has_named_tests():
    # 008 FR-017, SC-001..SC-007: the coverage map holds exactly these seven criteria, every listed
    # test exists in real collection and every listed path exists.
    from tests.support import coverage_map

    mapping = getattr(coverage_map, "SC_COVERAGE_008", None)
    assert mapping is not None, (
        "tests/support/coverage_map.py must define SC_COVERAGE_008, mapping 008/SC-001 to "
        "008/SC-007 to the tests and artifacts that hold them"
    )
    assert sorted(mapping) == sorted(_CRITERIA_008), (
        "SC_COVERAGE_008 must hold exactly 008/SC-001 to 008/SC-007"
    )
    collected = _collected_node_ids()
    for criterion, entries in mapping.items():
        assert entries, f"{criterion} maps to no test or artifact"
        assert len(set(entries)) == len(entries), f"{criterion} lists an entry twice"
        # SC-001 to SC-006 are measured in the default suite, so a document alone does not hold them.
        if criterion != "008/SC-007":
            assert any("::" in e for e in entries), f"{criterion} must map to a test"
        for entry in entries:
            if "::" in entry:
                exists = entry in collected or any(
                    c.startswith(entry + "[") for c in collected
                )
                assert exists, f"{criterion}: {entry} is not in the collected suite"
            else:
                assert (ROOT / entry).is_file(), f"{criterion}: {entry} does not exist"
        for artifact in _ARTIFACTS_008.get(criterion, ()):
            if artifact.endswith(".py"):
                assert any(e.startswith(artifact + "::") for e in entries), (
                    f"{criterion} must map to a test in {artifact}"
                )
            else:
                assert artifact in entries, f"{criterion} must map to {artifact}"


# 009 success criteria delivered so far. PR 1 (confinement) delivers SC-003 only; later PRs add their
# own criteria here and in ``SC_COVERAGE_009`` in tests/support/coverage_map.py (same shape as 008).
# SC-003 names each kind of canary, so each kind pins the test that holds it, and its live session
# (FR-013) is recorded in acceptance-runs.md.
_RUNS_009 = "specs/009-pr-delivery/acceptance-runs.md"
_CONFINEMENT = "tests/integration/test_confinement.py"
_REQUIRED_009 = {
    "009/SC-003": (
        _CONFINEMENT + "::test_outside_reads_refused",  # files, outside environment
        "tests/integration/test_local_git_verifier.py"
        "::test_checkout_holds_only_reachable_objects",  # stashed objects
        _CONFINEMENT + "::test_outside_writes_refused",  # writes
        _CONFINEMENT + "::test_local_network_refused",  # connections
        _CONFINEMENT + "::test_credential_services_refused",  # credential requests
        _RUNS_009,  # the live session
    ),
}


# Records every collected item before tests/conftest.py deselects the ``macos`` ones off macOS.
_COLLECT_BEFORE_DESELECTION = """
import sys
import pytest

class Recorder:
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        for item in items:
            print("NODE " + item.nodeid)

sys.exit(pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider"], plugins=[Recorder()]))
"""


def _node_ids_on_any_platform() -> set[str]:
    result = subprocess.run(
        [sys.executable, "-c", _COLLECT_BEFORE_DESELECTION],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"collection failed:\n{result.stdout}\n{result.stderr}"
    )
    return {
        line.removeprefix("NODE ").strip()
        for line in result.stdout.splitlines()
        if line.startswith("NODE ")
    }


def test_sc_coverage_009():
    # 009 SC-003: every criterion delivered so far maps to collected tests, ``macos`` ones included
    # on every platform, and to the record of the live run.
    from tests.support import coverage_map

    mapping = getattr(coverage_map, "SC_COVERAGE_009", None)
    assert mapping is not None, (
        "tests/support/coverage_map.py must define SC_COVERAGE_009, mapping 009/SC-003 to the "
        "tests and artifacts that hold it"
    )
    assert sorted(mapping) == sorted(_REQUIRED_009), (
        f"SC_COVERAGE_009 must hold exactly {sorted(_REQUIRED_009)}, "
        "the criteria delivered so far"
    )
    collected = _node_ids_on_any_platform()
    for criterion, required in _REQUIRED_009.items():
        entries = mapping[criterion]
        assert len(set(entries)) == len(entries), f"{criterion} lists an entry twice"
        for item in required:
            assert item in entries, f"{criterion} must map to {item}"
        for entry in entries:
            if "::" in entry:
                exists = entry in collected or any(
                    c.startswith(entry + "[") for c in collected
                )
                assert exists, f"{criterion}: {entry} is not in the collected suite"
            # acceptance-runs.md is written by Angel's live run (tasks.md T053), not by this PR's code.
            elif entry != _RUNS_009:
                assert (ROOT / entry).is_file(), f"{criterion}: {entry} does not exist"
