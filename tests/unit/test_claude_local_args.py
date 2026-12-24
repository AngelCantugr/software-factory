"""Launch-argument validation of the claude-local runner (FR-004, FR-005, FR-007, FR-011)."""

import importlib
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from software_factory.runners._proc import RunnerError
from software_factory.runners.claude_local import ClaudeLocalRunner
from tests.integration._claude_local_helpers import (
    launch_description,
    make_repo,
    make_wrapper,
    runner_home_kwargs,
    start_calls,
)

ORDER_ID = "ord-0001"
SHA = "0123456789abcdef0123456789abcdef01234567"


def _args_module():
    return importlib.import_module("software_factory.runners.claude_local_args")


def _parse(behaviour):
    parse = getattr(_args_module(), "parse_launch_args", None)
    assert parse is not None, f"claude_local_args must define parse_launch_args ({behaviour})"
    return parse


def _description(repo, **overrides):
    args = {
        "brief": "Implement the feature described in the order.",
        "repo": repo,
        "base_sha": SHA,
        "branch": f"factory/{ORDER_ID}",
        "permission_mode": "acceptEdits",
    }
    model = overrides.pop("model", "claude-sonnet-5-5")
    args.update(overrides)
    return {"model": model, "args": args}


def _without(description, key):
    args = dict(description["args"])
    del args[key]
    return {**description, "args": args}


def test_valid_args_parse(tmp_path):
    parse = _parse("a valid sealed description parses to LaunchArgs (FR-005, FR-007)")
    repo = str(tmp_path)
    launch_args = parse(ORDER_ID, _description(repo))

    assert launch_args.model == "claude-sonnet-5-5", "model must be carried through (FR-005)"
    assert launch_args.brief == "Implement the feature described in the order.", (
        "brief must be carried through unchanged as the session prompt (FR-005)"
    )
    assert launch_args.repo == repo, "repo must be carried through (FR-005)"
    assert launch_args.base_sha == SHA, "base_sha must be carried through (FR-005)"
    assert launch_args.branch == f"factory/{ORDER_ID}", "branch must be carried through (FR-005)"
    assert launch_args.permission_mode == "acceptEdits", (
        "permission_mode must be carried through (FR-007)"
    )
    with pytest.raises(AttributeError):
        launch_args.model = "other"  # frozen: sealed values cannot drift after parsing (FR-005)


@pytest.mark.parametrize("mode", ["acceptEdits", "dontAsk", "plan"])
def test_permission_mode_allowlist_accepts(tmp_path, mode):
    parse = _parse("allowed permission modes pass (FR-007)")
    launch_args = parse(ORDER_ID, _description(str(tmp_path), permission_mode=mode))
    assert launch_args.permission_mode == mode, f"{mode!r} is an allowed permission mode (FR-007)"


@pytest.mark.parametrize(
    "mode", ["bypassPermissions", "auto", "manual", "", None, "absent"]
)
def test_permission_mode_allowlist(tmp_path, mode):
    parse = _parse("permission modes outside the allowlist are refused (FR-007)")
    description = _description(str(tmp_path))
    if mode == "absent":
        description = _without(description, "permission_mode")
    else:
        description["args"]["permission_mode"] = mode
    with pytest.raises(RunnerError):
        parse(ORDER_ID, description)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda d: d["args"].update(extra="x"), id="unknown-key"),
        pytest.param(lambda d: d.update(args=["brief"]), id="args-list"),
        pytest.param(lambda d: d.update(args="brief"), id="args-string"),
        pytest.param(lambda d: d.update(args=None), id="args-none"),
        pytest.param(lambda d: d["args"].update(brief=""), id="brief-empty"),
        pytest.param(lambda d: d["args"].update(brief=42), id="brief-int"),
        pytest.param(lambda d: d["args"].update(brief=None), id="brief-none"),
        pytest.param(lambda d: d["args"].update(brief=["x"]), id="brief-list"),
        pytest.param(lambda d: d.update(model=""), id="model-empty"),
        pytest.param(lambda d: d["args"].update(permission_mode=["plan"]), id="mode-list"),
        pytest.param(lambda d: d["args"].update(permission_mode={"plan": 1}), id="mode-dict"),
    ],
)
def test_shape_refusals(tmp_path, mutate):
    parse = _parse("malformed args shape is refused (FR-005)")
    description = _description(str(tmp_path))
    mutate(description)
    with pytest.raises(RunnerError):
        parse(ORDER_ID, description)


