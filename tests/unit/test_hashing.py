"""Request hash and sealed-value rules (FR-003, SC-003, FR-002).

API pinned by these tests (the GREEN tasks implement against it):
  request_hash(fields: dict) -> str          "sha256:<hex>" over the canonical JSON of fields,
                                             ignoring any "request_hash" key in fields
  check_sealed_values(fields: dict) -> None  raises FactoryError(INVALID_FIELD, field=<path>) for a
                                             float, NaN/inf or non-string key anywhere in fields.
Path format (chosen here): dotted keys, list items as "name[i]", e.g. "memories[1]",
"launch_description.args.temperature". For a non-string key the path is exactly that of the containing
object (e.g. "launch_description.args"), with no key suffix.
Canonical encoding (research R2, plan-mandated): sha256 of
json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
allow_nan=False).encode("utf-8").
"""

import copy
import hashlib
import json

import pytest

from software_factory.errors import FactoryError, ReasonCode

FIELDS = {
    "order_id": "ord_0123456789abcdef",
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200 é中",
    "repo": "example/service",
    "base_sha": "0123456789abcdef0123456789abcdef01234567",
    "runner_id": "claude-code",
    "launch_description": {"model": "model-a", "args": {"turns": 3}},
    "deliverable_predicate": {
        "branch": "factory/ord_0123456789abcdef",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "make test", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "required",
        "report_path": "report.md",
    },
    "memories": ["m1", "m2"],
    "conventions": "use ruff",
    "target_branch": "factory/ord_0123456789abcdef",
}

# One changed value per sealed field (dotted path for the nested model).
CHANGES = {
    "order_id": "ord_fedcba9876543210",
    "intent": "Add a status endpoint",
    "brief": "different brief",
    "repo": "example/other",
    "base_sha": "f" * 40,
    "runner_id": "other-runner",
    "launch_description": {"model": "model-a", "args": {"turns": 4}},
    "launch_description.model": "model-b",
    "deliverable_predicate": {**FIELDS["deliverable_predicate"], "pr": "optional"},
    "memories": ["m1", "m3"],
    "conventions": "use black",
    "target_branch": "factory/ord_fedcba9876543210",
}


def _expected_hash(fields):
    raw = json.dumps(
        fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _hash(fields):
    from software_factory import hashing

    try:
        return hashing.request_hash(fields)
    except FactoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - reported through the assertion message
        pytest.fail(f"request_hash must return a hash, but raised {exc!r}")


def _with(path, value):
    fields = copy.deepcopy(FIELDS)
    if "." in path:
        top, sub = path.split(".")
        fields[top][sub] = value
    else:
        fields[path] = value
    return fields


@pytest.mark.parametrize("path", list(CHANGES))
def test_canonical_encoding_and_every_field_covered(path):
    # FR-003: same fields give the same hash, in the pinned canonical encoding (R2).
    base = _hash(copy.deepcopy(FIELDS))
    assert base == _expected_hash(FIELDS), (
        "hash must be sha256:<hex> of the exact R2 canonical json.dumps bytes"
    )
    assert _hash(copy.deepcopy(FIELDS)) == base, "the same sealed fields must always hash the same"
    # FR-003 / SC-003: changing this single sealed field changes the hash.
    changed = _with(path, CHANGES[path])
    assert changed != FIELDS
    assert _hash(changed) == _expected_hash(changed), f"hash of changed {path} must follow R2"
    assert _hash(changed) != base, f"changing sealed field {path} must change the request hash"


def test_request_hash_key_excluded_from_hash():
    # data-model "Sealed request": the hash covers every field except request_hash itself.
    with_key = {**copy.deepcopy(FIELDS), "request_hash": "sha256:" + "0" * 64}
    assert _hash(with_key) == _expected_hash(FIELDS), "request_hash must not feed into itself"


def _check(fields):
    from software_factory import hashing

    try:
        hashing.check_sealed_values(fields)
    except FactoryError as exc:
        return exc
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"check_sealed_values must raise FactoryError or return, but raised {exc!r}")
    return None


@pytest.mark.parametrize(
    ("path", "mutate"),
    [
        (
            "deliverable_predicate.min_commits_past_base",
            lambda f: f["deliverable_predicate"].update(min_commits_past_base=1.5),
        ),
        ("memories[1]", lambda f: f["memories"].__setitem__(1, float("nan"))),
        ("memories[0]", lambda f: f["memories"].__setitem__(0, float("inf"))),
        (
            "launch_description.args.temperature",
            lambda f: f["launch_description"]["args"].update(temperature=0.5),
        ),
        (
            "deliverable_predicate.verify[0].expect",
            lambda f: f["deliverable_predicate"]["verify"][0].update(expect=2.0),
        ),
    ],
)
def test_non_canonical_values_refused(path, mutate):
    # R2 / data-model (plan-mandated), FR-003: float or NaN anywhere is INVALID_FIELD at the path.
    fields = copy.deepcopy(FIELDS)
    mutate(fields)
    exc = _check(fields)
    assert exc is not None, f"a float/NaN at {path} must be refused with INVALID_FIELD"
    assert exc.code == ReasonCode.INVALID_FIELD
    assert exc.field == path, f"err.field must name the path {path}, got {exc.field!r}"


def test_non_string_key_refused():
    # R2 / data-model (plan-mandated): a non-string key is INVALID_FIELD naming its path.
    fields = copy.deepcopy(FIELDS)
    fields["launch_description"]["args"][5] = "x"
    exc = _check(fields)
    assert exc is not None, "a non-string key must be refused with INVALID_FIELD"
    assert exc.code == ReasonCode.INVALID_FIELD
    assert exc.field == "launch_description.args", (
        f"err.field must be the containing object's path, got {exc.field!r}"
    )


def test_valid_values_accepted_and_true_differs_from_one():
    # R2: strings, ints, bools, null, lists, string-keyed objects are allowed.
    ok = copy.deepcopy(FIELDS)
    ok["launch_description"]["args"].update(flag=True, none=None, items=[1, "a", False])
    assert _check(ok) is None, "bool/int/null/list/str values must be accepted"
    # R2: booleans and integers are distinct JSON types, so true and 1 hash differently.
    as_true = _with("launch_description", {"model": "model-a", "args": {"v": True}})
    as_one = _with("launch_description", {"model": "model-a", "args": {"v": 1}})
    assert _hash(as_true) == _expected_hash(as_true)
    assert _hash(as_true) != _hash(as_one), "true and 1 must hash differently"
