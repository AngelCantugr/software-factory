"""User-scope Claude Code settings: the R5 conflict list, the scan and the ask-rule install (007 FR-004).

Chosen API (the GREEN tasks T118/T120/T122 implement it in ``software_factory.user_settings``):

- ``conflicts(rules) -> list[str]``: the members of ``rules`` that R5 counts as a conflicting ``allow``.
- ``scan(pw_home, repo)`` -> object with ``ask_rule_present: bool`` and ``conflicting_allow: bool``.
  User scope is ``<pw_home>/.claude/settings.json``; repo scopes are ``<repo>/.claude/settings.json`` and
  ``<repo>/.claude/settings.local.json``.
- ``install_ask_rule(pw_home) -> bool``: True when the file changed. Refusals raise ``FactoryError`` whose
  ``code.value`` is the fixed code.
- Seam for "changed between read and rename": ``user_settings._after_read(path)``, a module-level hook
  called once after the first read and before the re-read that guards the rename (no-op by default).

The expected values below come from research.md R5, not from the code under test.
"""

import json
import os
import stat

import pytest

from software_factory.errors import FactoryError

ASK = "Bash(sf order dispatch:*)"

# research.md R5 "What counts as a conflict": the exact-match family and the wrapper rules.
R5_CONFLICTS = [
    "Bash",
    "Bash(*)",
    "Bash(sf:*)",
    "Bash(sf order:*)",
    "Bash(sf order dispatch:*)",
    "Bash(uv:*)",
    "Bash(uv run:*)",
    "Bash(uvx:*)",
    "Bash(env:*)",
    "Bash(bash:*)",
    "Bash(sh:*)",
    "Bash(zsh:*)",
    "Bash(python:*)",
    "Bash(python3:*)",
    "Bash(xargs:*)",
    "Bash(exec:*)",
    "Bash(nohup:*)",
    "Bash(timeout:*)",
    "Bash(command:*)",
]
NOT_CONFLICTS = ["Bash(ls:*)", "Bash(git status:*)"]


def _module():
    from software_factory import user_settings

    return user_settings


def _settings_path(pw_home):
    return pw_home / ".claude" / "settings.json"


def _write_settings(pw_home, data, mode=None):
    path = _settings_path(pw_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    if mode is not None:
        path.chmod(mode)
    return path


@pytest.mark.parametrize(
    ("rule", "conflicting"),
    [(r, True) for r in R5_CONFLICTS] + [(r, False) for r in NOT_CONFLICTS],
)
def test_conflict_list(rule, conflicting):
    # FR-004 / R5 (plan-sourced): every listed rule is a conflicting allow, alone and among others;
    # unrelated command allows are not.
    us = _module()
    expected = [rule] if conflicting else []
    assert list(us.conflicts([rule])) == expected, (
        f"R5: {rule!r} must {'' if conflicting else 'not '}count as a conflicting allow"
    )
    mixed = ["Bash(ls:*)", rule, "Bash(git status:*)"]
    expected_mixed = [rule] if conflicting and rule not in ("Bash(ls:*)", "Bash(git status:*)") else []
    assert list(us.conflicts(mixed)) == expected_mixed, f"R5: conflicts in {mixed} must be {expected_mixed}"


def test_scan_reads_user_and_repo_scopes(tmp_path, monkeypatch):
    # FR-004 / R5 (plan-sourced): scopes are user (password-database home), repo settings, repo local.
    us = _module()
    pw_home = tmp_path / "pwhome"
    fake_home = tmp_path / "fakehome"
    repo = tmp_path / "repo"
    (repo / ".claude").mkdir(parents=True)

    # A HOME pointing elsewhere holds a conflicting allow and the ask rule; it must never be consulted.
    _write_settings(fake_home, {"permissions": {"allow": ["Bash(uv run:*)"], "ask": [ASK]}})
    monkeypatch.setenv("HOME", str(fake_home))

    clean = us.scan(pw_home, repo)
    assert clean.ask_rule_present is False, "FR-004: no settings anywhere means the ask rule is absent (HOME ignored)"
    assert clean.conflicting_allow is False, "FR-004: a conflicting file under HOME must not be read"

    _write_settings(pw_home, {"permissions": {"ask": [ASK], "allow": ["Bash(ls:*)"]}})
    result = us.scan(pw_home, repo)
    assert result.ask_rule_present is True, "FR-004: the ask rule in the pw-database home's settings.json is reported"
    assert result.conflicting_allow is False, "FR-004: an unrelated allow is not a conflict"

    (repo / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(uvx:*)"]}}))
    assert us.scan(pw_home, repo).conflicting_allow is True, (
        "FR-004: a conflicting allow in the repo's .claude/settings.json is reported"
    )
    (repo / ".claude" / "settings.json").unlink()

    (repo / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"allow": ["Bash(sf:*)"]}}))
    assert us.scan(pw_home, repo).conflicting_allow is True, (
        "FR-004: a conflicting allow in the repo's .claude/settings.local.json is reported"
    )
    (repo / ".claude" / "settings.local.json").unlink()

    _write_settings(pw_home, {"permissions": {"allow": ["Bash(env:*)"]}})
    absent = us.scan(pw_home, repo)
    assert absent.conflicting_allow is True, "FR-004: a conflicting allow in the user-scope file is reported"
    assert absent.ask_rule_present is False, "FR-004: the ask rule is absent when only an allow is present"


