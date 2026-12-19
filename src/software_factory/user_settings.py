"""User-scope Claude Code settings (007 FR-004). RED scaffold: signatures only, no behaviour yet."""

from types import SimpleNamespace


def conflicts(rules):
    return []


def scan(pw_home, repo):
    return SimpleNamespace(ask_rule_present=False, conflicting_allow=False)


def install_ask_rule(pw_home):
    return False


def _after_read(path):
    return None
