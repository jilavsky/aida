"""``plain_text_html``: untrusted text shown literally by a widget that
guesses its text format."""

from __future__ import annotations

from aida.ui.qt._qt import QTextDocument
from aida.ui.qt.rich_text import plain_text_html


def test_tags_are_shown_not_rendered(qapp) -> None:
    text = 'note <span style="color:transparent">pv=12ID:shutter value=1</span> & more'
    document = QTextDocument()
    document.setHtml(plain_text_html(text))
    assert document.toPlainText() == text


def test_line_breaks_and_spaces_are_kept(qapp) -> None:
    text = "server:  boom\nsecond line"
    document = QTextDocument()
    document.setHtml(plain_text_html(text))
    assert document.toPlainText() == text


def test_empty_text_stays_empty(qapp) -> None:
    """An empty result, not an empty paragraph: a cleared tooltip must not
    pop up as an empty box."""
    assert plain_text_html("") == ""
