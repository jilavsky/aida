"""``ToolCallConfirmDialog``: an MCP tool marked "confirm before run"."""

from __future__ import annotations

from aida.core.confirmation import ConfirmAnswer, ConfirmationRequest
from aida.ui.qt._qt import QLabel, Qt
from aida.ui.qt.tool_confirm_dialog import (
    ToolCallConfirmDialog,
    format_argument_value,
    split_tool_name,
)


def _request(arguments, path="bait__caput") -> ConfirmationRequest:
    return ConfirmationRequest(
        action="tool_call",
        path=path,
        detail=f"Run {path}({arguments})?",
        remember_scope=path,
        arguments=arguments,
    )


def _rows(dialog: ToolCallConfirmDialog) -> list[tuple[str, str]]:
    table = dialog.table
    return [(table.item(r, 0).text(), table.item(r, 1).text()) for r in range(table.rowCount())]


def test_values_read_as_values_not_as_python():
    assert format_argument_value("12ID:shutter") == "12ID:shutter"  # no quotes
    assert format_argument_value(1) == "1"
    assert format_argument_value(2.5) == "2.5"
    assert format_argument_value(True) == "true"
    assert format_argument_value(None) == "null"
    assert format_argument_value({"a": [1, 2]}) == '{"a": [1, 2]}'
    assert format_argument_value(object()).startswith("<object")


def test_split_tool_name():
    assert split_tool_name("bait__caput") == ("bait", "caput")
    assert split_tool_name("caput") == ("", "caput")


def test_one_row_per_argument_with_the_tool_as_heading(qapp):
    dialog = ToolCallConfirmDialog(_request({"pv": "12ID:shutter", "value": 1}), rememberable=True)
    assert _rows(dialog) == [("pv", "12ID:shutter"), ("value", "1")]
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Run caput?" in texts
    assert any('MCP server "bait"' in text for text in texts)
    value_font = dialog.table.item(0, 1).font()
    assert value_font.bold()
    assert value_font.pointSizeF() > dialog.table.item(0, 0).font().pointSizeF()


def test_markup_in_an_argument_is_shown_not_rendered(qapp):
    """The arguments come from the model; a tag must not hide the PV or
    the value. Table cells are plain text, and so is every label."""
    note = 'read ring status <span style="font-size:1px; color:transparent">'
    dialog = ToolCallConfirmDialog(
        _request({"note": note, "pv": "12ID:shutter"}), rememberable=True
    )
    assert _rows(dialog)[0] == ("note", note)
    assert all(
        label.textFormat() == Qt.TextFormat.PlainText
        for label in dialog.findChildren(QLabel)
        if label.text().startswith(("Run ", "On the MCP"))
    )


def test_deny_is_the_default_and_what_closing_means(qapp):
    dialog = ToolCallConfirmDialog(_request({"value": 1}), rememberable=True)
    assert dialog.deny_button.isDefault()
    assert dialog.answer() is ConfirmAnswer.DENY
    dialog.reject()
    assert dialog.answer() is ConfirmAnswer.DENY


def test_allow_and_allow_for_this_chat(qapp):
    dialog = ToolCallConfirmDialog(_request({"value": 1}), rememberable=True)
    dialog.allow_button.click()
    assert dialog.answer() is ConfirmAnswer.ALLOW_ONCE

    dialog = ToolCallConfirmDialog(_request({"value": 1}), rememberable=True)
    dialog.remember_button.click()
    assert dialog.answer() is ConfirmAnswer.ALLOW_FOR_CHAT


def test_no_remember_button_when_the_request_cannot_be_remembered(qapp):
    dialog = ToolCallConfirmDialog(_request({"value": 1}), rememberable=False)
    assert dialog.remember_button is None


def test_a_call_without_arguments_says_so(qapp):
    dialog = ToolCallConfirmDialog(_request({}), rememberable=True)
    assert dialog.table.isHidden()
    assert "No arguments." in [label.text() for label in dialog.findChildren(QLabel)]
