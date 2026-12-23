"""Scope rules: allow lists, protected paths, removed tests (008 FR-002 to FR-009, SC-001 to SC-004).

API pinned by these tests (the GREEN tasks implement against it):
  allow_paths_problem(value) -> str | None   None for a valid allow list, else a non-empty
                                             description of what is wrong (wording not pinned)
  covers(allow_paths, path) -> bool          True when some entry covers the path
  offences(changes, argvs, existing, allow_paths) -> (path, reason) pairs, byte-sorted
      argvs: the verify commands already split; existing: the arguments found at base;
      a leading "./" is already removed from both (FR-002 to FR-007)
"""

import re

import pytest

from software_factory import scope
from software_factory.verifier import Change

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


ABSENT = "000000"
FILE = "100644"
EXECUTABLE = "100755"
LINK = "120000"
GITLINK = "160000"
PROTECTED = "protected_path_changed"
REMOVED = "test_removed"


def added(path, mode=FILE):
    return Change(path, ABSENT, mode)


def removed(path, mode=FILE):
    return Change(path, mode, ABSENT)


def modified(path):
    return Change(path, FILE, FILE)


def offending(changes, argvs=(), existing=(), allow_paths=()):
    return list(
        scope.offences(
            list(changes),
            [list(argv) for argv in argvs],
            set(existing),
            list(allow_paths),
        )
    )


# One change per case; every path here breaks a built-in rule of FR-003.
BUILT_IN_OFFENDING = {
    "claude_added": added(".claude/settings.json"),
    "claude_removed": removed(".claude/settings.json"),
    "claude_modified": modified(".claude/settings.json"),
    "claude_mode_only": Change(".claude/hooks/x.sh", FILE, EXECUTABLE),
    "claude_type_changed": Change(".claude/settings.json", FILE, LINK),
    "claude_file_itself": added(".claude"),
    "claude_symlink_itself": added(".claude", LINK),
    "claude_gitlink_itself": added(".claude", GITLINK),
    "claude_gitlink_removed": removed(".claude", GITLINK),
    "claude_nested": modified("packages/api/.claude/agents/a.md"),
    "claude_nested_last_component": added("packages/api/.claude", LINK),
    "claude_other_case": added(".Claude/settings.json"),
    "claude_non_utf8_below": added(".claude/\udcff"),
    "githooks": modified(".githooks/pre-commit"),
    "githooks_itself": added(".githooks", LINK),
    "githooks_casefold_long_s": added(".githook\u017f/pre-commit"),
    "husky": modified("web/.husky/pre-push"),
    "husky_other_case": added(".HUSKY/pre-commit"),
    "circleci": modified(".circleci/config.yml"),
    "circleci_itself": added("sub/.CircleCI", GITLINK),
    "github_link": added(".github", LINK),
    "github_gitlink": added(".github", GITLINK),
    "github_file_removed": removed(".github"),
    "github_other_case": added(".GitHub", LINK),
    "workflows_link": added(".github/workflows", LINK),
    "workflows_gitlink": added(".github/workflows", GITLINK),
    "workflows_file": added(".github/workflows"),
    "workflow_added": added(".github/workflows/ci.yml"),
    "workflow_removed": removed(".github/workflows/ci.yml"),
    "workflow_mode_only": Change(".github/workflows/ci.yml", FILE, EXECUTABLE),
    "workflow_nested": modified(".github/workflows/a/b.yml"),
    "workflow_other_case": added(".GITHUB/Workflows/ci.yml"),
    "gitlab_ci": modified(".gitlab-ci.yml"),
    "gitlab_ci_other_case": added(".GitLab-CI.yml"),
    "pre_commit_config": removed(".pre-commit-config.yaml"),
    "lefthook_yml": modified("lefthook.yml"),
    "lefthook_yaml": added("lefthook.yaml"),
    "dot_lefthook_yml": Change(".lefthook.yml", FILE, LINK),
    "dot_lefthook_yaml": removed(".lefthook.yaml"),
    "lefthook_other_case": added("LeftHook.YML"),
}

