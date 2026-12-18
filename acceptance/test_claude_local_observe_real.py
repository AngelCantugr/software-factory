"""Real-CLI acceptance of observe, cancel and the time limit (005 US6, FR-018, SC-005; research R9).

Opt-in and paid: run it only through ``scripts/acceptance_claude_local.py``
(``task acceptance:claude-local-observe``), which sets ``SF_ACCEPTANCE_RESULT`` and
``SF_ACCEPTANCE_MODEL``. It lives outside ``testpaths`` so the default suite never collects it, and it
fails, never skips, when the ``claude`` CLI is missing or logged out.

The S7 rule of research R9 was not triggered (s7-findings.md: an unanswered prompt was still blocked
after 6 minutes), so the timed-out order keeps the same ``sleep 600`` brief as the cancelled one.

Prerequisite: as for ``test_claude_local_real.py``, whose helpers this reuses, the sealed repository
(this checkout, or ``SF_ACCEPTANCE_REPO``) must already be trusted by the CLI.
"""

import json
import os
import secrets
import time
from pathlib import Path

from acceptance.teardown import teardown
from acceptance.test_claude_local_real import (
    DEFAULT_MODEL,
    SESSION_WAIT_SECONDS,
    USAGE_KEYS,
    _claude,
    _fields,
    _git,
    _listed,
    _acceptance_runner_paths,
    _source_repo,
)
from software_factory.core import OrderCore
from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner
from software_factory.verifiers.local_git import LocalGitVerifier

WRITE_BRIEF = (
    "Create one file named hello.txt in the current directory containing the single line "
    "'hello', then stop. Do not commit anything. Do nothing else."
)
LONG_BRIEF = "Run the shell command `sleep 600` and wait for it to end, then stop. Do nothing else."
TIME_LIMIT_SECONDS = 5


def _tokens_so_far(claude: str, repo: str, order_id: str) -> int:
    """Usage the order's session has recorded up to now, one count per message id.

    0 when there is none yet, which is normal for a session about to be stopped just after it
    started. A line the live session is still writing is left out.
    """
    sessions = _listed(claude, repo, f"factory/{order_id}")
    assert len(sessions) == 1, f"expected one session for {order_id}, saw {sessions}"
    projects = Path.home() / ".claude" / "projects"
    per_message: dict[str, int] = {}
    for transcript in projects.glob(f"*/{sessions[0]['sessionId']}.jsonl"):
        for index, line in enumerate(
            transcript.read_text(errors="replace").splitlines()
        ):
            try:
                message = json.loads(line).get("message")
            except ValueError:
                continue
            if isinstance(message, dict) and isinstance(message.get("usage"), dict):
                per_message[message.get("id") or f"line-{index}"] = sum(
                    message["usage"].get(key) or 0 for key in USAGE_KEYS
                )
    return sum(per_message.values())


def _event_types(core: OrderCore, order_id: str) -> list[str]:
    return [event["type"] for event in core.get_events("operator", order_id)]


def _observe_until_finished(core: OrderCore, order_id: str) -> None:
    deadline = time.monotonic() + SESSION_WAIT_SECONDS
    while True:
        seen = core.observe_order("core", order_id)
        assert seen["status"] == "running", f"order 1 must stay running, saw {seen}"
        if "run_finished" in _event_types(core, order_id):
            return
        assert time.monotonic() < deadline, (
            f"order 1 did not finish in time, last {seen}"
        )
        time.sleep(5)


