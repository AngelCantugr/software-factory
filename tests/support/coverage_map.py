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
