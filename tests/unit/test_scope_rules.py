"""Scope rules: allow-list validation and coverage (008 FR-008, FR-009, SC-003, SC-004).

API pinned by these tests (the GREEN tasks implement against it):
  allow_paths_problem(value) -> str | None   None for a valid allow list, else a non-empty
                                             description of what is wrong (wording not pinned)
  covers(allow_paths, path) -> bool          True when some entry covers the path
"""

import pytest

from software_factory import scope

VALID_ALLOW_PATHS = {
    "empty_list": [],
    "exact_file": ["src/app.py"],
    "directory": ["tests/"],
    "path_absent_at_base": ["does/not/exist/yet.py"],
    "dot_directory": [".claude/", ".github/workflows/ci.yml"],
    "git_like_names": [".gitignore", ".gitmodules", "a.git/b"],
    "dots_inside_names": ["a..b", "...", "v1./x"],
    "100_entries": [f"f{i}.py" for i in range(100)],
    "255_bytes": ["a" * 255],
    "255_bytes_multibyte": ["é" * 127 + "a"],
}

NOT_A_LIST = {
    "none": None,
    "string": "src/",
    "mapping": {"src/": True},
    "integer": 1,
    "boolean": False,
}

BAD_ENTRIES = {
    "not_a_string_int": 1,
    "not_a_string_none": None,
    "not_a_string_bytes": b"src/app.py",
    "not_a_string_list": ["src/"],
    "empty": "",
    "dot": ".",
    "dot_slash": "./",
    "starts_dot_slash": "./src/app.py",
    "starts_slash": "/etc/passwd",
    "surrogate": "src/\udcff.py",
    "backslash": "src\\app.py",
    "double_slash": "src//app.py",
    "newline": "src/a\nb",
    "tab": "src/a\tb",
    "unit_separator": "src/a\x1fb",
    "delete_char": "src/a\x7fb",
    "c1_control": "src/a\x85b",
    "nul": "src/a\x00b",
    "dot_component_middle": "src/./app.py",
    "dot_component_last": "src/.",
    "dotdot_alone": "..",
    "dotdot_first": "../secrets",
    "dotdot_middle": "src/../app.py",
    "dotdot_last": "src/..",
    "git_alone": ".git",
    "git_directory": ".git/",
    "git_first": ".git/config",
    "git_nested": "vendor/.git/hooks/pre-commit",
    "256_bytes": "a" * 256,
    "256_bytes_multibyte": "é" * 128,
}

INVALID_ALLOW_PATHS = {
    **NOT_A_LIST,
    "101_entries": [f"f{i}.py" for i in range(101)],
    # A valid entry comes first, so checking only the first entry is not enough.
    **{name: ["src/ok.py", entry] for name, entry in BAD_ENTRIES.items()},
}


@pytest.mark.parametrize(
    ("value", "valid"),
    [pytest.param(v, True, id=f"valid-{k}") for k, v in VALID_ALLOW_PATHS.items()]
    + [
        pytest.param(v, False, id=f"invalid-{k}")
        for k, v in INVALID_ALLOW_PATHS.items()
    ],
)
def test_allow_paths_validation(value, valid):
    problem = scope.allow_paths_problem(value)

    if valid:
        assert problem is None, (
            f"FR-009: {value!r} is a valid allow list, got {problem!r}"
        )
    else:
        assert isinstance(problem, str) and problem, (
            f"FR-009: {value!r} must be refused with a description, got {problem!r}"
        )


# (allow_paths, path, covered)
COVERAGE_CASES = {
    "exact_file": (["src/app.py"], "src/app.py", True),
    "exact_dotfile": ([".claude"], ".claude", True),
    "exact_among_others": (["docs/", "src/app.py"], "src/app.py", True),
    "directory_direct_child": (["tests/"], "tests/test_app.py", True),
    "directory_nested": (["tests/"], "tests/unit/test_app.py", True),
    "directory_dot": ([".claude/"], ".claude/settings.json", True),
    "empty_list": ([], "src/app.py", False),
    "directory_without_slash": (["tests"], "tests/test_app.py", False),
    "parent_without_slash": (["src/pkg"], "src/pkg/app.py", False),
    "different_case_file": (["src/App.py"], "src/app.py", False),
    "different_case_directory": (["Tests/"], "tests/test_app.py", False),
    "slash_entry_not_the_bare_path": ([".claude/"], ".claude", False),
    "sibling_sharing_name_prefix": (["tests/"], "tests_extra/test_app.py", False),
    "file_entry_is_not_a_prefix": (["src/app.py"], "src/app.py.bak", False),
    "basename_only": (["app.py"], "src/app.py", False),
    "directory_not_at_root": (["tests/"], "src/tests/test_app.py", False),
    "no_star_wildcard": (["src/*"], "src/app.py", False),
    "no_glob_wildcard": (["*.py"], "app.py", False),
    # Composed entry, decomposed path: the comparison is byte-exact, never normalised.
    "no_unicode_normalisation": (["caf\u00e9.txt"], "cafe\u0301.txt", False),
}


@pytest.mark.parametrize(
    ("allow_paths", "path", "covered"),
    COVERAGE_CASES.values(),
    ids=COVERAGE_CASES.keys(),
)
def test_entry_covers_path(allow_paths, path, covered):
    result = scope.covers(allow_paths, path)

    assert result is covered, (
        f"FR-008: covers({allow_paths!r}, {path!r}) must be {covered}, got {result!r}"
    )