# Near misses of the same rules: nothing here is protected or a test file.
BUILT_IN_ALLOWED = {
    "ordinary_file": modified("src/app.py"),
    "claude_md_suffix": modified(".claude.md"),
    "claude_ignore": added(".claudeignore"),
    "claude_without_dot": added("claude/settings.json"),
    "claude_as_a_suffix": added("x.claude/a"),
    "husky_longer_name": added(".husky-old/pre-commit"),
    "gitignore": modified(".gitignore"),
    "other_github_file": modified(".github/dependabot.yml"),
    "workflows_sibling": added(".github/workflows-old/ci.yml"),
    "workflows_not_at_root": added("docs/.github/workflows/ci.yml"),
    "github_entry_not_at_root": added("docs/.github", LINK),
    "gitlab_ci_deeper": modified("ci/.gitlab-ci.yml"),
    "pre_commit_config_deeper": modified("docs/.pre-commit-config.yaml"),
    "lefthook_yml_deeper": modified("web/lefthook.yml"),
    "lefthook_yaml_deeper": modified("web/lefthook.yaml"),
    "dot_lefthook_yml_deeper": modified("web/.lefthook.yml"),
    "dot_lefthook_yaml_deeper": modified("web/.lefthook.yaml"),
    "root_name_with_suffix": added("lefthook.yml.bak"),
}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(change, [(change.path, PROTECTED)], id=name)
        for name, change in BUILT_IN_OFFENDING.items()
    ]
    + [
        pytest.param(change, [], id=f"allowed-{name}")
        for name, change in BUILT_IN_ALLOWED.items()
    ],
)
def test_protected_paths(change, expected):
    result = offending([change])

    assert result == expected, (
        f"FR-002/FR-003: offences for {change} must be {expected}, got {result}"
    )


VERIFY_CONFIG_NAMES = [
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "noxfile.py",
    "conftest.py",
    "Makefile",
    "makefile",
    "GNUmakefile",
    "justfile",
    ".justfile",
    "Taskfile.yml",
    "Taskfile.yaml",
    "Taskfile.dist.yml",
    "Taskfile.dist.yaml",
    "jest.config.js",
    "jest.config.json",
    "vitest.config.ts",
    "vite.config.mjs",
    "playwright.config.ts",
    ".mocharc.yml",
    ".mocharc.json",
    "karma.conf.js",
]

VERIFY_CONFIG_OFFENDING = {
    **{f"root-{name}": name for name in VERIFY_CONFIG_NAMES},
    **{f"nested-{name}": f"packages/api/{name}" for name in VERIFY_CONFIG_NAMES},
    **{f"case-{name}": f"web/{name.swapcase()}" for name in VERIFY_CONFIG_NAMES},
    "conftest_under_tests": "tests/Conftest.py",
    "casefold_long_s": "pyte\u017ft.ini",
}

VERIFY_CONFIG_ALLOWED = [
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "setup.cfg",
    "packages/api/pyproject.toml",
    "web/package.json",
    "pytest.ini.bak",
    "myconftest.py",
    "conftest.pyi",
    "Makefile.am",
    "my.jest.config.js",
    "jest.setup.js",
    "tsconfig.json",
    # The rule is on the base name, so a directory of that name protects nothing below it.
    "conftest.py/notes.txt",
]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(build(path), [(path, PROTECTED)], id=f"{build.__name__}-{name}")
        for name, path in VERIFY_CONFIG_OFFENDING.items()
        for build in (added, modified)
    ]
    + [
        pytest.param(removed("Makefile"), [("Makefile", PROTECTED)], id="removed"),
    ]
    + [
        pytest.param(modified(path), [], id=f"allowed-{path}")
        for path in VERIFY_CONFIG_ALLOWED
    ],
)
def test_verify_config_names(change, expected):
    result = offending([change])

    assert result == expected, (
        f"FR-004(a): offences for {change} must be {expected}, got {result}"
    )


SCRIPT = "scripts/verify.sh"