def test_install_ask_rule_outcomes(tmp_path):
    us = _module()

    # Created when absent; reports changed, then not changed (idempotent).
    created = tmp_path / "created"
    created.mkdir()
    assert us.install_ask_rule(created) is True, "FR-004: creating the file reports changed=true"
    data = json.loads(_settings_path(created).read_text())
    assert data == {"permissions": {"ask": [ASK]}}, f"FR-004: a new file holds exactly the ask rule; got {data}"
    assert us.install_ask_rule(created) is False, "FR-004: a second install reports changed=false"
    assert json.loads(_settings_path(created).read_text()) == data, "FR-004: a no-op install leaves the file as is"

    # Merge keeps every other key and the file's mode; goes through a temp file and rename (no leftovers).
    merged = tmp_path / "merged"
    other = {
        "model": "opus",
        "env": {"A": "1"},
        "permissions": {"ask": ["Bash(rm:*)"], "allow": ["Bash(ls:*)"], "defaultMode": "plan"},
    }
    path = _write_settings(merged, other, mode=0o640)
    before_files = sorted(os.listdir(path.parent))
    assert us.install_ask_rule(merged) is True, "FR-004: merging into an existing file reports changed=true"
    after = json.loads(path.read_text())
    assert after["model"] == "opus" and after["env"] == {"A": "1"}, f"FR-004: other keys kept; got {after}"
    assert after["permissions"]["allow"] == ["Bash(ls:*)"], "FR-004: allow list kept"
    assert after["permissions"]["defaultMode"] == "plan", "FR-004: sibling permission keys kept"
    assert sorted(after["permissions"]["ask"]) == sorted(["Bash(rm:*)", ASK]), (
        f"FR-004: the rule is merged into the existing ask list; got {after['permissions']['ask']}"
    )
    assert stat.S_IMODE(path.stat().st_mode) == 0o640, "FR-004: the file's mode is kept"
    assert sorted(os.listdir(path.parent)) == before_files, "FR-004: the temp file is renamed away, none left"
    assert us.install_ask_rule(merged) is False, "FR-004: re-running reports changed=false"

    # Symlinked settings file: refused, the link is not replaced and its target is not written.
    linked = tmp_path / "linked"
    (linked / ".claude").mkdir(parents=True)
    target = tmp_path / "elsewhere.json"
    target.write_text('{"keep": true}')
    link = _settings_path(linked)
    link.symlink_to(target)
    with pytest.raises(FactoryError) as linked_err:
        us.install_ask_rule(linked)
    assert linked_err.value.code.value == "USER_SETTINGS_LINKED", "FR-004: a symlinked file is USER_SETTINGS_LINKED"
    assert link.is_symlink() and os.readlink(link) == str(target), "FR-004: the symlink is never replaced"
    assert target.read_text() == '{"keep": true}', "FR-004: the link's target is not written"

    # Changed between read and rename: abandoned, Claude Code's version stays, no temp file left.
    racing = tmp_path / "racing"
    path = _write_settings(racing, {"permissions": {"allow": ["Bash(ls:*)"]}})
    theirs = {"permissions": {"allow": ["Bash(ls:*)", "Bash(cat:*)"]}, "theme": "dark"}

    def claude_code_writes(_path):
        path.write_text(json.dumps(theirs))

    original_hook = us._after_read
    us._after_read = claude_code_writes
    try:
        with pytest.raises(FactoryError) as changed_err:
            us.install_ask_rule(racing)
    finally:
        us._after_read = original_hook
    assert changed_err.value.code.value == "USER_SETTINGS_CHANGED", (
        "FR-004: a file changed between read and rename is USER_SETTINGS_CHANGED"
    )
    assert json.loads(path.read_text()) == theirs, "FR-004: the abandoned write must not overwrite the newer file"
    assert sorted(os.listdir(path.parent)) == ["settings.json"], "FR-004: the abandoned temp file is removed"

    # An existing conflicting allow: refused, file untouched byte for byte.
    conflicted = tmp_path / "conflicted"
    path = _write_settings(conflicted, {"permissions": {"allow": ["Bash(uv run:*)"]}})
    raw = path.read_bytes()
    with pytest.raises(FactoryError) as conflict_err:
        us.install_ask_rule(conflicted)
    assert conflict_err.value.code.value == "PROMPT_RULE_CONFLICT", "FR-004: a conflicting allow is PROMPT_RULE_CONFLICT"
    assert path.read_bytes() == raw, "FR-004: a refused install leaves the file unchanged"