def test_real_observe_cancel_timeout(tmp_path):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", str(Path.home())),
        "USER": os.environ.get("USER", "acceptance"),
    }
    claude, cli_version = _claude(env)
    model = os.environ.get("SF_ACCEPTANCE_MODEL", DEFAULT_MODEL)
    result_path = os.environ.get("SF_ACCEPTANCE_RESULT")
    assert result_path, (
        "SF_ACCEPTANCE_RESULT must name the usage file (run via the wrapper)"
    )
    started = time.monotonic()

    runner_paths = _acceptance_runner_paths(tmp_path)
    repo, sha = _source_repo()
    runner_root = tmp_path / "runner-root"
    next_ids: list[str] = []
    runner = ClaudeLocalRunner(
        root=runner_root, claude=claude, env=env, **runner_paths
    )
    core = OrderCore(
        tmp_path / "store",
        {RUNNER_ID: runner},
        ids=lambda: next_ids.pop(0),
        verifier=LocalGitVerifier(
            tmp_path / "verify-root", runner_home=runner_paths["runner_home"]
        ),
    )
    order_ids: list[str] = []

    def dispatch(brief: str, **limit: int) -> str:
        suffix = secrets.token_hex(8)
        order_id = f"ord_{suffix}"
        next_ids.append(suffix)
        fields = _fields(repo, sha, order_id, model)
        fields["intent"] = "Acceptance: observe, cancel and time limit"
        fields["brief"] = brief
        fields["launch_description"]["args"]["brief"] = brief
        fields["launch_description"].update(limit)
        assert core.create_order("model", fields) == order_id
        request_hash = core.seal_order("operator", order_id)
        # Before the launch, so that a failed one is torn down too.
        order_ids.append(order_id)
        status = core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
        assert status == "running", f"dispatch must end running, got {status!r}"
        return order_id

    try:
        # Order 1: observed to finished and verified; its uncommitted file is committed and
        # survives teardown.
        finished = dispatch(WRITE_BRIEF)
        _observe_until_finished(core, finished)
        branch = f"factory/{finished}"
        assert core.get_outputs("operator", finished)["branch"] == branch
        tip = _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}")
        assert int(_git(repo, "rev-list", "--count", f"{sha}..{tip}")) >= 1, (
            f"{branch} must hold at least 1 commit past the base"
        )
        tokens = _tokens_so_far(claude, repo, finished)
        assert tokens > 0, "the finished session's token usage could not be read"
        # Teardown refuses a running order. Which verdict it gets is not what this run is about.
        verdict = core.verify_order("operator", finished)["status"]
        assert verdict in ("delivered", "partial"), f"unexpected verdict {verdict!r}"
        assert core.teardown_order("operator", finished) == verdict
        assert "released" in _event_types(core, finished)
        assert _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}") == tip, (
            "teardown must leave the branch at the same commit"
        )
        assert _git(repo, "ls-tree", "--name-only", tip, "hello.txt") == "hello.txt", (
            "the surviving commit must hold the file the run was told to write"
        )

        # Order 2: cancelled straight after dispatch.
        cancelled = dispatch(LONG_BRIEF)
        tokens += _tokens_so_far(claude, repo, cancelled)
        assert core.cancel_order("operator", cancelled) == "cancelled"
        assert "released" in _event_types(core, cancelled)

        # Order 3: observed once its limit has passed.
        timed_out = dispatch(LONG_BRIEF, time_limit_seconds=TIME_LIMIT_SECONDS)
        time.sleep(TIME_LIMIT_SECONDS)
        tokens += _tokens_so_far(claude, repo, timed_out)
        seen = core.observe_order("core", timed_out)
        assert seen["status"] == "failed", f"order 3 must time out, saw {seen}"
        assert core.get_order("operator", timed_out)["reason"] == "RUN_TIMED_OUT"
        assert "released" in _event_types(core, timed_out)

        Path(result_path).write_text(
            json.dumps(
                {
                    "cli_version": cli_version,
                    "tokens": tokens,
                    "seconds": round(time.monotonic() - started, 1),
                }
            )
        )

        # Checked before the helper runs, which would otherwise hide what the factory left.
        worktrees = _git(repo, "worktree", "list", "--porcelain")
        for order_id in order_ids:
            assert _listed(claude, repo, f"factory/{order_id}") == [], (
                f"0 sessions must be left for {order_id}"
            )
            assert not (runner_root / order_id / "work").exists(), (
                f"0 checkouts must be left for {order_id}"
            )
            assert str((runner_root / order_id / "work").resolve()) not in worktrees, (
                f"git must not list a checkout of {order_id}"
            )
    finally:
        teardown(claude=claude, order_ids=order_ids, root=runner_root, repo=repo)
