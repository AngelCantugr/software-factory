"""check_map: what the coverage-map checker flags (spec FR-014, SC-006; research R12).

``check_map(coverage_map, items, *, collected, test_files=())`` returns a list of
``(subject, check)`` pairs, empty when the map is sound. The contract names no signature, so this
one is chosen here: ``coverage_map`` maps item -> one pytest node id; ``items`` are the items that
must be mapped; ``collected`` is the set of collected node ids (injected, so no pytest run);
``test_files`` are the paths of test files under tests/. Checks: ``unmapped`` (subject = item),
``uncollectable`` (subject = item), ``duplicate_basename`` (subject = the shared basename). As in
tests/contract/test_sc_coverage.py, a node id is satisfied by an exact collected id or by any
parametrized case ``<id>[...]``.
"""

from tests.support.coverage_map import check_map

COLLECTED = {
    "tests/journeys/test_book.py::test_book_journey",
    "tests/journeys/test_observer.py::test_observer[a]",
    "tests/journeys/test_observer.py::test_observer[b]",
}


def test_flags_unmapped_and_uncollectable():
    items = ("book journey", "observer", "late-handle journey", "dispatch swarm", "settings check")
    coverage_map = {
        "book journey": "tests/journeys/test_book.py::test_book_journey",  # exact id: fine
        "observer": "tests/journeys/test_observer.py::test_observer",  # parametrized cases: fine
        # "late-handle journey": no entry at all
        "dispatch swarm": "",  # entry with no node id
        "settings check": "tests/journeys/test_gone.py::test_renamed_away",  # does not collect
    }
    violations = check_map(coverage_map, items, collected=COLLECTED)
    # FR-014 / SC-006: exactly the unmapped items and the uncollectable id are reported.
    assert sorted(violations) == [
        ("dispatch swarm", "unmapped"),
        ("late-handle journey", "unmapped"),
        ("settings check", "uncollectable"),
    ], f"FR-014/SC-006: expected 2 unmapped items and 1 uncollectable node id, got {violations}"

    # A sound map reports nothing (SC-006: 100% of items map to a collected test).
    sound = {i: "tests/journeys/test_book.py::test_book_journey" for i in ("book journey", "observer")}
    assert check_map(sound, ("book journey", "observer"), collected=COLLECTED) == [], (
        "SC-006: a map whose every item has a collected node id must report nothing"
    )


def test_flags_duplicate_basenames():
    files = [
        "tests/unit/test_dup.py",
        "tests/contract/test_dup.py",
        "tests/unit/test_unique.py",
        "tests/journeys/test_other.py",
        # Non-test modules may share names: only test files count.
        "tests/fakes/__init__.py",
        "tests/support/__init__.py",
    ]
    violations = check_map({}, (), collected=set(), test_files=files)
    # FR-014: two test files under tests/ with one basename are flagged, once, by that basename.
    assert violations == [("test_dup.py", "duplicate_basename")], (
        f"FR-014: expected only test_dup.py flagged as a duplicate basename, got {violations}"
    )

    # Distinct basenames report nothing.
    distinct = ["tests/unit/test_a.py", "tests/contract/test_b.py"]
    assert check_map({}, (), collected=set(), test_files=distinct) == [], (
        "FR-014: distinct test basenames must not be flagged"
    )
