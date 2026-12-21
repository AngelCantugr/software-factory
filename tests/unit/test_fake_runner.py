"""The fake runner keeps a durable call log and can fail, block or die on demand (research R6)."""

import datetime
import inspect
import json
import multiprocessing
import threading

import pytest

import software_factory.runner as port
from tests.fakes.runner import FakeRunner

EXIT_CODE = 23


class _CustomError(Exception):
    pass


def _launch_then_exit(log_path, order_id):
    """Spawn-child target: the fake must record the launch, then os._exit with EXIT_CODE."""
    runner = FakeRunner(log_path)
    runner.exit_after_launch(EXIT_CODE)
    runner.launch(order_id, {"cmd": "x"})


def _records(log_path):
    text = log_path.read_text() if log_path.exists() else ""
    return [json.loads(line) for line in text.splitlines()]


def test_fake_logs_durably_and_switches_work(tmp_path):
    # Plan-sourced (research R6); supports FR-008 (launch counts) and SC-002 (launch log).
    log = tmp_path / "runner.jsonl"
    runner = FakeRunner(log)

    runner.launch("order-a", {"cmd": "x"})
    runner.lookup("order-a")
    runner.lookup("order-a")
    runner.lookup("order-b")

    # Per-order per-method counts, exact.
    assert runner.launch_count("order-a") == 1
    assert runner.lookup_count("order-a") == 2
    assert runner.launch_count("order-b") == 0
    assert runner.lookup_count("order-b") == 1

    # One JSON line per call, in call order, naming order and method.
    records = _records(log)
    assert [(r.get("order_id"), r.get("method")) for r in records] == [
        ("order-a", "launch"),
        ("order-a", "lookup"),
        ("order-a", "lookup"),
        ("order-b", "lookup"),
    ]

    # Counts come from the file, so a fresh instance on the same log sees them.
    again = FakeRunner(log)
    assert again.launch_count("order-a") == 1
    assert again.lookup_count("order-a") == 2

    # Arbitrary exception carrying a marker string; the attempt is still logged.
    marker = "MARKER-7f3a9c"
    failing = FakeRunner(tmp_path / "raise.jsonl")
    failing.raise_on_launch(_CustomError(marker))
    with pytest.raises(_CustomError, match=marker):
        failing.launch("order-r", {})
    assert failing.launch_count("order-r") == 1

    # Block until released.
    blocking = FakeRunner(tmp_path / "block.jsonl")
    blocking.block_launch()
    outcome = []
    worker = threading.Thread(
        target=lambda: outcome.append(blocking.launch("order-k", {})), daemon=True
    )
    worker.start()
    worker.join(timeout=0.3)
    assert worker.is_alive(), "launch must block until open_launch_gate() is called"
    blocking.open_launch_gate()
    worker.join(timeout=10)
    assert not worker.is_alive(), "launch must return after open_launch_gate()"
    assert len(outcome) == 1

    # os._exit after recording a launch, in a spawned child; the log survives the crash.
    exit_log = tmp_path / "exit.jsonl"
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(target=_launch_then_exit, args=(exit_log, "order-x"))
    proc.start()
    proc.join(timeout=30)
    if proc.is_alive():
        proc.kill()
        proc.join()
        pytest.fail("child did not exit within the timeout")
    assert proc.exitcode == EXIT_CODE
    assert [(r.get("order_id"), r.get("method")) for r in _records(exit_log)] == [
        ("order-x", "launch")
    ]
    assert FakeRunner(exit_log).launch_count("order-x") == 1


def test_counts_are_zero_before_any_call(tmp_path):
    log = tmp_path / "none.jsonl"
    fake = FakeRunner(log)

    assert fake.launch_count("x") == 0
    assert fake.lookup_count("x") == 0
    assert not log.exists()


def test_launch_returns_configured_handle(tmp_path):
    # FR-008b: the blocked launch is configured to return H2 (lookup is not involved).
    runner = FakeRunner(tmp_path / "handle.jsonl")
    assert hasattr(runner, "launch_returns"), (
        "FR-008b: FakeRunner.launch_returns(handle) must exist so the late-handle journey "
        "can make launch return a handle H2"
    )
    h2 = {"pid": 4242, "tag": "H2"}

    runner.launch_returns(h2)
    result = runner.launch("order-h", {"cmd": "x"})

    assert result == h2, f"FR-008b: launch must return the configured handle H2, got {result!r}"
    assert runner.lookup_count("order-h") == 0, "FR-008b: lookup must not be involved"
    assert runner.launch_count("order-h") == 1


