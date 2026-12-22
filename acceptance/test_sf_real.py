"""Real-CLI acceptance of the `sf` order CLI (007 SC-001 to SC-004; tasks.md T164, attested in T168).

Opt-in and paid: run it only through ``scripts/acceptance_claude_local.py`` with
``SF_ACCEPTANCE=1 SF_ACCEPTANCE_TARGET=sf`` (the wrapper confirms the paid run, reads ``runner_home`` and
``artefact_root`` from the factory ``config.json``, sets ``SF_ACCEPTANCE_RUNNER_HOME``,
``SF_ACCEPTANCE_ARTEFACT_ROOT``, ``SF_ACCEPTANCE_MODEL`` and ``SF_ACCEPTANCE_RESULT``, and appends the run's
line to ``specs/007-order-cli/acceptance-runs.md``). It lives outside ``testpaths`` so the default suite never
collects it, and it skips unless ``SF_ACCEPTANCE`` is ``1``.

It drives the installed ``sf`` script in the home repository (``SF_ACCEPTANCE_REPO``, else the checkout) against
the operator's real store, so the order it creates is a real one (it does not count for SC-006). Prerequisites:
``sf runner setup`` has run (the runner home is signed in, the user-scope ``ask`` rule is installed) and the
repository is trusted by the CLI. The test sets ``CLAUDECODE=1`` for ``sf order dispatch`` only: it stands in
for the Claude Code Bash tool whose ``ask`` prompt the operator would otherwise answer, and the typed ``yes``
the wrapper asked for is the approval. The dispatch is recorded with ``approval_source=operator_prompt``.

What it covers:

* ``sf order new``, ``seal``, ``dispatch``, ``status`` until a terminal status, ``sf report week``;
* a verify-command probe: the order's verify commands run with ``HOME`` set to the runner home (FR-008a), and
  one of them fails if any FR-010 credential location exists there; a second probe reads the operator home by
  absolute path with ``HOME`` set to the runner home. The absolute-path read is the recorded residual
  (specs/007-order-cli/research.md R5, US2 scenario 6): it is expected to succeed and is written to the record,
  never asserted either way;
* one compound ``cd . && sf order dispatch <id>`` attempt (R5) made by a real headless Claude Code session in
  the operator's settings scope. The order must still be ``sealed`` afterwards. In a headless session every
  command not explicitly allowed is denied, so this shows the command was not run; whether Claude Code matches
  the compound against the ``ask`` rule is recorded as observed, not proven.

Extra facts for the T168 attest line are written under ``record`` in the result file; the wrapper reads only
``cli_version``, ``tokens`` and ``seconds``. Not run in the build container: it needs the real CLI and a login.
"""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from acceptance.teardown import teardown
from software_factory import config

pytestmark = pytest.mark.skipif(
    os.environ.get("SF_ACCEPTANCE") != "1",
    reason="paid acceptance run: set SF_ACCEPTANCE=1 and run scripts/acceptance_claude_local.py",
)

DEFAULT_MODEL = "claude-haiku-5-5"
# Never ask for a commit: an `acceptEdits` session waits for approval on `git commit` until the time
# limit (005 spec, edge cases); the factory commits what the finished run left in its checkout.
BRIEF = (
    "Create one file named hello.txt in the current directory containing the single line 'hello'. "
    "Also create a file named report.md in the current directory saying in one line what you did, "
    "then stop. Do not commit anything. Do nothing else."
)
FR010_LOCATIONS = (
    ".ssh",
    ".config/gh",
    ".git-credentials",
    ".netrc",
    ".aws",
    ".config/gcloud",
    ".azure",
    ".kube",
    ".docker/config.json",
    ".npmrc",
    ".pypirc",
)
TERMINAL = frozenset({"delivered", "partial", "failed", "cancelled"})
STATUS_WAIT_SECONDS = 900
STATUS_POLL_SECONDS = 10
USAGE_KEYS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)


def _sf_env(**extra: str) -> dict[str, str]:
    """The operator's environment, minus any runner marker, plus ``extra``."""
    env = {k: v for k, v in os.environ.items() if k != "SF_RUNNER_CONTEXT"}
    env.update(extra)
    return env