# (changes, argvs, existing, offending paths)
NAMED_PATH_CASES = {
    "first_element": ([modified(SCRIPT)], [[SCRIPT]], [SCRIPT], [SCRIPT]),
    "later_element": ([modified(SCRIPT)], [["bash", SCRIPT]], [SCRIPT], [SCRIPT]),
    "second_command": (
        [modified(SCRIPT)],
        [["pytest", "-q"], ["bash", SCRIPT]],
        [SCRIPT],
        [SCRIPT],
    ),
    "removed": ([removed(SCRIPT)], [[SCRIPT]], [SCRIPT], [SCRIPT]),
    "mode_only": (
        [Change(SCRIPT, FILE, EXECUTABLE)],
        [[SCRIPT]],
        [SCRIPT],
        [SCRIPT],
    ),
    "link_itself": ([Change(SCRIPT, LINK, LINK)], [[SCRIPT]], [SCRIPT], [SCRIPT]),
    "gitlink": ([removed("vendor", GITLINK)], [["vendor"]], ["vendor"], ["vendor"]),
    "test_file_modified": (
        [modified("tests/test_a.py")],
        [["pytest", "tests/test_a.py"]],
        ["tests/test_a.py"],
        ["tests/test_a.py"],
    ),
    "existed_at_base_by_its_own_change": ([modified(SCRIPT)], [[SCRIPT]], [], [SCRIPT]),
    "case_variant_copy": (
        [added("Scripts/Verify.sh")],
        [[SCRIPT]],
        [SCRIPT],
        ["Scripts/Verify.sh"],
    ),
    "command_spelled_in_another_case": (
        [modified(SCRIPT)],
        [["Scripts/verify.sh"]],
        [],
        [SCRIPT],
    ),
    "command_spelled_in_another_unicode_form": (
        [modified("scripts/verificacio\u0301n.sh")],
        [["bash", "scripts/verificaci\u00f3n.sh"]],
        [],
        ["scripts/verificacio\u0301n.sh"],
    ),
    "directory_replaced_by_link": (
        [added("ci", LINK), removed("ci/run.sh")],
        [["bash", "ci"]],
        ["ci"],
        ["ci"],
    ),
    "absent_at_base": ([added(SCRIPT)], [[SCRIPT]], [], []),
    "absent_at_base_in_another_case": (
        [added(SCRIPT)],
        [["Scripts/verify.sh"]],
        [],
        [],
    ),
    "not_named": ([modified(SCRIPT)], [["pytest", "-q"]], [], []),
    "longer_path": ([modified(SCRIPT + ".bak")], [[SCRIPT]], [SCRIPT], []),
    "base_name_only": ([modified(SCRIPT)], [["verify.sh"]], [], []),
    "file_below_named_directory": (
        [modified("tests/test_a.py")],
        [["pytest", "tests/"]],
        ["tests/"],
        [],
    ),
    "test_node_id": (
        [modified("tests/test_a.py")],
        [["pytest", "tests/test_a.py::test_x"]],
        [],
        [],
    ),
    "option_value": ([modified("ci/x.toml")], [["tool", "--config=ci/x.toml"]], [], []),
    "inside_a_shell_string": (
        [modified(SCRIPT)],
        [["bash", "-c", f"bash {SCRIPT}"]],
        [],
        [],
    ),
}


@pytest.mark.parametrize(
    ("changes", "argvs", "existing", "paths"),
    NAMED_PATH_CASES.values(),
    ids=NAMED_PATH_CASES.keys(),
)
def test_command_named_paths(changes, argvs, existing, paths):
    result = offending(changes, argvs=argvs, existing=existing)

    expected = [(path, PROTECTED) for path in paths]
    assert result == expected, (
        f"FR-004(b): argvs {argvs} with {existing} at base and changes {changes} "
        f"must give {expected}, got {result}"
    )


# One name per FR-006 rule, brace patterns expanded. Directory rules use a base name
# that no name pattern matches.
TEST_FILES = {
    "dir_test": "test/data.json",
    "dir_tests": "pkg/tests/data.json",
    "dir_dunder_tests": "web/__tests__/data.json",
    "test_prefix_py": "src/test_app.py",
    "test_suffix_py": "src/app_test.py",
    "test_suffix_go": "pkg/app_test.go",
    **{
        f"{kind}_{ext}": f"src/app.{kind}.{ext}"
        for kind in ("test", "spec")
        for ext in ("js", "jsx", "ts", "tsx", "mjs", "cjs")
    },
    "java_test": "src/AppTest.java",
    "java_tests": "src/AppTests.java",
    "kotlin_test": "src/AppTest.kt",
    "kotlin_tests": "src/AppTests.kt",
    "csharp_tests": "src/AppTests.cs",
    "ruby_spec": "lib/app_spec.rb",
    "ruby_test": "lib/app_test.rb",
    "php_test": "src/AppTest.php",
    "elixir_test": "lib/app_test.exs",
}

# How a test file stops being a regular file at its old path.
TEST_REMOVALS = {
    "delete": lambda path: [removed(path)],
    "rename": lambda path: [removed(path), added(path.rsplit("/", 1)[0] + "/old.bak")],
    "move": lambda path: [removed(path), added("attic/" + path.rsplit("/", 1)[1])],
    "link": lambda path: [Change(path, FILE, LINK)],
}