def test_hook_runs_inside_launch(tmp_path):
    # FR-008b: the journey commits H1 through the store while the launch is in flight; the
    # hook runs synchronously inside launch, after the call is recorded, before launch returns.
    runner = FakeRunner(tmp_path / "hook.jsonl")
    assert hasattr(runner, "hook"), (
        "FR-008b: FakeRunner.hook (callable run inside launch) must exist so the journey "
        "can commit H1 while launch is in flight"
    )
    seen = []

    def hook():
        seen.append(("hook", runner.launch_count("order-j"), threading.current_thread()))

    runner.hook = hook
    result = runner.launch("order-j", {"cmd": "x"})
    seen.append(("returned", result))

    assert [s[0] for s in seen] == ["hook", "returned"], (
        f"FR-008b: hook must run exactly once, before launch returns; got {[s[0] for s in seen]}"
    )
    assert seen[0][1] == 1, "FR-008b: hook must run after the launch call is recorded"
    assert seen[0][2] is threading.current_thread(), "FR-008b: hook must run synchronously"


def test_default_launch_return_unchanged(tmp_path):
    # Without a configured handle, launch keeps returning {"order_id": order_id}.
    runner = FakeRunner(tmp_path / "default.jsonl")

    assert runner.launch("order-d", {"cmd": "x"}) == {"order_id": "order-d"}


# FR-002 and contracts/runner-observation.md: the four operations added to the Runner interface.
OBSERVATION_PARAMETERS = {
    "poll": ["order_id", "handle"],
    "cancel": ["order_id", "handle"],
    "collect": ["order_id", "handle", "launch_description"],
    "release": ["order_id", "handle", "launch_description"],
}


def _call(runner, method, order_id):
    arguments = {
        "order_id": order_id,
        "handle": "0a1b2c3d",
        "launch_description": {"cmd": "x"},
    }
    return getattr(runner, method)(
        *(arguments[name] for name in OBSERVATION_PARAMETERS[method])
    )


def test_observation_methods_are_logged_and_scriptable(tmp_path):
    missing_types = [n for n in ("Poll", "Outputs") if not hasattr(port, n)]
    assert missing_types == [], (
        f"FR-002: software_factory.runner must export {missing_types} for poll and collect"
    )
    seen_at = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)
    poll_value = port.Poll(state="finished", last_activity=seen_at)
    assert (poll_value.state, poll_value.last_activity) == ("finished", seen_at)
    assert port.Poll("running", None).last_activity is None
    outputs_value = port.Outputs(branch="factory/order-a", checkout="/runs/order-a/work")
    assert (outputs_value.branch, outputs_value.checkout) == (
        "factory/order-a",
        "/runs/order-a/work",
    )
    assert port.Outputs("factory/order-a", None).checkout is None

    for method, parameters in OBSERVATION_PARAMETERS.items():
        declared = getattr(port.Runner, method, None)
        assert declared is not None, f"FR-002: the Runner interface must declare {method}"
        assert list(inspect.signature(declared).parameters) == ["self", *parameters], (
            f"FR-002: Runner.{method} must take {parameters}"
        )

    absent = [
        name
        for method in OBSERVATION_PARAMETERS
        for name in (method, f"{method}_count", f"{method}_returns", f"raise_on_{method}")
        if not hasattr(FakeRunner, name)
    ]
    assert absent == [], f"FR-002: FakeRunner must offer {absent}"

    # Each method returns what it was told to, independently of the other three.
    log = tmp_path / "observe.jsonl"
    runner = FakeRunner(log)
    scripted = {
        "poll": poll_value,
        "cancel": object(),
        "collect": outputs_value,
        "release": object(),
    }
    for method, value in scripted.items():
        assert getattr(runner, f"{method}_count")("order-a") == 0
        getattr(runner, f"{method}_returns")(value)
    for method, value in scripted.items():
        assert _call(runner, method, "order-a") is value, (
            f"FR-002: {method} must return the value given to {method}_returns"
        )
    _call(runner, "poll", "order-a")
    _call(runner, "release", "order-b")

    # One durable line per call, in call order; counts are per order and per method.
    assert [(r.get("order_id"), r.get("method")) for r in _records(log)] == [
        ("order-a", "poll"),
        ("order-a", "cancel"),
        ("order-a", "collect"),
        ("order-a", "release"),
        ("order-a", "poll"),
        ("order-b", "release"),
    ], "FR-002: every poll, cancel, collect and release call must be logged"
    fresh = FakeRunner(log)
    expected_counts = {
        "order-a": {"poll": 2, "cancel": 1, "collect": 1, "release": 1},
        "order-b": {"poll": 0, "cancel": 0, "collect": 0, "release": 1},
    }
    for order_id, counts in expected_counts.items():
        for method, count in counts.items():
            assert getattr(fresh, f"{method}_count")(order_id) == count, (
                f"FR-002: {method}_count({order_id!r}) must be {count}, read from the log"
            )

    # Each method raises what it was told to, is still logged, and leaves the others alone.
    for failing in OBSERVATION_PARAMETERS:
        raising = FakeRunner(tmp_path / f"raise-{failing}.jsonl")
        error = _CustomError(f"MARKER-{failing}")
        getattr(raising, f"raise_on_{failing}")(error)
        with pytest.raises(_CustomError) as caught:
            _call(raising, failing, "order-r")
        assert caught.value is error, f"FR-002: {failing} must raise the given exception"
        assert getattr(raising, f"{failing}_count")("order-r") == 1, (
            f"FR-002: a {failing} call that raises must still be logged"
        )
        for other in OBSERVATION_PARAMETERS:
            if other != failing:
                _call(raising, other, "order-r")


