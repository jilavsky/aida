"""``ElidedLabel``: one line of text shortened in the middle to fit.

For paths in the narrow session column: ``/Users/…/USAXS_reduced_data``
keeps both the root and the folder name, which is what tells two paths
apart. The full text is the tooltip. The label never asks for more width
than it is given, so a long path cannot widen the column.
"""

from __future__ import annotations

from aida.ui.qt._qt import QLabel, QSizePolicy, Qt, QWidget
from aida.ui.qt.rich_text import plain_text_html


class ElidedLabel(QLabel):
    """A single-line ``QLabel`` that elides its text in the middle."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        # Paths and names from config files: shown as written, never as HTML.
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(plain_text_html(text))
        self._elide()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        # The room inside the contents margins, which the session column's
        # rows use to indent; eliding to the full width cut off the end.
        margins = self.contentsMargins()
        inner = self.contentsRect().width() - 2 * self.margin()
        floor = self.minimumWidth() - margins.left() - margins.right()
        width = max(inner, floor, 1)
        self.setText(
            self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, width)
        )


__all__ = ["ElidedLabel"]
