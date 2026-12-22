"""Launch refusals reach the order record (007 FR-008, FR-009, FR-010).

* FR-008: a launch refused before anything starts ends the order ``failed`` with the refusal code.
* FR-009: the credentials file must be a regular, owner-only file at launch.
* FR-010: the runner home must be set, exist and hold none of the credential locations.

Plan-sourced values (the spec does not name them): the exception class ``RunnerRefused(code)`` in
``software_factory.runner`` and its frozen code set (tasks.md T049/T050, data-model.md "RunnerRefused");
``TypeError`` for a missing ``runner_home``/``artefact_root`` (tasks.md T051/T052).
"""

import os

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.runners._proc import RunnerError
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    calls,
    launch_description,
    make_git_logger,
    make_repo,
    make_wrapper,
)
from tests.integration.test_dispatch_launch import FIELDS

CODES = ["RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING"]


def _refused_class():
    import software_factory.runner as module

    cls = getattr(module, "RunnerRefused", None)
    assert cls is not None, (
        "software_factory.runner must define RunnerRefused(code), the typed launch refusal "
        "(plan-sourced: tasks.md T050)"
    )
    return cls


def _dispatch(core, order_id, sealed_hash):
    """Dispatch; return the FactoryError it raised, or None."""
    try:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    except FactoryError as err:
        return err
    return None


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


def _sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


@pytest.mark.parametrize("code", CODES)
def test_runner_refused_ends_failed_with_its_code(core, runner, store_root, code):
    refused = _refused_class()
    order_id, sealed_hash = _sealed(core)
    runner.raise_on_launch(refused(code))

    err = _dispatch(core, order_id, sealed_hash)

    assert err is None or err.code != "LAUNCH_OUTCOME_UNKNOWN", (
        f"a RunnerRefused({code!r}) is a known refusal, not an unknown launch outcome (FR-008)"
    )
    order = core.get_order("operator", order_id)
    assert order["status"] == "failed", (
        f"a launch refused with {code} ends the order failed, got {order['status']!r} (FR-008)"
    )
    assert order["reason"] == code, f"the failed order's reason is the refusal code {code} (FR-008)"
    last = Store(store_root).read_events(order_id)[-1]
    assert (last["from_status"], last["to_status"], last["reason"]) == ("launching", "failed", code), (
        f"the last event commits launching -> failed with reason {code} (FR-008)"
    )
    assert runner.launch_count(order_id) == 1, "exactly one consumed attempt (FR-008)"
    again = _dispatch(core, order_id, sealed_hash)
    assert again is not None and again.code == "ALREADY_DISPATCHED", (
        "the attempt stays consumed: a second dispatch is refused ALREADY_DISPATCHED (FR-008)"
    )
    assert runner.launch_count(order_id) == 1, "a refused launch is never retried (FR-008)"


@pytest.mark.parametrize(
    "make_exc",
    [
        pytest.param(lambda: _refused_class()("SOMETHING_ELSE"), id="unknown-code"),
        pytest.param(lambda: RunnerError(), id="plain-runner-error"),
    ],
)
def test_other_launch_failures_stay_unknown_outcome(core, runner, make_exc):
    order_id, sealed_hash = _sealed(core)
    runner.raise_on_launch(make_exc())

    err = _dispatch(core, order_id, sealed_hash)

    assert err is not None and err.code == "LAUNCH_OUTCOME_UNKNOWN", (
        "an unknown refusal code or a plain RunnerError stays LAUNCH_OUTCOME_UNKNOWN (FR-008)"
    )
    order = core.get_order("operator", order_id)
    assert order["status"] == "launching", f"the order stays launching, got {order['status']!r} (FR-008)"
    assert order["reason"] != "SOMETHING_ELSE", "the unvalidated code is never recorded as the reason"
    assert runner.launch_count(order_id) == 1, "no retry"


def _good_home(tmp_path):
    home = tmp_path / "runner-home"
    (home / ".claude").mkdir(parents=True)
    creds = home / ".claude" / ".credentials.json"
    creds.write_text("{}")
    creds.chmod(0o600)
    return home


