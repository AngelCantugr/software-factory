"""Factory configuration: data dir, config.json load and write_missing (007 FR-003/FR-008/FR-009)."""

import importlib
import json
import os
import pwd
import stat
from pathlib import Path

import pytest


def _config():
    try:
        return importlib.import_module("software_factory.config")
    except ModuleNotFoundError:
        pytest.fail("software_factory.config must exist (FR-008: one factory configuration file)")


def _fn(name):
    fn = getattr(_config(), name, None)
    assert fn is not None, f"software_factory.config must define {name}"
    return fn


def _write(data_dir: Path, text: str) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "config.json"
    path.write_text(text)
    return path


def test_data_dir_from_password_database(tmp_path, monkeypatch):
    data_dir = _fn("data_dir")
    # FR-004: the user home comes from the OS account record, never HOME.
    # Expected value derived from the stdlib account record, not from the code under test.
    pw_dir = pwd.getpwuid(os.getuid()).pw_dir
    elsewhere = tmp_path / "not-the-account-home"
    elsewhere.mkdir()
    # Diverge the real process HOME too, so Path.home()/expanduser('~') cannot pass by luck.
    monkeypatch.setenv("HOME", str(elsewhere))

    # plan-sourced: data-model.md "Configuration file" (<pw_dir>/.software-factory default).
    got = data_dir({"HOME": str(elsewhere)})
    assert Path(got) == Path(pw_dir) / ".software-factory", (
        f"data_dir must be <password-database home>/.software-factory regardless of HOME, got {got}"
    )
    assert Path(data_dir({})) == Path(pw_dir) / ".software-factory", (
        "data_dir with no HOME must still use the password-database home"
    )

    # plan-sourced: data-model.md / contracts/runner-hardening.md (SF_HOME override).
    sf_home = tmp_path / "sf-home"
    got = data_dir({"SF_HOME": str(sf_home), "HOME": str(elsewhere)})
    assert Path(got) == sf_home, f"data_dir must be $SF_HOME when set, got {got}"


def test_load_missing_file_and_keys(tmp_path):
    load = _fn("load")
    data = tmp_path / "data"
    data.mkdir()

    # FR-008/FR-003: nothing configured means every setting is absent (None), not an error.
    # plan-sourced: key names runner_home, default_model, artefact_root (data-model.md).
    cfg = load(data)
    for key in ("runner_home", "default_model", "artefact_root"):
        assert getattr(cfg, key, "MISSING") is None, f"absent file: {key} must be None"

    _write(data, json.dumps({"default_model": "sonnet"}))
    cfg = load(data)
    assert cfg.default_model == "sonnet", "default_model must be read from config.json (FR-003)"
    assert cfg.runner_home is None, "absent runner_home key must be None (FR-008)"
    assert cfg.artefact_root is None, "absent artefact_root key must be None"

    _write(data, json.dumps({"runner_home": "/r/home", "artefact_root": "/r/art"}))
    cfg = load(data)
    assert cfg.runner_home == "/r/home" or Path(cfg.runner_home) == Path("/r/home"), (
        "runner_home must be read from config.json (FR-008)"
    )
    assert cfg.artefact_root is not None and Path(cfg.artefact_root) == Path("/r/art")
    assert cfg.default_model is None, "absent default_model key must be None (FR-003)"


@pytest.mark.parametrize(
    "content",
    ["this is { not json SECRET-TOKEN-123", '["SECRET-TOKEN-123"]', '"SECRET-TOKEN-123"'],
    ids=["unparseable", "array", "string"],
)
def test_load_bad_file_raises_fixed_code_without_content(tmp_path, content):
    load = _fn("load")
    errors = importlib.import_module("software_factory.errors")
    _write(tmp_path, content)

    # plan-sourced: tasks.md T035 (fixed-code error carrying no file content); the specific
    # code is not pinned, only that it is a FactoryError with a ReasonCode and no free text.
    with pytest.raises(errors.FactoryError) as info:
        load(tmp_path)
    err = info.value
    assert isinstance(err.code, errors.ReasonCode), "the error must carry a fixed ReasonCode"
    assert str(err) == err.code.value, "the error text must be only the fixed code"
    assert "SECRET-TOKEN-123" not in repr(err) + str(err) + str(err.field) + str(err.location), (
        "no file content may appear in the error"
    )


def test_write_missing_keys_only(tmp_path, monkeypatch):
    write_missing = _fn("write_missing")
    load = _fn("load")
    data = tmp_path / "data"
    data.mkdir()
    cfg_path = data / "config.json"

    # Spy on the replace step: the file must land via a temp file and rename.
    # plan-sourced: tasks.md T037 (0600, temp file and rename).
    renames = []
    real_replace, real_rename = os.replace, os.rename

    def spy_replace(src, dst, *a, **k):
        renames.append((str(src), str(dst)))
        return real_replace(src, dst, *a, **k)

    def spy_rename(src, dst, *a, **k):
        renames.append((str(src), str(dst)))
        return real_rename(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", spy_replace)
    monkeypatch.setattr(os, "rename", spy_rename)

    # FR-009: first call creates the file with the defaults; no model given -> no default_model.
    changed = write_missing(data, None)
    assert changed is True, "creating the file must report changed=True (FR-009)"
    written = json.loads(cfg_path.read_text())
    assert Path(written["runner_home"]) == data / "runner-home", (
        "runner_home must default to <data dir>/runner-home (FR-009)"
    )
    assert Path(written["artefact_root"]) == data / "artefacts", (
        "artefact_root must default to <data dir>/artefacts (FR-009)"
    )
    assert "default_model" not in written, "default_model is set only when a model is given (FR-009)"
    mode = stat.S_IMODE(cfg_path.stat().st_mode)
    assert mode == 0o600, f"config.json must be owner-only 0600, got {oct(mode)}"
    assert any(Path(dst) == cfg_path and Path(src) != cfg_path and Path(src).parent == data
               for src, dst in renames), f"config.json must be written via temp file and rename, saw {renames}"
    assert [p.name for p in data.iterdir()] == ["config.json"], "no temp file may be left behind"

    # Second call, nothing missing: reports no change and leaves the file bytes alone.
    before = cfg_path.read_bytes()
    assert write_missing(data, None) is False, "nothing missing must report changed=False (FR-009)"
    assert cfg_path.read_bytes() == before, "an unchanged call must not alter the file"

    # A model supplied while default_model is absent is written and reported as a change.
    assert write_missing(data, "opus") is True, "adding default_model must report changed=True"
    assert json.loads(cfg_path.read_text())["default_model"] == "opus"
    assert load(data).default_model == "opus"

    # Existing values are kept: a different model does not overwrite, nothing changes.
    assert write_missing(data, "haiku") is False, "an existing default_model must not be overwritten"
    assert json.loads(cfg_path.read_text())["default_model"] == "opus"

    # Existing keys and unknown keys survive; only the absent key is added.
    cfg_path.write_text(json.dumps({"runner_home": "/custom/home", "extra": [1, 2]}))
    assert write_missing(data, None) is True, "adding artefact_root must report changed=True"
    final = json.loads(cfg_path.read_text())
    assert final["runner_home"] == "/custom/home", "an existing runner_home must be kept (FR-009)"
    assert final["extra"] == [1, 2], "unknown existing keys must be kept"
    assert Path(final["artefact_root"]) == data / "artefacts"
    assert "default_model" not in final
