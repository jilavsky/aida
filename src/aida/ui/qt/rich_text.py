"""``plain_text_html()``: show untrusted text literally in a Qt widget that
guesses its text format.

``QLabel``, ``QMessageBox`` and the static ``QMessageBox.warning()`` family
render a string as HTML when it looks like HTML (``Qt.TextFormat.AutoText``).
Text from the model, a tool, an MCP server, a provider error or a file name
can carry a tag, and as HTML a ``<span style="color:transparent">`` hides
what follows it. A widget built here calls ``setTextFormat(PlainText)``; a
static message box, which has no such setting, gets its text through
``plain_text_html()``.
"""

from __future__ import annotations

import html


def plain_text_html(text: str) -> str:
    """``text`` as rich text that displays exactly as written.

    Every ``<``, ``>`` and ``&`` is escaped, and line breaks and runs of
    spaces are kept (``white-space: pre-wrap``).

    Args:
        text: The text to show; may hold anything.

    Returns:
        A ``<p>`` element for a widget in ``AutoText`` or ``RichText`` mode,
        or ``""`` for empty ``text``, so a cleared tooltip stays cleared
        rather than showing an empty box.
    """
    if not text:
        return ""
    return f'<p style="white-space: pre-wrap;">{html.escape(text, quote=False)}</p>'


__all__ = ["plain_text_html"]
