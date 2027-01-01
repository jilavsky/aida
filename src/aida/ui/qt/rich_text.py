"""Show untrusted text literally in Qt widgets.

``plain_text_html()`` is for a widget that guesses its text format;
``set_markdown_without_html()`` is for Markdown from the model, a document
or a skill file.

``QLabel``, ``QMessageBox`` and the static ``QMessageBox.warning()`` family
render a string as HTML when it looks like HTML (``Qt.TextFormat.AutoText``).
Text from the model, a tool, an MCP server, a provider error or a file name
can carry a tag, and as HTML a ``<span style="color:transparent">`` hides
what follows it. A widget built here calls ``setTextFormat(PlainText)``; a
static message box, which has no such setting, gets its text through
``plain_text_html()``.

Markdown allows raw HTML, with the same effect. ``set_markdown_without_html``
renders the Markdown (headings, lists, tables, code, images) and shows any
HTML tag as the text it is, so a reply cannot hide or restyle what it says.
The cost is that ``<sup>``/``<sub>`` show as tags too.
"""

from __future__ import annotations

import html

from aida.ui.qt._qt import QTextDocument

#: GitHub-flavoured Markdown, with raw HTML shown as text.
MARKDOWN_WITHOUT_HTML = (
    QTextDocument.MarkdownFeature.MarkdownDialectGitHub
    | QTextDocument.MarkdownFeature.MarkdownNoHTML
)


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


def set_markdown_without_html(widget, text: str) -> None:
    """Render ``text`` as Markdown in ``widget`` (a ``QTextEdit`` or
    ``QTextBrowser``), showing raw HTML as written instead of rendering it.

    Args:
        widget: The text widget to fill.
        text: Markdown that may hold anything.
    """
    widget.document().setMarkdown(text, MARKDOWN_WITHOUT_HTML)


__all__ = ["MARKDOWN_WITHOUT_HTML", "plain_text_html", "set_markdown_without_html"]
