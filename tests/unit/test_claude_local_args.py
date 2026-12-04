"""Launch-argument validation of the claude-local runner (FR-004, FR-005, FR-007, FR-011)."""

import importlib

import pytest

from software_factory.runners._proc import RunnerError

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