@pytest.mark.parametrize(
    ("model", "accepted"),
    [
        pytest.param("haiku", False, id="alias-haiku"),
        pytest.param("sonnet", False, id="alias-sonnet"),
        pytest.param("", False, id="empty"),
        pytest.param("claude", False, id="claude-only"),
        pytest.param("claude-", False, id="claude-dash-only"),
        pytest.param("claude-sonnet 5", False, id="space"),
        pytest.param("claude-sonnet-5-5", True, id="full-sonnet"),
        pytest.param("claude-haiku-5-5", True, id="full-haiku"),
        pytest.param("claude-opus-5-5", True, id="full-opus"),
    ],
)
def test_model_must_be_a_full_id(tmp_path, model, accepted):
    parse = _parse("model must be a full id claude-<name>-<version>, never an alias (FR-005)")
    description = _description(str(tmp_path), model=model)
    if accepted:
        launch_args = parse(ORDER_ID, description)
        assert launch_args.model == model, (
            f"full model id {model!r} must still parse and be carried through unchanged (FR-005)"
        )
        return
    with pytest.raises(RunnerError):
        parse(ORDER_ID, description)
        pytest.fail(
            f"model {model!r} is not a full id of the form claude-<name>-<version>; "
            "parse_launch_args must refuse it with RunnerError (FR-005; S4 rows 3 and 12)"
        )


@pytest.mark.parametrize(
    ("order_id", "overrides"),
    [
        pytest.param(ORDER_ID, {"repo": "relative/path"}, id="repo-relative"),
        pytest.param(ORDER_ID, {"repo": ""}, id="repo-empty"),
        pytest.param(ORDER_ID, {"repo": None}, id="repo-none"),
        pytest.param(ORDER_ID, {"repo": "missing"}, id="repo-missing"),
        pytest.param(ORDER_ID, {"base_sha": SHA.upper()}, id="sha-uppercase"),
        pytest.param(ORDER_ID, {"base_sha": SHA[:39]}, id="sha-39-chars"),
        pytest.param(ORDER_ID, {"base_sha": SHA + "0"}, id="sha-41-chars"),
        pytest.param(ORDER_ID, {"base_sha": "g" * 40}, id="sha-non-hex"),
        pytest.param(ORDER_ID, {"base_sha": ""}, id="sha-empty"),
        pytest.param(ORDER_ID, {"branch": "main"}, id="branch-main"),
        pytest.param(ORDER_ID, {"branch": "factory/other-order"}, id="branch-other-order"),
        pytest.param(ORDER_ID, {"branch": "factory/"}, id="branch-no-order"),
        pytest.param(ORDER_ID, {"branch": ORDER_ID}, id="branch-no-prefix"),
        # unsafe order ids: the branch matches the id, so only the id can be the reason (FR-011)
        pytest.param("..", {"branch": "factory/.."}, id="order-dotdot"),
        pytest.param("a/b", {"branch": "factory/a/b"}, id="order-slash"),
        pytest.param("", {"branch": "factory/"}, id="order-empty"),
        pytest.param("-rf", {"branch": "factory/-rf"}, id="order-leading-dash"),
        pytest.param("ord\x00x", {"branch": "factory/ord\x00x"}, id="order-nul"),
        pytest.param(".", {"branch": "factory/."}, id="order-dot"),
    ],
)
def test_repo_sha_branch_and_order_id_refused(tmp_path, order_id, overrides):
    parse = _parse("bad repo, base_sha, branch or order_id is refused (FR-004, FR-011)")
    description = _description(str(tmp_path))
    if overrides.get("repo") == "missing":
        description = _without(description, "repo")
    else:
        description["args"].update(overrides)
    with pytest.raises(RunnerError):
        parse(order_id, description)


POLLUTED_ENVIRONMENT = {
    "ANTHROPIC_API_KEY": "sk-ant-secret",
    "ANTHROPIC_MODEL": "other-model",
    "LOGNAME": "operator",
    "SHELL": "/bin/zsh",
    "TMPDIR": "/var/tmp/operator",
    "AWS_SECRET_ACCESS_KEY": "aws-secret",
    "PATH": "/usr/local/bin:/usr/bin",
    "HOME": "/home/operator",
    "USER": "operator",
}


def test_build_env_keeps_only_the_allowlist():
    module = _args_module()
    build_env = getattr(module, "build_env", None)
    assert build_env is not None, (
        "claude_local_args must define build_env(environ) returning only the allowlisted "
        "variables (FR-006)"
    )
    allowlist = getattr(module, "ENV_ALLOWLIST", None)
    assert allowlist == ("PATH", "HOME", "USER"), (
        "ENV_ALLOWLIST must be exactly ('PATH', 'HOME', 'USER'); LOGNAME and every other "
        f"variable stay out (FR-006; S4 row 34), got {allowlist!r}"
    )

    environment = dict(POLLUTED_ENVIRONMENT)
    result = build_env(environment)

    assert result == {
        "PATH": "/usr/local/bin:/usr/bin",
        "HOME": "/home/operator",
        "USER": "operator",
    }, f"build_env must keep exactly PATH, HOME and USER with their values, got {result!r} (FR-006)"
    assert environment == POLLUTED_ENVIRONMENT, (
        "build_env must not mutate the process environment it is given (FR-006)"
    )
    assert build_env({"PATH": "/bin"}) == {"PATH": "/bin"}, (
        "an allowlisted variable that is unset stays absent rather than being invented (FR-006)"
    )


