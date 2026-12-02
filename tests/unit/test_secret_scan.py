"""Secret scan over sealed fields (FR-016, FR-015). Secrets are built at runtime."""

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.secrets_scan import SecretInBriefError, scan_secrets

GHP = "ghp_" + "a" * 36
PAT = "github_pat_" + "B1" * 15
SK = "sk-" + "c" * 40
AKIA = "AKIA" + "Q7" * 8
KEY_HEADER = "-----BEGIN OPENSSH PRIVATE KEY-----"


def _scan(fields):
    """Run the scan; return the raised SecretInBriefError or None (clean)."""
    try:
        scan_secrets(fields)
    except SecretInBriefError as err:
        return err
    except NotImplementedError:
        assert False, "scan_secrets is not implemented: expected clean return or SecretInBriefError"
    return None


def _must_refuse(fields, what):
    err = _scan(fields)
    assert err is not None, f"{what}: expected SecretInBriefError, scan returned clean"
    return err


@pytest.mark.parametrize(
    "text",
    [
        KEY_HEADER,
        "-----BEGIN RSA PRIVATE KEY-----",
        GHP,
        PAT,
        SK,
        AKIA,
    ],
    ids=["openssh-key", "rsa-key", "ghp", "github_pat", "sk", "akia"],
)
def test_patterns_caught_and_not_caught_caught(text):
    err = _must_refuse({"brief": f"before {text} after"}, "FR-016 caught pattern")
    assert isinstance(err, FactoryError)
    assert err.code == ReasonCode.SECRET_IN_BRIEF
    assert isinstance(err.pattern, str) and err.pattern, "pattern name must be a non-empty str"


def test_patterns_caught_and_not_caught():
    # Caught: spec table examples, each reports a pattern name; GitHub/API threshold is 20.
    names = set()
    for text in [KEY_HEADER, GHP, PAT, SK, AKIA]:
        err = _must_refuse({"brief": text}, f"caught example of kind {text[:4]}")
        assert err.code == ReasonCode.SECRET_IN_BRIEF
        names.add(err.pattern)
    assert len(names) >= 4, "distinct patterns must report distinct names"
    for text in ["ghp_" + "a" * 20, "github_pat_" + "a" * 20, "sk-" + "a" * 20]:
        _must_refuse({"brief": text}, "FR-016 20-character minimum is caught")

    # Not caught: spec table examples and just-under-threshold values.
    clean = [
        "see the BEGIN section",
        "ghp_short",
        "sk-learn",
        "AKIA",
        "ghp_" + "a" * 19,
        "github_pat_" + "a" * 19,
        "sk-" + "a" * 19,
        "AKIA" + "A" * 15,
        "AKIA" + "a" * 16,
        "-----BEGIN CERTIFICATE-----",
    ]
    for text in clean:
        err = _scan({"brief": text, "intent": text})
        assert err is None, f"FR-016 not-caught example was refused: {text!r}"


def test_locations_and_leaf_walk():
    # brief: line 3 (1-based), field is the leaf path, location is path:line.
    err = _must_refuse({"brief": "one\ntwo\n" + GHP + "\nfour"}, "brief line 3")
    assert err.code == ReasonCode.SECRET_IN_BRIEF
    assert err.field == "brief"
    assert err.location == "brief:3"
    assert "brief:3" in str(err) and err.pattern in str(err)

    # memory: index and line, the spec example memories[2]:5.
    memories = ["clean", "also clean", "a\nb\nc\nd\n" + SK + " tail"]
    err = _must_refuse({"memories": memories}, "memories[2] line 5")
    assert err.field == "memories[2]"
    assert err.location == "memories[2]:5"

    # nested dict leaf.
    err = _must_refuse(
        {"launch_description": {"args": {"env": {"TOKEN": AKIA}}}}, "env TOKEN"
    )
    assert err.field == "launch_description.args.env.TOKEN"
    assert err.location == "launch_description.args.env.TOKEN:1"

    # list of dicts leaf.
    err = _must_refuse(
        {"deliverable_predicate": {"verify": [{"cmd": "curl -H " + PAT}, {"cmd": "make"}]}},
        "verify[0].cmd",
    )
    assert err.field == "deliverable_predicate.verify[0].cmd"
    assert err.location == "deliverable_predicate.verify[0].cmd:1"

    # repo URL embedding a token.
    err = _must_refuse(
        {"repo": "https://x-access-token:" + GHP + "@github.com/o/r.git"}, "repo"
    )
    assert err.field == "repo"
    assert err.location == "repo:1"

    # Walk reaches the second element and skips non-string leaves.
    err = _must_refuse(
        {
            "intent": "fine",
            "launch_description": {"args": {"n": 3, "flag": True, "none": None, "l": [1, 2.5]}},
            "memories": ["ok", KEY_HEADER],
        },
        "memories[1] after non-string leaves",
    )
    assert err.location == "memories[1]:1"

    # Fully clean nested input returns None.
    clean = {
        "intent": "do it",
        "brief": "line1\nline2",
        "repo": "https://github.com/o/r.git",
        "memories": ["a", "b"],
        "launch_description": {"args": {"env": {"TOKEN": "see the BEGIN section"}, "n": 3}},
        "deliverable_predicate": {"verify": [{"cmd": "pytest"}]},
    }
    assert _scan(clean) is None, "clean sealed fields must return None"


