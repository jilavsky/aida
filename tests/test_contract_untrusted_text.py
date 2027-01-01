"""Contract: a message box that interpolates anything shows it as text.

``QMessageBox.warning/critical/information/question`` guess the text
format, and render HTML when the first line holds a known tag. Their text
often carries outside content (exception messages, server replies, file
names, names from an imported bundle), so every call whose text is not a
plain string literal must pass it through
``aida.ui.qt.rich_text.plain_text_html``. A static check, so it needs no Qt.
"""

from __future__ import annotations

import ast
from pathlib import Path

QT_ROOT = Path(__file__).resolve().parent.parent / "src" / "aida" / "ui" / "qt"
STATIC_BOXES = {"warning", "critical", "information", "question"}


def _unwrapped_message_boxes() -> list[str]:
    offenders = []
    for path in sorted(QT_ROOT.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in STATIC_BOXES
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "QMessageBox"
                and len(node.args) >= 3
            ):
                continue
            text = node.args[2]
            if isinstance(text, ast.Constant):
                continue
            if isinstance(text, ast.Call) and getattr(text.func, "id", "") == "plain_text_html":
                continue
            offenders.append(f"{path.name}:{node.lineno}")
    return offenders


def test_every_interpolated_message_box_text_is_shown_as_written():
    assert _unwrapped_message_boxes() == []
