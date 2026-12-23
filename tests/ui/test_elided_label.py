"""``ElidedLabel`` shortens a path to the room it has."""

from __future__ import annotations

from aida.ui.qt.elided_label import ElidedLabel


def test_elides_to_the_width_inside_its_margins(qapp) -> None:
    """The session column indents its rows with a left margin; eliding to
    the full width cut off the path's last letters."""
    label = ElidedLabel("/Users/someone/Documents/USAXS_reduced_data_2026")
    label.setContentsMargins(12, 0, 0, 0)
    label.resize(160, 20)
    label.set_full_text(label.full_text())
    shown = label.text()
    assert shown.endswith("2026")
    assert "…" in shown
    assert label.fontMetrics().horizontalAdvance(shown) <= label.contentsRect().width()
