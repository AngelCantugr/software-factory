"""FR-013: the real-CLI acceptance test exists but is excluded from default collection."""

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACCEPTANCE = ROOT / "acceptance" / "test_claude_local_real.py"


def test_acceptance_test_exists_and_is_excluded_from_default_collection():
    assert ACCEPTANCE.is_file(), (
        "FR-013: acceptance/test_claude_local_real.py must exist (the real-CLI acceptance test)"
    )

    # Parsed, never imported: importing could touch the paid real CLI.
    tree = ast.parse(ACCEPTANCE.read_text(encoding="utf-8"))
    top_level_functions = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert "test_real_claude_local_launch" in top_level_functions, (
        "FR-013: acceptance/test_claude_local_real.py must define a top-level "
        f"test_real_claude_local_launch; found functions: {top_level_functions}"
    )

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    testpaths = config["tool"]["pytest"]["ini_options"]["testpaths"]
    assert testpaths == ["tests"], (
        f'FR-013: [tool.pytest.ini_options] testpaths must stay ["tests"] so acceptance/ '
        f"is excluded, not skipped; got {testpaths!r}"
    )

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, (
        f"FR-013: default collection must succeed; rc={result.returncode}\n"
        f"{result.stdout}\n{result.stderr}"
    )
    collected = [line for line in result.stdout.splitlines() if "::" in line]
    assert collected, (
        "FR-013: default collection must list the tests/ node ids (control)"
    )
    leaked = [line for line in collected if line.startswith("acceptance/")]
    assert leaked == [], (
        f"FR-013: default collection must list nothing under acceptance/ (excluded, not "
        f"skipped); found: {leaked}"
    )


def test_observe_acceptance_exists_and_is_excluded():
    """005 FR-018: the observation acceptance run exists and the default suite never collects it."""
    observe = ROOT / "acceptance" / "test_claude_local_observe_real.py"
    assert observe.is_file(), (
        "FR-018: acceptance/test_claude_local_observe_real.py must exist (the real-CLI "
        "run of the finished, cancelled and timed-out orders)"
    )

    # Parsed, never imported: importing could touch the paid real CLI.
    tree = ast.parse(observe.read_text(encoding="utf-8"))
    top_level_functions = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert "test_real_observe_cancel_timeout" in top_level_functions, (
        "FR-018: acceptance/test_claude_local_observe_real.py must define a top-level "
        f"test_real_observe_cancel_timeout; found functions: {top_level_functions}"
    )

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, (
        f"FR-018: default collection must succeed; rc={result.returncode}\n"
        f"{result.stdout}\n{result.stderr}"
    )
    collected = [line for line in result.stdout.splitlines() if "::" in line]
    assert collected, "FR-018: default collection must list the tests/ node ids"
    leaked = [
        line
        for line in collected
        if line.startswith("acceptance/")
        or line.endswith("::test_real_observe_cancel_timeout")
    ]
    assert leaked == [], (
        f"FR-018: default collection must not list the paid acceptance test; found: {leaked}"
    )


def test_observe_acceptance_verifies_before_teardown():
    """006 FR-014: a finished order must be verified before the paid run can tear it down."""
    observe = ROOT / "acceptance" / "test_claude_local_observe_real.py"
    # Parsed, never imported or run: running it spends money.
    tree = ast.parse(observe.read_text(encoding="utf-8"))
    run = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "test_real_observe_cancel_timeout"
    )

    def calls(method):
        """(line, dumped order argument) of each ``<core>.<method>(actor, order)`` call."""
        return [
            (node.lineno, ast.dump(node.args[1]))
            for node in ast.walk(run)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == method
        ]

    teardowns = calls("teardown_order")
    assert teardowns, "006 FR-014: the paid run must still tear down its finished order"
    verifies = calls("verify_order")
    unverified = [
        line
        for line, order in teardowns
        if not any(v_line < line and v_order == order for v_line, v_order in verifies)
    ]
    assert unverified == [], (
        "006 FR-014: the paid run must call verify_order on the finished order before "
        f"teardown_order, which refuses an unverified running order; unverified at lines "
        f"{unverified}"
    )

    first_teardown = min(line for line, _ in teardowns)
    still_running = [
        node.lineno
        for node in ast.walk(run)
        if isinstance(node, ast.Assert)
        and node.lineno >= first_teardown
        and any(
            isinstance(part, ast.Constant) and part.value == "running"
            for part in ast.walk(node.test)
        )
    ]
    assert still_running == [], (
        "006 FR-014: a finished order that was torn down is delivered or partial, so no "
        f"assert from the teardown on may expect running; found at lines {still_running}"
    )
