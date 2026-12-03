"""Scaffold only: the book audit's names and signatures (contracts/harness-api.md); no logic yet."""

Violation = tuple  # (order_id | None, check)

CHECKS = ()


def audit_book(root, log):
    return [(None, "not_implemented")]


def assert_clean(root, log):
    return None
