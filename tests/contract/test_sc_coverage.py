"""Every success criterion SC-001 to SC-006 is held by named tests that exist in the suite.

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
    # SC-001: 0 orders receive more than one launch, including 100 concurrent dispatches.
    "SC-001": [
        "tests/integration/test_dispatch_concurrency.py::test_hundred_concurrent_dispatches_one_launch",
        "tests/integration/test_dispatch_concurrency.py::test_second_dispatch_refused_while_launch_in_flight",
    ],
    # SC-002: no launch without a recorded approval whose hash equals the sealed hash.
    "SC-002": [
        "tests/integration/test_dispatch_concurrency.py::test_launch_log_joins_dispatched_events",
        "tests/integration/test_crash_points.py::test_recovered_dispatched_event_passes_join",
        "tests/unit/test_dispatch_checks.py::test_each_bad_approval_signal_refused",
        "tests/contract/test_approval_surface.py::test_only_dispatch_accepts_approval",
    ],
    # SC-003: one test per sealed field, each changing the request hash.
    "SC-003": [f"{HASHING}[{name}]" for name in SEALED_FIELDS]
    + ["tests/unit/test_hashing.py::test_request_hash_key_excluded_from_hash"],
    # SC-004: every refusal returns its named code and leaves the state unchanged.
    "SC-004": [
        "tests/integration/test_refusal_sweep.py::test_every_refusal_leaves_state_unchanged",
        "tests/integration/test_refusal_sweep.py::test_dispatch_after_cancel",
        "tests/unit/test_dispatch_checks.py::test_refused_dispatch_event_and_unchanged_state",
        "tests/unit/test_errors.py::test_reason_codes_exact_and_error_is_structured",
    ],
    # SC-005: a crash at each dispatch step leaves a valid state and no relaunch.
    "SC-005": [
        "tests/integration/test_crash_points.py::test_crash_before_commit",
        "tests/integration/test_crash_points.py::test_dead_marker_resolved_by_lookup",
        "tests/integration/test_seal_crash.py::test_crash_between_request_and_order_files",
        "tests/integration/test_store_atomicity.py::test_crash_before_replace_keeps_old_state",
    ],
    # SC-006: the lifecycle table and its documentation come from one source.
    "SC-006": [
        "tests/contract/test_lifecycle_doc.py::test_doc_matches_table",
        "tests/contract/test_lifecycle_doc.py::test_rendered_table_follows_the_table_data",
        "tests/contract/test_lifecycle_doc.py::test_doc_block_names_every_status",
    ],
}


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


def test_every_success_criterion_has_a_test():
    # SC-001..SC-006: each criterion is mapped to at least one node id, and every mapped id exists.
    assert sorted(SC_TESTS) == [f"SC-00{n}" for n in range(1, 7)]
    collected = _collected_node_ids()
    assert len(collected) > 100, "collection looks truncated"
    for criterion, node_ids in SC_TESTS.items():
        assert node_ids, f"{criterion} maps to no test"
        assert len(set(node_ids)) == len(node_ids), f"{criterion} lists a node id twice"
        for node_id in node_ids:
            exists = node_id in collected or any(c.startswith(node_id + "[") for c in collected)
            assert exists, f"{criterion}: {node_id} is not in the collected suite"