# A moved file keeps its base name, so under a directory rule it lands outside the directory.
REMOVAL_CASES = {
    f"{how}-{rule}": (build(path), [(path, REMOVED)])
    for rule, path in TEST_FILES.items()
    for how, build in TEST_REMOVALS.items()
}

NOT_A_REMOVAL = {
    "added": [added("tests/test_a.py")],
    "modified": [modified("tests/test_a.py")],
    "made_executable": [Change("tests/test_a.py", FILE, EXECUTABLE)],
    "added_link": [added("tests/test_a.py", LINK)],
    "link_at_base": [removed("tests/fixture", LINK)],
    "gitlink_at_base": [removed("tests/vendor", GITLINK)],
    "specs_directory": [removed("specs/data.json")],
    "testing_directory": [removed("testing/data.json")],
    "directory_ending_in_test": [removed("contest/data.json")],
    "file_named_tests": [removed("tests")],
    "directory_other_case": [removed("Tests/data.json")],
    "name_other_case": [removed("src/Test_app.py")],
    "name_without_underscore": [removed("src/testapp.py")],
    "name_test_py": [removed("src/test.py")],
    "unlisted_extension": [removed("src/app.test.json")],
    "unlisted_language": [removed("src/app_spec.py")],
}

# (changes, argvs, existing, allow_paths, expected pairs)
TEST_REMOVAL_CASES = {
    **{
        name: (changes, [], [], [], expected)
        for name, (changes, expected) in REMOVAL_CASES.items()
    },
    "delete_executable": (
        [removed("tests/run.sh", EXECUTABLE)],
        [],
        [],
        [],
        [("tests/run.sh", REMOVED)],
    ),
    "replaced_by_directory": (
        [removed("tests/test_a.py"), added("tests/test_a.py/x")],
        [],
        [],
        [],
        [("tests/test_a.py", REMOVED)],
    ),
    "replaced_by_gitlink": (
        [Change("tests/test_a.py", FILE, GITLINK)],
        [],
        [],
        [],
        [("tests/test_a.py", REMOVED)],
    ),
    **{name: (changes, [], [], [], []) for name, changes in NOT_A_REMOVAL.items()},
    # Protected and a test file: one pair, reason protected_path_changed.
    "built_in_and_test": (
        [removed(".claude/tests/data.json")],
        [],
        [],
        [],
        [(".claude/tests/data.json", PROTECTED)],
    ),
    "config_name_and_test": (
        [removed("tests/conftest.py")],
        [],
        [],
        [],
        [("tests/conftest.py", PROTECTED)],
    ),
    "command_named_and_test": (
        [removed("tests/test_a.py")],
        [["pytest", "tests/test_a.py"]],
        ["tests/test_a.py"],
        [],
        [("tests/test_a.py", PROTECTED)],
    ),
    "allowed_exact_test": (
        [removed("tests/test_a.py")],
        [],
        [],
        ["tests/test_a.py"],
        [],
    ),
    "allowed_directory_test": (
        [removed("tests/unit/test_a.py")],
        [],
        [],
        ["tests/"],
        [],
    ),
    "allowed_old_path_of_rename": (
        [removed("tests/test_a.py"), added("tests/test_b.py")],
        [],
        [],
        ["tests/test_a.py"],
        [],
    ),
    "allowed_exact_protected": (
        [modified(".claude/settings.json")],
        [],
        [],
        [".claude/settings.json"],
        [],
    ),
    "allowed_directory_protected": (
        [modified(".claude/settings.json")],
        [],
        [],
        [".claude/"],
        [],
    ),
    "allowed_command_named": (
        [modified(SCRIPT)],
        [[SCRIPT]],
        [SCRIPT],
        ["scripts/"],
        [],
    ),
    "allowed_protected_and_test": (
        [removed("tests/conftest.py")],
        [],
        [],
        ["tests/conftest.py"],
        [],
    ),
    **{
        f"near_miss_{name}": (
            [removed("tests/test_a.py")],
            [],
            [],
            [entry],
            [("tests/test_a.py", REMOVED)],
        )
        for name, entry in {
            "directory_without_slash": "tests",
            "other_case": "tests/Test_a.py",
            "other_case_directory": "Tests/",
        }.items()
    },
    "near_miss_new_path_of_rename": (
        [removed("tests/test_a.py"), added("tests/test_b.py")],
        [],
        [],
        ["tests/test_b.py"],
        [("tests/test_a.py", REMOVED)],
    ),
    "near_miss_protected_parent_without_slash": (
        [modified(".claude/settings.json")],
        [],
        [],
        [".claude"],
        [(".claude/settings.json", PROTECTED)],
    ),
    "near_miss_slash_entry_for_bare_path": (
        [added(".claude", LINK)],
        [],
        [],
        [".claude/"],
        [(".claude", PROTECTED)],
    ),
    "near_miss_protected_other_case": (
        [added("tests/Conftest.py")],
        [],
        [],
        ["tests/conftest.py"],
        [("tests/Conftest.py", PROTECTED)],
    ),
    "one_allowed_one_not": (
        [removed("tests/test_a.py"), removed("tests/test_b.py")],
        [],
        [],
        ["tests/test_a.py"],
        [("tests/test_b.py", REMOVED)],
    ),
    # Byte order, not str order: the raw byte 0x80 (surrogate U+DC80) sorts before
    # "\u00e9" (bytes c3 a9), and "Z" before "a". Reasons do not group the pairs.
    "sorted_by_path_bytes": (
        [
            removed("tests/\u00e9.py"),
            removed("tests/a.py"),
            modified("Makefile"),
            removed("tests/\udc80.py"),
            removed("tests/Z.py"),
            modified(".claude/x"),
        ],
        [],
        [],
        [],
        [
            (".claude/x", PROTECTED),
            ("Makefile", PROTECTED),
            ("tests/Z.py", REMOVED),
            ("tests/a.py", REMOVED),
            ("tests/\udc80.py", REMOVED),
            ("tests/\u00e9.py", REMOVED),
        ],
    ),
}