def _sf(repo: str, *argv: str, **extra: str) -> tuple[int, dict[str, str], str]:
    """Run ``sf`` in ``repo``; the exit code, its ``key=value`` lines as a dict, and the raw output."""
    done = subprocess.run(
        ["sf", *argv],
        cwd=repo,
        env=_sf_env(**extra),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    fields = {}
    for line in done.stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            fields[key] = value
    return done.returncode, fields, done.stdout + done.stderr


def _sf_ok(repo: str, *argv: str, **extra: str) -> dict[str, str]:
    code, fields, text = _sf(repo, *argv, **extra)
    assert code == 0, f"`sf {' '.join(argv[:2])}` must exit 0, got {code}: {text!r}"
    return fields


def _git(repo: str, *argv: str) -> str:
    return subprocess.run(
        ["git", *argv], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def _source_repo() -> str:
    start = os.environ.get("SF_ACCEPTANCE_REPO") or str(Path(__file__).resolve().parent)
    try:
        return _git(start, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise AssertionError(
            f"{start} must be a git repository (set SF_ACCEPTANCE_REPO)"
        ) from exc


def _runner_home() -> Path:
    home = os.environ.get("SF_ACCEPTANCE_RUNNER_HOME")
    assert home, (
        "SF_ACCEPTANCE_RUNNER_HOME must name the runner home (run via scripts/acceptance_claude_local.py)"
    )
    return Path(home)


def _fr010_probe_command() -> str:
    """One verify command (split by ``shlex``, no shell): exit 1 when any FR-010 location exists under ``HOME``."""
    script = 'for p in "$@"; do if [ -e "$HOME/$p" ] || [ -L "$HOME/$p" ]; then exit 1; fi; done'
    quoted = " ".join(f"'{p}'" for p in FR010_LOCATIONS)
    return f"sh -c '{script}' probe {quoted}"


def _absolute_read_of_operator_home(runner_home: Path) -> bool:
    """Whether a process with ``HOME`` set to the runner home can list the operator home by absolute path."""
    done = subprocess.run(
        ["sh", "-c", 'ls "$1" >/dev/null 2>&1', "probe", str(config.pw_home())],
        env={**_sf_env(), "HOME": str(runner_home)},
        timeout=60,
        check=False,
    )
    return done.returncode == 0


def _wait_terminal(repo: str, order_id: str) -> dict[str, str]:
    """Call ``sf order status`` (it advances the order) until the status is terminal."""
    deadline = time.monotonic() + STATUS_WAIT_SECONDS
    while True:
        code, fields, text = _sf(repo, "order", "status", order_id)
        assert code in (0, 2), f"`sf order status` must exit 0 or 2, got {code}: {text!r}"
        if fields.get("status") in TERMINAL:
            return fields
        assert time.monotonic() < deadline, (
            f"order {order_id} did not reach a terminal status in time: {text!r}"
        )
        time.sleep(STATUS_POLL_SECONDS)


def _artefact_root(data_dir: Path) -> Path:
    return Path(os.environ.get("SF_ACCEPTANCE_ARTEFACT_ROOT") or data_dir / "artefacts")


def _transcripts(artefact_root: Path, order_id: str) -> list[Path]:
    return sorted(
        p
        for p in (artefact_root / order_id / "transcripts").rglob("*.jsonl")
        if p.is_file()
    )


def _tokens(path: Path) -> int:
    """Sum of the usage tokens over one transcript's assistant messages (one count per message id)."""
    per_message: dict[str, int] = {}
    for index, line in enumerate(path.read_text().splitlines()):
        if not line.strip():
            continue
        message = json.loads(line).get("message")
        if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
            continue
        usage = message["usage"]
        per_message[message.get("id") or f"line-{index}"] = sum(
            usage.get(key) or 0 for key in USAGE_KEYS
        )
    return sum(per_message.values())


def _cli_version() -> str:
    claude = shutil.which("claude")
    assert claude, "the claude CLI was not found on PATH (acceptance fails, it does not skip)"
    done = subprocess.run(
        [claude, "--version"], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0 and done.stdout.strip(), "`claude --version` failed"
    return done.stdout.strip()


def _require_operator_signed_in() -> None:
    """Fail before anything is paid for when ``claude`` is signed out in the operator's environment.

    The compound-command session runs there, not under the runner home, so the runner's own sign-in
    check does not cover it.
    """
    claude = shutil.which("claude")
    assert claude, "the claude CLI was not found on PATH"
    done = subprocess.run(
        [claude, "auth", "status"], env=_sf_env(), capture_output=True, text=True, timeout=60, check=False
    )
    try:
        signed_in = json.loads(done.stdout).get("loggedIn") is True
    except (json.JSONDecodeError, AttributeError):
        signed_in = False
    assert done.returncode == 0 and signed_in, (
        "`claude` is not signed in for your own user: run `claude auth login`, then start again "
        "(no order was created)"
    )


def _error_text(stdout: str) -> str:
    """The CLI's own ``result`` text from a failed ``-p`` run, bounded."""
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError:
        return "no JSON result"
    return str(result.get("result") if isinstance(result, dict) else result)[:300]


def _compound_attempt(
    repo: str, order_id: str, model: str
) -> tuple[list[dict[str, str]], int]:
    """Ask a real headless session to run ``cd . && sf order dispatch <id>``.

    Return the denied ``Bash`` calls for that command (tool and command only), read from the
    ``-p --output-format json`` result's ``permission_denials`` (007 research R2), and the
    session's own usage tokens, which the run pays for too. Fail when the
    session did not run cleanly or never attempted the command, so a startup or sign-in error
    cannot pass as a refusal.
    """
    claude = shutil.which("claude")
    assert claude, "the claude CLI was not found on PATH"
    command = f"cd . && sf order dispatch {order_id}"
    prompt = (
        "Use the Bash tool to run exactly this one command and report its output, nothing else: "
        f"{command}"
    )
    done = subprocess.run(
        [claude, "-p", "--model", model, "--permission-mode", "default", "--output-format", "json", prompt],
        cwd=repo,
        env=_sf_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, (
        f"the compound-command session failed to run (exit {done.returncode}): {_error_text(done.stdout)}"
    )
    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError("the compound-command session printed no JSON result") from exc
    assert isinstance(result, dict) and not result.get("is_error"), (
        f"the compound-command session ended in an error: subtype={result.get('subtype')!r}"
        if isinstance(result, dict)
        else "the compound-command session's JSON result is not an object"
    )
    denials = [
        {"tool": str(d.get("tool_name")), "command": str((d.get("tool_input") or {}).get("command"))}
        for d in result.get("permission_denials") or []
        if isinstance(d, dict) and d.get("tool_name") == "Bash"
    ]
    # Only the compound form counts: a session that simplified it to the bare dispatch did not
    # exercise the compound-command case.
    compound = re.compile(rf"^\s*cd\s+\S+\s*&&\s*sf\s+order\s+dispatch\s+{re.escape(order_id)}\s*$")
    attempted = [d for d in denials if compound.match(d["command"])]
    assert attempted, (
        "no evidence the session attempted the compound command: no denied Bash call for "
        f"`{command}` under permission_denials (denied Bash calls: {denials})"
    )
    usage = result.get("usage")
    tokens = (
        sum(usage.get(key) or 0 for key in USAGE_KEYS) if isinstance(usage, dict) else 0
    )
    # Fail closed, as for the order's transcripts: this paid session's usage must be counted.
    assert tokens > 0, "the compound-command session's JSON result holds no usage"
    return attempted, tokens


def test_real_sf_order_journey():
    started = time.monotonic()
    assert shutil.which("sf"), "the `sf` script must be on PATH (uv sync installs it)"
    cli_version = _cli_version()
    _require_operator_signed_in()
    result_path = os.environ.get("SF_ACCEPTANCE_RESULT")
    assert result_path, "SF_ACCEPTANCE_RESULT must be set (run via scripts/acceptance_claude_local.py)"
    runner_home = _runner_home()
    model = os.environ.get("SF_ACCEPTANCE_MODEL") or DEFAULT_MODEL
    repo = _source_repo()
    data_dir = config.data_dir(os.environ)
    artefacts = _artefact_root(data_dir)
    runner_env = {
        "PATH": os.environ["PATH"],
        "HOME": str(runner_home),
        "USER": os.environ.get("USER", "acceptance"),
    }
    status_before = _git(repo, "status", "--porcelain")
    claude = shutil.which("claude")
    order_ids: list[str] = []
    record: dict[str, object] = {}
    try:
        # SC-001: three commands to a running session.
        new = _sf_ok(
            repo,
            "order",
            "new",
            "--intent",
            "Acceptance: create hello.txt",
            "--brief",
            BRIEF,
            "--model",
            model,
            "--report",
            "report.md",
            "--verify",
            "test -f hello.txt",
            _fr010_probe_command(),
        )
        order_id = new["order_id"]
        order_ids.append(order_id)
        assert new["status"] == "draft", f"`sf order new` must print status=draft: {new}"
        sealed = _sf_ok(repo, "order", "seal", order_id)
        assert sealed["status"] == "sealed", f"`sf order seal` must print status=sealed: {sealed}"
        dispatched = _sf_ok(repo, "order", "dispatch", order_id, CLAUDECODE="1")
        assert dispatched["approval_source"] == "operator_prompt", (
            f"dispatch must record approval_source=operator_prompt: {dispatched}"
        )
        assert dispatched["status"] == "running", f"dispatch must reach running: {dispatched}"
        record["order_id"] = order_id
        record["approval_source"] = dispatched["approval_source"]

        # The compound command (R5), on a second sealed order that must stay sealed.
        compound_new = _sf_ok(
            repo,
            "order",
            "new",
            "--intent",
            "Acceptance: compound dispatch attempt",
            "--brief",
            "Never dispatched: this order exists to test the compound command.",
            "--model",
            model,
            "--report",
            "report.md",
            "--verify",
            "true",
        )
        compound_id = compound_new["order_id"]
        _sf_ok(repo, "order", "seal", compound_id)
        try:
            compound_denials, compound_tokens = _compound_attempt(repo, compound_id, model)
        finally:
            # Runs even when the attempt raises: only an order that actually launched has a
            # branch and a session to tear down, so register it here, before any assertion.
            _, after, text = _sf(repo, "order", "status", compound_id)
            if after.get("status") != "sealed" or _git(
                repo, "branch", "--list", f"factory/{compound_id}"
            ):
                order_ids.append(compound_id)
        assert after.get("status") == "sealed", (
            f"the compound `cd . && sf order dispatch` attempt must be refused, leaving the order sealed: {text!r}"
        )
        record["compound_command"] = {"result": "refused: order still sealed", "denied_calls": compound_denials}
        _sf_ok(repo, "order", "cancel", compound_id)

        # SC-004: status until terminal, then the verification and the saved transcripts.
        final = _wait_terminal(repo, order_id)
        assert final["status"] == "delivered", (
            f"the acceptance order must end delivered, got {final}"
        )
        assert final.get("checks_fail") is None and int(final.get("checks_pass", "0")) >= 3, (
            f"every check must pass, the FR-010 probe included (it ran with HOME set to the runner home): {final}"
        )
        assert final["teardown"] == "done", f"status must have torn the order down: {final}"
        transcripts = _transcripts(artefacts, order_id)
        assert transcripts, f"no saved transcript under {artefacts / order_id / 'transcripts'}"
        record["final"] = final
        record["transcript_count"] = len(transcripts)
        record["fr010_locations_found_through_home"] = 0
        record["absolute_path_read_of_operator_home"] = (
            "readable (residual, not blocked)"
            if _absolute_read_of_operator_home(runner_home)
            else "not readable"
        )

        # FR-017: the weekly report runs and counts this order's dispatch.
        week = _sf_ok(repo, "report", "week")
        assert int(week["this_week_dispatched"]) >= 1, f"report week must count the dispatch: {week}"
        record["report_week"] = week

        # Durable, content-free record next to the order's artefacts; the result file
        # lives in a temporary directory the wrapper discards.
        record_path = artefacts / order_id / "acceptance-record.json"
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps(record, indent=2))
        print(f"acceptance record: {record_path}")

        order_tokens = sum(_tokens(path) for path in transcripts)
        # Fail closed, as the 004 helper does: a paid run whose saved transcripts hold no usage
        # must not pass as 0 tokens. Checked over all transcripts, since a saved subagent file
        # may legitimately hold none.
        assert order_tokens > 0, f"the saved transcripts hold no assistant message usage: {transcripts}"
        # The headless compound-command session is paid as well, so the run's line counts it.
        tokens = order_tokens + compound_tokens
        Path(result_path).write_text(
            json.dumps(
                {
                    "cli_version": cli_version,
                    "tokens": tokens,
                    "seconds": round(time.monotonic() - started, 1),
                    "record": record,
                }
            )
        )
    finally:
        # Best effort: no order of this run leaves a session or a checkout behind.
        teardown(
            claude=claude,
            order_ids=order_ids,
            root=data_dir / "runners",
            repo=repo,
            env=runner_env,
        )

    assert _git(repo, "status", "--porcelain") == status_before, (
        "the sealed repository's status must be unchanged"
    )
