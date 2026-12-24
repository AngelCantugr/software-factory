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
    # Added by 007-order-cli PR 3 (FR-008, FR-010): the runner-home launch refusals.
    "RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING",
    # Added by 007-order-cli PR 4 (FR-014): a failed transcript save refuses teardown.
    "TRANSCRIPT_NOT_SAVED",
    # Added by 009-pr-delivery (FR-011, FR-012): confined verification commands.
    "CONFINEMENT_UNAVAILABLE", "PROCESSES_LEFT", "GIT_FILTER_UNSUPPORTED",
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


def test_reason_codes_include_runner_refusals():
    # plan-sourced: data-model.md "New refusal codes" and tasks.md T029 for the exact set.
    # FR-008 and FR-010: launch refusals are RUNNER_HOME_UNSET and RUNNER_HOME_UNSAFE; the
    # runner-home sign-in refusal is RUNNER_AUTH_MISSING (FR-009).
    reason_code = _errors_module().ReasonCode
    names = {m.name for m in reason_code}
    for code in ("RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING"):
        assert code in names, f"ReasonCode must define {code} (FR-008/FR-010 launch refusal)"
        assert reason_code[code].value == code, f"{code} must be returned as its named code"
    assert names == EXPECTED_CODES, (
        f"ReasonCode differs: missing {sorted(EXPECTED_CODES - names)}, extra {sorted(names - EXPECTED_CODES)}"
    )


def test_cli_only_codes_kept_out_of_reason_code():
    # plan-sourced: data-model.md "New refusal codes" (cli_codes.py module, CLI-only split).
    try:
        cli_codes = importlib.import_module("software_factory.cli_codes")
    except ModuleNotFoundError:
        pytest.fail(
            "software_factory.cli_codes must exist and define CLI_CODES holding "
            "RUNNER_PROBE_FAILED (FR-009)"
        )
    codes = getattr(cli_codes, "CLI_CODES", None)
    assert codes is not None, "cli_codes must define CLI_CODES (FR-009)"
    values = {str(c.value if hasattr(c, "value") else c) for c in codes}
    assert "RUNNER_PROBE_FAILED" in values, (
        "CLI_CODES must contain RUNNER_PROBE_FAILED, the no-answer-for-another-reason outcome (FR-009)"
    )
    # FR-004 (and data-model.md): CLI-only codes stay out of the core's reason set.
    core_values = {str(m.value) for m in _errors_module().ReasonCode}
    leaked = sorted(values & core_values)
    assert not leaked, f"CLI-only codes must not be ReasonCode values, found {leaked}"


def test_reason_codes_include_transcript_not_saved():
    reason_code = _errors_module().ReasonCode
    names = {m.name for m in reason_code}

    # FR-014: a failed transcript save refuses teardown with TRANSCRIPT_NOT_SAVED, so the code exists.
    assert "TRANSCRIPT_NOT_SAVED" in names, "ReasonCode must define TRANSCRIPT_NOT_SAVED (FR-014)"
    assert reason_code["TRANSCRIPT_NOT_SAVED"].value == "TRANSCRIPT_NOT_SAVED", (
        "TRANSCRIPT_NOT_SAVED must be returned as its named code (FR-014)"
    )
    assert "TRANSCRIPT_NOT_SAVED" in EXPECTED_CODES