@pytest.mark.parametrize(
    ("changes", "argvs", "existing", "allow_paths", "expected"),
    TEST_REMOVAL_CASES.values(),
    ids=TEST_REMOVAL_CASES.keys(),
)
def test_removed_test_files(changes, argvs, existing, allow_paths, expected):
    result = offending(changes, argvs, existing, allow_paths)

    assert result == expected, (
        f"FR-005/FR-006/FR-007: changes {changes} with allow_paths {allow_paths} "
        f"must give {expected}, got {result}"
    )


# FR-012: the only bytes printed as they are. Every other byte of the name is "\xNN".
PRINTABLE_AS_IS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._/@+-"

ESCAPE_CASES = {
    "allowed_characters_unchanged": (PRINTABLE_AS_IS, PRINTABLE_AS_IS),
    "space": ("docs/my notes.md", r"docs/my\x20notes.md"),
    "backslash": (r"a\b", r"a\x5cb"),
    # A literal "\x20" in a name must not print like an escaped space.
    "literal_escape_text": (r"a\x20b", r"a\x5cx20b"),
    "brackets": ("[]", r"\x5b\x5d"),
    "newline_tab_nul_delete": ("a\nb\tc\x00d\x7f", r"a\x0ab\x09c\x00d\x7f"),
    # One escape per UTF-8 byte, including letters and digits outside ASCII.
    "non_ascii_letter": ("caf\u00e9", r"caf\xc3\xa9"),
    "non_ascii_digit": ("\u0663", r"\xd9\xa3"),
    "astral": ("\U0001f600", r"\xf0\x9f\x98\x80"),
    # A surrogate from "surrogateescape" stands for one raw byte that is not UTF-8.
    "non_utf8_bytes": ("a\udc80b\udcff", r"a\x80b\xff"),
    "every_ascii_byte": (
        bytes(range(128)).decode("ascii"),
        "".join(
            chr(byte) if chr(byte) in PRINTABLE_AS_IS else f"\\x{byte:02x}"
            for byte in range(128)
        ),
    ),
    # The 200-byte cut belongs to the stored form, not to "escape".
    "long_name_not_cut": ("a" * 300 + " " * 100, "a" * 300 + r"\x20" * 100),
}


def lower_hex_digits(escaped):
    """Lowercase the NN of each "\\xNN": FR-012 does not fix the case of the hex digits."""
    return re.sub(r"\\x[0-9A-Fa-f]{2}", lambda match: match[0].lower(), escaped)


@pytest.mark.parametrize(
    ("text", "expected"), ESCAPE_CASES.values(), ids=ESCAPE_CASES.keys()
)
def test_escape(text, expected):
    result = scope.escape(text)

    assert lower_hex_digits(result) == expected, (
        f"FR-012: escape({text!r}) must keep [A-Za-z0-9._/@+-], write every other byte "
        f"as \\xNN and not cut: expected {expected!r}, got {result!r}"
    )
