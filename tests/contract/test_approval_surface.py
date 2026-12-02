"""Only dispatch accepts an approval (FR-009); public methods are found by inspection."""

import inspect

from software_factory.core import OrderCore


def test_only_dispatch_accepts_approval():
    public = [
        name
        for name, member in inspect.getmembers(OrderCore, predicate=inspect.isfunction)
        if not name.startswith("_")
    ]
    assert public, "OrderCore must expose public methods"
    assert "dispatch" in public

    with_approval = [
        name for name in public if "approval" in inspect.signature(getattr(OrderCore, name)).parameters
    ]
    assert with_approval == ["dispatch"], (
        f"only dispatch may take an approval parameter (FR-009), found on {with_approval!r}"
    )