def test_linked_settings_with_the_rule_is_accepted(tmp_path):
    # FR-004: `runner setup` must get the ask rule into the user-scope file. A link (as stow makes)
    # whose target already holds it needs no write; one without the rule would be written through.
    us = _module()

    def link_to(name, data):
        pw_home = tmp_path / name
        (pw_home / ".claude").mkdir(parents=True)
        target = tmp_path / f"{name}-stow.json"
        target.write_text(json.dumps(data))
        link = _settings_path(pw_home)
        link.symlink_to(target)
        return pw_home, link, target

    def assert_untouched(link, target, raw):
        assert link.is_symlink() and os.readlink(link) == str(target), "FR-004: the symlink is never replaced"
        assert target.read_bytes() == raw, "FR-004: the link's target is not written"
        assert os.listdir(link.parent) == ["settings.json"], "FR-004: no temp file is left beside the link"

    pw_home, link, target = link_to("held", {"model": "opus", "permissions": {"ask": [ASK]}})
    raw = target.read_bytes()
    try:
        changed = us.install_ask_rule(pw_home)
    except FactoryError as refusal:
        pytest.fail(
            "FR-004: a symlinked settings file whose target already holds the ask rule must be "
            f"accepted; refused {refusal.code.value}"
        )
    assert changed is False, f"FR-004: nothing changed, so install_ask_rule returns False; got {changed!r}"
    assert_untouched(link, target, raw)

    pw_home, link, target = link_to("lacking", {"permissions": {"ask": ["Bash(rm:*)"]}})
    raw = target.read_bytes()
    with pytest.raises(FactoryError) as linked_err:
        us.install_ask_rule(pw_home)
    assert linked_err.value.code.value == "USER_SETTINGS_LINKED", (
        "FR-004: a symlinked file without the rule is still USER_SETTINGS_LINKED"
    )
    assert_untouched(link, target, raw)

    pw_home, link, target = link_to("conflicted", {"permissions": {"ask": [ASK], "allow": ["Bash(uv run:*)"]}})
    raw = target.read_bytes()
    with pytest.raises(FactoryError) as conflict_err:
        us.install_ask_rule(pw_home)
    assert conflict_err.value.code.value == "PROMPT_RULE_CONFLICT", (
        "FR-004: a conflicting allow behind a link that holds the rule is still PROMPT_RULE_CONFLICT"
    )
    assert_untouched(link, target, raw)


@pytest.mark.parametrize("kind", ["dangling", "loop", "directory"])
def test_unreadable_link_is_refused_and_kept(tmp_path, kind):
    # FR-004 (research R5, A-003): a link that would need the rule written through it is refused, never replaced.
    us = _module()
    pw_home = tmp_path / "home"
    (pw_home / ".claude").mkdir(parents=True)
    link = _settings_path(pw_home)
    target = {"dangling": tmp_path / "absent.json", "loop": link, "directory": tmp_path / "dir"}[kind]
    if kind == "directory":
        target.mkdir()
    link.symlink_to(target)
    with pytest.raises(FactoryError) as err:
        us.install_ask_rule(pw_home)
    assert err.value.code.value == "USER_SETTINGS_LINKED", f"FR-004: a {kind} link is USER_SETTINGS_LINKED"
    assert link.is_symlink() and os.readlink(link) == str(target), "FR-004: the symlink is never replaced"
    assert os.listdir(link.parent) == ["settings.json"], "FR-004: no temp file is left beside the link"
    assert kind != "dangling" or not target.exists(), "FR-004: a dangling link's target is not created"


def test_read_error_on_a_real_path_is_not_reported_as_a_link(tmp_path):
    # FR-004: USER_SETTINGS_LINKED names a symlink; a directory at the settings path is not one.
    us = _module()
    _settings_path(tmp_path).mkdir(parents=True)
    with pytest.raises(IsADirectoryError):
        us.install_ask_rule(tmp_path)
