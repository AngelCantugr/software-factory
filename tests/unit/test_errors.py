"""FactoryError and the one reason-code enumeration (SC-004, FR-015)."""

import importlib

import pytest

EXPECTED_CODES = {
    "MISSING_FIELD", "INVALID_FIELD", "UNKNOWN_RUNNER", "SECRET_IN_BRIEF", "ORDER_SEALED",
    "ORDER_NOT_FOUND", "ORDER_CANCELLED", "NOT_SEALED", "ALREADY_DISPATCHED", "HASH_MISMATCH",
    "APPROVAL_REQUIRED", "INVALID_TRANSITION", "INVALID_FILTER", "INVALID_ACTOR",
    "UNSAFE_STORE_PATH", "LAUNCH_NOT_FOUND", "LAUNCH_OUTCOME_UNKNOWN",
    "STORE_IMMUTABLE", "STORE_BUSY", "STORE_SCHEMA_UNSUPPORTED", "STORE_CORRUPT",
    "STORE_WRITE_FAILED",
    "RUN_TIMED_OUT", "RUN_FAILED", "STOP_UNCONFIRMED", "TEARDOWN_INCOMPLETE",
    "OUTPUTS_UNAVAILABLE",
    "VERIFY_IN_PROGRESS",
}


def _errors_module():
    return importlib.import_module("software_factory.errors")


def test_reason_code_set_includes_verify_in_progress():
    reason_code = _errors_module().ReasonCode
    names = {m.name for m in reason_code}

    # 006 FR-016: exactly one refusal code is added, VERIFY_IN_PROGRESS.
    assert "VERIFY_IN_PROGRESS" in names, "ReasonCode must define VERIFY_IN_PROGRESS (006 FR-016)"
    assert reason_code["VERIFY_IN_PROGRESS"].value == "VERIFY_IN_PROGRESS", (
        "VERIFY_IN_PROGRESS must be returned as its named code"
    )
    # FR-004 check reasons are `reason` column values, so nothing else may join the set.
    assert names == EXPECTED_CODES, (
        f"ReasonCode differs: missing {sorted(EXPECTED_CODES - names)}, extra {sorted(names - EXPECTED_CODES)}"
    )


def test_reason_codes_exact_and_error_is_structured():
    mod = _errors_module()
    reason_code = getattr(mod, "ReasonCode", None)
    factory_error = getattr(mod, "FactoryError", None)
    assert reason_code is not None, "software_factory.errors must define ReasonCode (SC-004)"
    assert factory_error is not None, "software_factory.errors must define FactoryError (FR-015)"

    # SC-004: every refusal returns its named reason code, so each named code must exist.
    # 002 FR-014: the enumeration is exactly 001's plus the five store codes, and
    # 005 FR-009, FR-011 and FR-012 add exactly five run codes, and 006 FR-016 adds one.
    names = {m.name for m in reason_code}
    assert names == EXPECTED_CODES, (
        f"ReasonCode differs: missing {sorted(EXPECTED_CODES - names)}, extra {sorted(names - EXPECTED_CODES)}"
    )
    for name in EXPECTED_CODES:
        assert name in str(reason_code[name].value), f"{name} must be returned as its named code"

    # FR-015: error carries the fixed code. field (FR-002 names the field) and location
    # (FR-016 names path and line) are optional structured attributes.
    bare = factory_error(reason_code.ORDER_NOT_FOUND)
    assert isinstance(bare, Exception)
    assert bare.code is reason_code.ORDER_NOT_FOUND
    assert bare.field is None
    assert bare.location is None

    full = factory_error(
        reason_code.INVALID_FIELD, field="launch_description.model", location="brief:3"
    )
    assert full.code is reason_code.INVALID_FIELD
    assert full.field == "launch_description.model"
    assert full.location == "brief:3"

    # FR-015: no free text anywhere; the rendered error is only the fixed code.
    assert "ORDER_NOT_FOUND" in str(bare)

    # FR-015: no other free-text argument is accepted, positional or keyword.
    with pytest.raises(TypeError):
        factory_error(reason_code.INVALID_FIELD, "runner said: boom")
    with pytest.raises(TypeError):
        factory_error(reason_code.INVALID_FIELD, message="runner said: boom")
    with pytest.raises(TypeError):
        factory_error(reason_code.INVALID_FIELD, detail="runner said: boom")
