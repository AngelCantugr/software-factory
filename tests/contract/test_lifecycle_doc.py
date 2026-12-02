"""SC-006: the lifecycle table and docs/lifecycle.md come from one source; drift fails here.

Contract for the implementer: ``lifecycle.render_markdown()`` renders TRANSITIONS to Markdown,
and docs/lifecycle.md holds that exact text between the marker lines below.
"""

from pathlib import Path

from software_factory import lifecycle

BEGIN = "<!-- BEGIN GENERATED: lifecycle -->"
END = "<!-- END GENERATED: lifecycle -->"
DOC = Path(__file__).resolve().parents[2] / "docs" / "lifecycle.md"


def _render() -> str:
    assert hasattr(lifecycle, "render_markdown"), (
        "SC-006: lifecycle.render_markdown() must exist to render the transition table"
    )
    return lifecycle.render_markdown()


def _doc_block() -> str:
    assert DOC.is_file(), "SC-006: docs/lifecycle.md must exist"
    text = DOC.read_text()
    assert BEGIN in text and END in text, (
        f"SC-006: docs/lifecycle.md must contain the markers {BEGIN!r} and {END!r}"
    )
    return text.split(BEGIN, 1)[1].split(END, 1)[0]


def test_doc_matches_table():
    assert _doc_block().strip() == _render().strip(), (
        "SC-006: the generated block in docs/lifecycle.md differs from lifecycle.render_markdown()"
    )


def test_rendered_table_follows_the_table_data(monkeypatch):
    # A table change must change the rendering, so the doc check can detect drift.
    before = _render()
    changed = dict(lifecycle.TRANSITIONS)
    changed["landed"] = frozenset({"zz_probe_status"})
    monkeypatch.setattr(lifecycle, "TRANSITIONS", changed)
    after = _render()
    assert "zz_probe_status" in after and after != before, (
        "SC-006: render_markdown() must be derived from lifecycle.TRANSITIONS"
    )
    assert "zz_probe_status" not in _doc_block(), (
        "SC-006: the doc must not contain a status absent from the real table"
    )


def test_doc_block_names_every_status():
    block = _doc_block()
    for status in (
        "draft", "sealed", "launching", "running", "delivered",
        "partial", "failed", "cancelled", "landed", "closed",
    ):
        assert status in block, f"SC-006: docs/lifecycle.md block must mention status {status!r}"