def test_env_allowlist_has_a_single_definition():
    from pathlib import Path

    import software_factory

    source_root = Path(software_factory.__file__).parent
    definitions = [
        str(path.relative_to(source_root))
        for path in source_root.rglob("*.py")
        if any(
            line.split("#")[0].replace(" ", "").startswith("ENV_ALLOWLIST=")
            or line.split("#")[0].replace(" ", "").startswith("ENV_ALLOWLIST:")
            for line in path.read_text().splitlines()
        )
    ]
    assert definitions == ["runners/claude_local_args.py"], (
        "ENV_ALLOWLIST must be defined in exactly one place, claude_local_args.py (FR-006), "
        f"found {definitions!r}"
    )


def test_brief_is_capped_at_100_kib_of_encoded_bytes(tmp_path):
    parse = _parse("briefs over 100 KiB are refused before any checkout (research R4b)")
    limit = 100 * 1024
    ok = parse(ORDER_ID, _description(str(tmp_path), brief="a" * limit))
    assert len(ok.brief) == limit, "a brief of exactly 100 KiB is accepted"
    for brief in ("a" * (limit + 1), "a" * 131_072, "é" * (limit // 2 + 1)):
        with pytest.raises(RunnerError):
            parse(ORDER_ID, _description(str(tmp_path), brief=brief))


def _read_denied(rules, target):
    """Whether an absolute-path ``Read(//...)`` rule covers ``target`` or a directory above it.

    Only ``//`` rules count: ``~`` in a session's settings means the runner home, not the operator's.
    """
    for rule in rules:
        if not (rule.startswith("Read(//") and rule.endswith(")")):
            continue
        pattern = rule[len("Read(/") : -1]
        parts = re.split(r"(/\*\*$|\*\*|\*)", pattern)
        globs = {"/**": "/.*", "**": ".*", "*": "[^/]*"}
        regex = "".join(globs.get(part, re.escape(part)) for part in parts)
        if any(re.fullmatch(regex, str(path)) for path in (target, *target.parents)):
            return True
    return False


def test_session_denies_shell_and_credential_reads(tmp_path, monkeypatch):
    operator, data = tmp_path / "operator", tmp_path / "data"
    operator.mkdir()
    data.mkdir()
    monkeypatch.setenv("SF_HOME", str(data))
    monkeypatch.setenv("HOME", str(operator))
    monkeypatch.setattr(
        "pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(operator), pw_name="sfuser")
    )
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    homes = runner_home_kwargs(tmp_path)  # a runner home outside the data directory
    runner = ClaudeLocalRunner(
        root=data / "runners",
        claude=str(wrapper),
        env={"PATH": os.environ["PATH"], "HOME": str(operator), "USER": "sfuser"},
        **homes,
    )

    runner.launch(ORDER_ID, launch_description(repo, sha))

    (argv,) = [call["argv"] for call in start_calls(log)]
    permissions = json.loads(Path(argv[argv.index("--settings") + 1]).read_bytes())["permissions"]
    deny, allow = permissions["deny"], permissions.get("allow", [])

    assert "Bash" in deny, f"the session must be given no shell tool (FR-013), deny rules are {deny}"
    assert not [rule for rule in allow if rule.startswith("Bash")], (
        f"no shell command may be allowed (FR-013), got {allow}"
    )
    assert argv[argv.index("--setting-sources") + 1] == "", (
        "the session must load no settings from the repository (FR-013)"
    )
    # 007 FR-010's list, the Claude sign-in file and the login keychain.
    credentials = [
        ".ssh/id_ed25519", ".config/gh/hosts.yml", ".git-credentials", ".netrc", ".aws/credentials",
        ".config/gcloud/credentials.db", ".azure/msal_token_cache.json", ".kube/config",
        ".docker/config.json", ".npmrc", ".pypirc", ".claude/.credentials.json",
        "Library/Keychains/login.keychain-db",
    ]
    targets = [
        *(operator / name for name in credentials),
        data / "factory.db",
        data / "config.json",
        data / "factory.db-wal",
        data / "factory.db.v3.bak",
        data / "verify" / "ord-0002" / "work" / "secret.txt",
        data / "artefacts" / "transcript.jsonl",
        homes["runner_home"] / ".claude" / ".credentials.json",
    ]
    readable = [str(target) for target in targets if not _read_denied(deny, target)]
    assert not readable, (
        "every credential location, the data directory and the runner home must be denied to Read "
        f"by absolute path (FR-013); not denied: {readable}"
    )
    # A guard, not a 009 FR-013 denial: the session edits files inside its checkout (007 FR-011).
    own_file = data / "runners" / ORDER_ID / "work" / "README.md"
    assert not _read_denied(deny, own_file), (
        f"the denials must leave the session its own checkout (007 FR-011), but {own_file} is denied"
    )


def test_brief_with_an_embedded_nul_is_refused(tmp_path):
    parse = _parse("a NUL cannot be an argv element, so it is refused before any checkout")
    with pytest.raises(RunnerError):
        parse(ORDER_ID, _description(str(tmp_path), brief="hello\0world"))
