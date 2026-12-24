"""FactoryError and the one reason-code enumeration (SC-004, FR-015)."""

from enum import StrEnum


class ReasonCode(StrEnum):
    """The single enumeration of refusal reasons, shared by errors, events and tests."""

    MISSING_FIELD = "MISSING_FIELD"
    INVALID_FIELD = "INVALID_FIELD"
    UNKNOWN_RUNNER = "UNKNOWN_RUNNER"
    SECRET_IN_BRIEF = "SECRET_IN_BRIEF"
    ORDER_SEALED = "ORDER_SEALED"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    NOT_SEALED = "NOT_SEALED"
    ALREADY_DISPATCHED = "ALREADY_DISPATCHED"
    HASH_MISMATCH = "HASH_MISMATCH"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    INVALID_FILTER = "INVALID_FILTER"
    INVALID_ACTOR = "INVALID_ACTOR"
    UNSAFE_STORE_PATH = "UNSAFE_STORE_PATH"
    LAUNCH_NOT_FOUND = "LAUNCH_NOT_FOUND"
    LAUNCH_OUTCOME_UNKNOWN = "LAUNCH_OUTCOME_UNKNOWN"
    # Added by 002-factory-database (the SQLite store).
    STORE_IMMUTABLE = "STORE_IMMUTABLE"
    STORE_BUSY = "STORE_BUSY"
    STORE_SCHEMA_UNSUPPORTED = "STORE_SCHEMA_UNSUPPORTED"
    STORE_CORRUPT = "STORE_CORRUPT"
    STORE_WRITE_FAILED = "STORE_WRITE_FAILED"
    # Added by 005-claude-local-observation (observing and stopping a run).
    RUN_TIMED_OUT = "RUN_TIMED_OUT"
    RUN_FAILED = "RUN_FAILED"
    STOP_UNCONFIRMED = "STOP_UNCONFIRMED"
    TEARDOWN_INCOMPLETE = "TEARDOWN_INCOMPLETE"
    OUTPUTS_UNAVAILABLE = "OUTPUTS_UNAVAILABLE"
    # Added by 006-verification-results (verification and result storage).
    VERIFY_IN_PROGRESS = "VERIFY_IN_PROGRESS"
    # Added by 007-order-cli (the runner-home launch refusals).
    RUNNER_HOME_UNSET = "RUNNER_HOME_UNSET"
    RUNNER_HOME_UNSAFE = "RUNNER_HOME_UNSAFE"
    RUNNER_AUTH_MISSING = "RUNNER_AUTH_MISSING"
    # Added by 007-order-cli (a transcript that could not be saved or recorded).
    TRANSCRIPT_NOT_SAVED = "TRANSCRIPT_NOT_SAVED"
    # Added by 009-pr-delivery (confined verification commands).
    CONFINEMENT_UNAVAILABLE = "CONFINEMENT_UNAVAILABLE"
    PROCESSES_LEFT = "PROCESSES_LEFT"
    # Added by 009-pr-delivery (a source repository that uses a git filter).
    GIT_FILTER_UNSUPPORTED = "GIT_FILTER_UNSUPPORTED"


class FactoryError(Exception):
    """A refusal carrying only a fixed code plus optional field and location (no free text)."""

    def __init__(
        self,
        code: ReasonCode,
        *,
        field: str | None = None,
        location: str | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.field = field
        self.location = location


class StoreConflict(Exception):
    """The order moved since the caller read it (stale ``expected_version``).

    Internal to the core and the store: never a reason code, never stored, never shown to a
    model. The core re-reads and re-checks, and gives up after a bounded number of conflicts.
    """


class IdCollision(Exception):
    """``create_order`` found its order id already taken; the core draws another and retries."""