def test_save_transcripts_scripted_and_counted(tmp_path):
    from software_factory.runners._proc import RunnerError

    # FR-013: save_transcripts is a required Runner method taking these parameters.
    declared = getattr(port.Runner, "save_transcripts", None)
    assert declared is not None, "FR-013: the Runner interface must declare save_transcripts"
    assert list(inspect.signature(declared).parameters) == [
        "self", "order_id", "handle", "launch_description",
    ], "FR-013: Runner.save_transcripts must take order_id, handle, launch_description"
    missing_types = [n for n in ("Saved", "SavedFile") if not hasattr(port, n)]
    assert missing_types == [], f"FR-013: software_factory.runner must export {missing_types}"

    saved_file = port.SavedFile(rel_path="transcripts/main.jsonl", sha256="ab" * 32, bytes=12)
    assert (saved_file.rel_path, saved_file.sha256, saved_file.bytes) == (
        "transcripts/main.jsonl", "ab" * 32, 12,
    )
    scripted = port.Saved((saved_file,), ("TRANSCRIPT_UNSAFE",))
    assert (scripted.files, scripted.problems) == ((saved_file,), ("TRANSCRIPT_UNSAFE",))

    log = tmp_path / "save.jsonl"
    runner = FakeRunner(log)
    description = {"cmd": "x"}

    # Default: nothing scripted means a session with no transcript.
    assert runner.save_transcripts("order-s", "h", description) == port.Saved(
        (), ("TRANSCRIPT_ABSENT",)
    ), "FR-015/FR-013: the unscripted fake reports Saved((), ('TRANSCRIPT_ABSENT',))"

    # Scripted result is returned as given.
    runner.save_transcripts_returns(scripted)
    assert runner.save_transcripts("order-s", "h", description) == scripted

    # Scripted failure raises RunnerError, and the attempt is still counted.
    runner.raise_on_save_transcripts(RunnerError())
    with pytest.raises(RunnerError):
        runner.save_transcripts("order-s", "h", description)
    assert runner.save_transcripts_count("order-s") == 3
    assert runner.save_transcripts_count("order-other") == 0

    # Shared call log: counted beside cancel and release, in call order, durable across instances.
    runner.cancel("order-t", "h")
    runner.save_transcripts("order-t", "h", description)
    runner.release("order-t", "h", description)
    assert [r["method"] for r in _records(log) if r["order_id"] == "order-t"] == [
        "cancel", "save_transcripts", "release",
    ]
    again = FakeRunner(log)
    assert (
        again.cancel_count("order-t"),
        again.save_transcripts_count("order-t"),
        again.release_count("order-t"),
    ) == (1, 1, 1)
