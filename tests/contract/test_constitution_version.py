"""FR-020: the constitution amendment that makes `sf` a driving adapter (MAJOR bump to 2.0.0)."""

import re
from pathlib import Path

CONSTITUTION = Path(__file__).resolve().parents[2] / ".specify" / "memory" / "constitution.md"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, heading_prefix: str) -> str:
    """Body of the '## '/'### ' section whose heading starts with the prefix."""
    pattern = rf"^#{{2,3}} {re.escape(heading_prefix)}.*?\n(.*?)(?=^#{{2,3}} |\Z)"
    match = re.search(pattern, text, re.S | re.M)
    assert match, f"FR-020: constitution has no section headed '{heading_prefix}'"
    return _flat(match.group(1))


def test_constitution_is_v2_with_fr020_wording():
    text = CONSTITUTION.read_text()

    version = re.search(r"\*\*Version\*\*:\s*(\d+\.\d+\.\d+)", text)
    assert version, "FR-020: constitution must carry a **Version**: line"
    assert version.group(1) == "2.0.0", (
        f"FR-020: principles II and VI are redefined, so the bump is MAJOR (2.0.0); "
        f"found {version.group(1)}"
    )

    principle_ii = _section(text, "II.")
    assert "prompted dispatch" in principle_ii, "FR-020: principle II must define a prompted dispatch"
    assert "`ask` rule" in principle_ii, (
        "FR-020: principle II must count a dispatch gated by a Claude Code `ask` rule as prompted"
    )
    assert "typed confirmation" in principle_ii and "interactive terminal" in principle_ii, (
        "FR-020: principle II must count a typed confirmation in an interactive terminal as prompted"
    )

    principle_vi = _section(text, "VI.")
    assert "written only through the factory's driving adapters (`sf`, later the gateway)" in (
        principle_vi
    ), "FR-020: principle VI must say the registry is written only through the driving adapters"
    assert "written only by the gateway" not in principle_vi, (
        "FR-020: principle VI must no longer say 'written only by the gateway'"
    )

    constraints = _section(text, "Additional Constraints")
    assert "the `sf` command and, later, the gateway are the driving adapters" in constraints, (
        "FR-020: Additional Constraints must name `sf` and, later, the gateway as driving adapters"
    )
    assert "Orders are placed by Angel from Claude Code or his own terminal" in constraints, (
        "FR-020: Additional Constraints must allow orders from Angel's own terminal"
    )

    flat = _flat(text)
    assert "sole driving adapter" not in flat, "FR-020: 'sole driving adapter' must be gone"
    assert "Claude Code only" not in flat, "FR-020: 'Claude Code only' must be gone"