@pytest.mark.parametrize(
    "secret",
    [GHP, PAT, SK, AKIA, KEY_HEADER],
    ids=["ghp", "github_pat", "sk", "akia", "key"],
)
def test_error_never_contains_value(secret):
    suffix = secret[-12:]
    fields = {"memories": ["x", "y", "l1\nl2\nprefix " + secret + " rest"]}
    err = _must_refuse(fields, "secret refusal")
    assert err.code == ReasonCode.SECRET_IN_BRIEF
    assert err.location == "memories[2]:3", "refusal must still name field and line"
    haystacks = [
        str(err),
        repr(err),
        *[str(a) for a in err.args],
        str(err.field),
        str(err.location),
        str(err.pattern),
    ]
    for h in haystacks:
        assert secret not in h, f"FR-016/FR-015: matched value leaked into {h!r}"
        assert suffix not in h, f"FR-016/FR-015: value suffix leaked into {h!r}"


def _assert_no_leak(err, secret):
    haystacks = [
        str(err),
        repr(err),
        *[str(a) for a in err.args],
        str(err.field),
        str(err.location),
        str(err.pattern),
    ]
    for h in haystacks:
        assert secret not in h, f"FR-016/FR-015: matched value leaked into {h!r}"
        assert secret[-12:] not in h, f"FR-016/FR-015: value suffix leaked into {h!r}"


def test_tuples_and_dict_keys_are_scanned():
    # Chosen contract: a secret used as a dict key is reported at the parent path plus the
    # fixed placeholder segment "[key]" (the key text IS the secret, so it is never named).
    secret = "ghp_" + "A" * 36

    # Tuple item is scanned and named by index like a list item.
    err = _must_refuse({"memories": ("fine", secret)}, "FR-016 secret in tuple item")
    assert err.code == ReasonCode.SECRET_IN_BRIEF
    assert err.field == "memories[1]"
    assert err.location == "memories[1]:1"
    _assert_no_leak(err, secret)

    # Tuple nested inside a list, inside a dict.
    err = _must_refuse(
        {"memories": ["ok", ("also ok", "line1\nx " + secret)]}, "FR-016 tuple nested in list"
    )
    assert err.field == "memories[1][1]"
    assert err.location == "memories[1][1]:2"
    _assert_no_leak(err, secret)

    # Secret used as a nested dict key: refused, path uses the fixed placeholder.
    err = _must_refuse(
        {"launch_description": {"args": {secret: "harmless"}}}, "FR-016 secret as dict key"
    )
    assert err.code == ReasonCode.SECRET_IN_BRIEF
    assert err.field == "launch_description.args.[key]"
    assert err.location == "launch_description.args.[key]:1"
    _assert_no_leak(err, secret)

    # Secret as a key of a dict held in a tuple.
    err = _must_refuse({"memories": ({secret: "v"},)}, "FR-016 key in dict inside tuple")
    assert err.field == "memories[0].[key]"
    _assert_no_leak(err, secret)

    # Top-level secret key: no parent path, so the placeholder stands alone.
    err = _must_refuse({secret: "v"}, "FR-016 secret as top-level dict key")
    assert err.field == "[key]"
    assert err.location == "[key]:1"
    _assert_no_leak(err, secret)

    # Non-string keys are skipped, not scanned.
    assert _scan({"launch_description": {"args": {1: "x", 2.5: "y", None: "z"}}}) is None, (
        "FR-016: non-string dict keys must not crash or be refused"
    )

    # Clean tuples and clean keys do not raise, and non-string items are skipped.
    clean = {
        "memories": ("a", ("b", 3, None), ["c"]),
        "launch_description": {"args": {"env": "x", "n": (1, 2.5, True)}},
    }
    assert _scan(clean) is None, "FR-016: clean tuples and keys must not be refused"


def test_hyphenated_words_are_not_api_keys():
    clean = [
        "update the disk-encryption-configuration-service module",
        "run risk-assessment-pipeline-validation checks",
        "see task-management-integration-notes",
        "build v2sk-" + "A" * 24 + " first",
        "id9sk-" + "A" * 24,
    ]
    for text in clean:
        err = _scan({"brief": text})
        assert err is None, f"FR-016: ordinary hyphenated words refused as api key: {text!r}"

    key = "sk-" + "A" * 24
    contexts = {
        "line start": key,
        "line start of second line": "intro\n" + key + " trailing",
        "after space": "use " + key + " now",
        "after equals": "API_KEY=" + key,
        "after double quote": 'token "' + key + '"',
        "after single quote": "token '" + key + "'",
        "after colon": "key:" + key,
        "in a sentence": "Please set the key " + key + ", then rerun the build.",
    }
    for what, text in contexts.items():
        err = _must_refuse({"brief": text}, f"FR-016 real sk- key {what}")
        assert err.code == ReasonCode.SECRET_IN_BRIEF
        assert err.pattern == "api-key", f"FR-016: {what} should report the api-key pattern"
        _assert_no_leak(err, key)
