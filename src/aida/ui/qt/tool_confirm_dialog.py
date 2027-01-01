"""The confirmation shown before an MCP tool marked "confirm before run".

Such tools are the ones that act on something: an EPICS ``caput``, a motor
move, a reduction that writes files. What the user approves is the tool and
its arguments, so those are the dialog: the tool name as the heading, then
one row per argument, with the values in bold. A PV name and the value to
write are the most visible things on it, rather than being read out of one
line of Python dict.

Every piece of text here comes from the model or the server and is shown
as written: table cells are plain text, and the labels are ``PlainText``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from aida.core.confirmation import ConfirmAnswer, ConfirmationRequest
from aida.mcp.manager import NAMESPACE_SEPARATOR
from aida.ui.qt._qt import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFont,
    QHeaderView,
    QLabel,
    QPushButton,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from aida.ui.qt.rich_text import plain_text_html


def format_argument_value(value: Any) -> str:
    """One argument's value as the user should read it.

    Strings are shown without quotes, since a quoted ``'12ID:shutter'``
    reads as code rather than as the PV name. Numbers, booleans and null
    use their JSON spelling (``true``, ``null``), which is what the server
    receives. Lists and objects are compact JSON on one line; the table
    wraps long lines.
    """
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)


def split_tool_name(namespaced: str) -> tuple[str, str]:
    """``("bait", "caput")`` for ``"bait__caput"``; ``("", name)`` when the
    name carries no server part. Display only: the server part is split at
    the first separator, which a sanitized server name does not contain
    unless its configured name had a double underscore."""
    server, separator, tool = namespaced.partition(NAMESPACE_SEPARATOR)
    return (server, tool) if separator else ("", namespaced)


class ToolCallConfirmDialog(QDialog):
    """Deny, Allow, or (when the request can be remembered) Allow for This
    Chat. Deny is the default button and what closing the window means."""

    def __init__(
        self,
        request: ConfirmationRequest,
        *,
        rememberable: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Confirm Tool Call")
        self._answer = ConfirmAnswer.DENY
        arguments: Mapping[str, Any] = request.arguments or {}
        layout = QVBoxLayout(self)

        server, tool = split_tool_name(request.path)
        heading = QLabel(f"Run {tool}?", self)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading_font = QFont(heading.font())
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.3)
        heading.setFont(heading_font)
        layout.addWidget(heading)

        where = f'On the MCP server "{server}". ' if server else ""
        note = QLabel(f'{where}This tool is marked "confirm before run".', self)
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        layout.addWidget(note)

        self.table = QTableWidget(len(arguments), 2, self)
        self.table.setHorizontalHeaderLabels(["Argument", "Value"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        value_font = QFont(self.table.font())
        value_font.setBold(True)
        value_font.setPointSizeF(value_font.pointSizeF() * 1.15)
        for row, (name, value) in enumerate(arguments.items()):
            text = format_argument_value(value)
            name_item = QTableWidgetItem(str(name))
            value_item = QTableWidgetItem(text)
            value_item.setFont(value_font)
            value_item.setToolTip(plain_text_html(text))
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, value_item)
        # Row heights follow the wrapped text, which depends on the final
        # column width, so they are recomputed whenever a column resizes.
        header.sectionResized.connect(lambda *_: self.table.resizeRowsToContents())
        self.table.resizeRowsToContents()
        if arguments:
            layout.addWidget(self.table)
        else:
            self.table.hide()
            empty = QLabel("No arguments.", self)
            layout.addWidget(empty)

        buttons = QDialogButtonBox(self)
        self.deny_button = buttons.addButton("Deny", QDialogButtonBox.ButtonRole.RejectRole)
        self.allow_button = QPushButton("Allow", self)
        buttons.addButton(self.allow_button, QDialogButtonBox.ButtonRole.AcceptRole)
        self.remember_button: QPushButton | None = None
        if rememberable:
            self.remember_button = QPushButton("Allow for This Chat", self)
            self.remember_button.setToolTip(
                f"Run {tool} without asking again, with any arguments, until this chat ends."
            )
            buttons.addButton(self.remember_button, QDialogButtonBox.ButtonRole.AcceptRole)
        self.deny_button.setDefault(True)
        self.deny_button.setFocus()
        self.allow_button.setAutoDefault(False)
        self.deny_button.clicked.connect(self.reject)
        self.allow_button.clicked.connect(lambda: self._finish(ConfirmAnswer.ALLOW_ONCE))
        if self.remember_button is not None:
            self.remember_button.setAutoDefault(False)
            self.remember_button.clicked.connect(lambda: self._finish(ConfirmAnswer.ALLOW_FOR_CHAT))
        layout.addWidget(buttons)
        self.resize(560, min(160 + 34 * max(len(arguments), 1), 600))

    def _finish(self, answer: ConfirmAnswer) -> None:
        self._answer = answer
        self.accept()

    def answer(self) -> ConfirmAnswer:
        """What was chosen; ``DENY`` until Allow or Allow for This Chat."""
        return self._answer

    def ask(self) -> ConfirmAnswer:
        """Show the dialog modally and return the answer."""
        self.exec()
        return self._answer


__all__ = ["ToolCallConfirmDialog", "format_argument_value", "split_tool_name"]