def _missing_home(tmp_path):
    return tmp_path / "no-such-home"


def _home_with_ssh(tmp_path):
    home = _good_home(tmp_path)
    (home / ".ssh").mkdir()
    return home


def _no_credentials(tmp_path):
    home = _good_home(tmp_path)
    (home / ".claude" / ".credentials.json").unlink()
    return home


def _loose_credentials(tmp_path):
    home = _good_home(tmp_path)
    (home / ".claude" / ".credentials.json").chmod(0o644)
    return home


@pytest.mark.parametrize(
    ("build_home", "code"),
    [
        pytest.param(_missing_home, "RUNNER_HOME_UNSET", id="home-missing"),
        pytest.param(_home_with_ssh, "RUNNER_HOME_UNSAFE", id="home-holds-ssh"),
        pytest.param(_no_credentials, "RUNNER_AUTH_MISSING", id="credentials-missing"),
        pytest.param(_loose_credentials, "RUNNER_AUTH_MISSING", id="credentials-0644"),
    ],
)
def test_claude_local_refuses_before_any_process(tmp_path, build_home, code):
    refused = _refused_class()
    import software_factory.runners.claude_local as module

    repo, sha = make_repo(tmp_path)
    wrapper, claude_log, _ = make_wrapper(tmp_path)
    git, git_log = make_git_logger(tmp_path)
    home = build_home(tmp_path)
    root = tmp_path / "runner-root"
    artefacts = tmp_path / "artefacts"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    runner = module.ClaudeLocalRunner(
        root=root, claude=str(wrapper), git=str(git), env=env,
        runner_home=home, artefact_root=artefacts,
    )  # fmt: skip

    try:
        runner.launch(ORDER_ID, launch_description(repo, sha))
        raised = None
    except Exception as exc:  # noqa: BLE001 - the type is asserted below
        raised = exc

    assert isinstance(raised, refused) and raised.code == code, (
        f"launch must raise RunnerRefused({code!r}), got {raised!r} (FR-008, FR-009, FR-010)"
    )
    assert calls(claude_log) == [], "the stub claude must not be called before a refusal (FR-008)"
    assert not git_log.exists() or git_log.read_text() == "", (
        "no git subprocess may run before a refusal (plan-sourced: tasks.md T051, data-model.md)"
    )
    assert not (root / ORDER_ID).exists(), "no order directory or worktree may exist after a refusal (FR-008)"
    assert not artefacts.exists() or not any(artefacts.rglob("*")), (
        "no order settings file or other artefact may exist after a refusal (FR-008)"
    )


def test_claude_local_requires_runner_home_and_artefact_root(tmp_path):
    import software_factory.runners.claude_local as module

    home = _good_home(tmp_path)
    full = {"runner_home": home, "artefact_root": tmp_path / "a"}
    try:
        module.ClaudeLocalRunner(root=tmp_path / "r", **full)
    except TypeError as exc:
        pytest.fail(f"ClaudeLocalRunner must accept runner_home and artefact_root keywords: {exc}")
    for missing in full:
        given = {k: v for k, v in full.items() if k != missing}
        with pytest.raises(TypeError) as info:
            module.ClaudeLocalRunner(root=tmp_path / "r", **given)
        assert missing in str(info.value), (
            f"omitting {missing} must be a TypeError naming it: runner_home and artefact_root are "
            "required keyword arguments (plan-sourced: tasks.md T052)"
        )


@pytest.mark.parametrize("code", CODES)
def test_refused_dispatch_returns_failed_never_launching(core, runner, code):
    refused = _refused_class()
    order_id, sealed_hash = _sealed(core)
    runner.raise_on_launch(refused(code))

    returned = core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert returned == "failed", (
        f"dispatch of a launch refused with {code} reports the order failed, got {returned!r} (FR-008)"
    )
    assert returned != "launching", "a known refusal is never reported as a launch in flight (FR-008)"
