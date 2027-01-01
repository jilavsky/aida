"""``PythonInterpreterField``: a Python interpreter path with a list of
the environments found on this machine and a **Test** button.

Used by the Security section and the workspace editor. **Choose ▼** opens
a menu at once (no separate arrow to find): first the environments
``aida.coding.interpreters.find_python_environments`` finds beside the one
AIDA runs under, so nobody needs to know where ``envs/<name>/bin/python``
is, and last **Browse for a File…**, a file dialog in a useful folder
(``python_browse_start``). **Test** runs the interpreter off the GUI thread
and shows its Python version and whether pyIrena imports there.
"""

from __future__ import annotations

import threading

from aida.coding.interpreters import PythonProbe, find_python_environments, probe_python
from aida.ui.qt._qt import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Signal,
)
from aida.ui.qt.forms import python_browse_start
from aida.ui.qt.rich_text import plain_text_html

#: The button that opens the environments menu, and that menu's last entry.
CHOOSE_BUTTON_TEXT = "Choose ▼"
BROWSE_ACTION_TEXT = "Browse for a File…"

#: Colour of a Test result that says the interpreter does not run.
PROBE_FAILED_COLOR = "#b00020"


class PythonInterpreterField(QWidget):
    """Line edit, Choose ▼ (found environments, then Browse for a File…),
    Test, and one line below for the Test result.

    ``path_chosen`` is emitted when the menu or the file dialog puts a path
    in the field; typing reports through ``edit``'s own signals. Choosing AIDA's
    own Python empties the field, which means the same thing.
    """

    path_chosen = Signal(str)
    #: Private: carries a PythonProbe from the Test thread to the GUI thread.
    _probe_done = Signal(object)

    def __init__(
        self, text: str = "", parent: QWidget | None = None, *, placeholder: str = ""
    ) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(text, self)
        self.edit.setPlaceholderText(placeholder or "(the Python AIDA runs under)")
        self.edit.textEdited.connect(lambda _text: self._show_result(""))
        row.addWidget(self.edit, stretch=1)

        # A split button's arrow is easy to miss on macOS, and the file
        # dialog behind the main part is the less useful choice; so any
        # click opens the menu, with the found environments first.
        self.choose_button = QToolButton(self)
        self.choose_button.setText(CHOOSE_BUTTON_TEXT)
        self.choose_button.setToolTip(
            "Pick one of the Python environments found on this computer, "
            "or browse for a Python executable."
        )
        self.choose_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        # The ▼ in the text marks the menu; the style's own indicator is a
        # second, smaller one.
        self.choose_button.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self._menu = QMenu(self.choose_button)
        self._menu.aboutToShow.connect(self._fill_menu)
        self.choose_button.setMenu(self._menu)
        row.addWidget(self.choose_button)

        self.test_button = QToolButton(self)
        self.test_button.setText("Test")
        self.test_button.setToolTip(
            "Run this Python: show its version and whether pyIrena imports."
        )
        self.test_button.clicked.connect(self.start_test)
        row.addWidget(self.test_button)
        outer.addLayout(row)

        self.result_label = QLabel("", self)
        self.result_label.setWordWrap(True)
        self.result_label.setVisible(False)
        outer.addWidget(self.result_label)
        self._probe_done.connect(self._on_probe_done)

    # --- public ------------------------------------------------------------

    def text(self) -> str:
        return self.edit.text()

    def setText(self, text: str) -> None:  # noqa: N802 - mirrors QLineEdit
        self.edit.setText(text)
        self._show_result("")

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 - Qt override
        super().setEnabled(enabled)
        for widget in (self.edit, self.choose_button, self.test_button):
            widget.setEnabled(enabled)

    def start_test(self) -> None:
        """Run the interpreter in the field on a worker thread; the result
        line updates when it answers."""
        path = self.edit.text()
        self.test_button.setEnabled(False)
        self._show_result("Testing…")
        threading.Thread(
            target=lambda: self._probe_done.emit(probe_python(path)), daemon=True
        ).start()

    # --- internals ---------------------------------------------------------

    def _choose(self, path: str) -> None:
        self.edit.setText(path)
        self._show_result("")
        self.path_chosen.emit(path)

    def _on_browse(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Python Interpreter", python_browse_start(self.edit.text())
        )
        if path:
            self._choose(path)

    def _fill_menu(self) -> None:
        self._menu.clear()
        environments = find_python_environments()
        if environments:
            self._menu.addAction("Environments found on this computer:").setEnabled(False)
        for index, environment in enumerate(environments):
            label = f"{environment.name} — {environment.path}".replace("&", "&&")
            action = self._menu.addAction(label)
            # The first entry is AIDA's own Python: an empty field means it.
            path = "" if index == 0 else environment.path
            action.triggered.connect(lambda _checked=False, p=path: self._choose(p))
        if environments:
            self._menu.addSeparator()
        self._menu.addAction(BROWSE_ACTION_TEXT).triggered.connect(self._on_browse)

    def _on_probe_done(self, probe: PythonProbe) -> None:
        self.test_button.setEnabled(self.isEnabled())
        self._show_result(probe.summary(), failed=not probe.ok)
        if probe.ok and probe.error and not probe.pyirena:
            self.result_label.setToolTip(plain_text_html(probe.error))

    def _show_result(self, text: str, *, failed: bool = False) -> None:
        self.result_label.setText(text)
        self.result_label.setToolTip("")
        self.result_label.setStyleSheet(f"color: {PROBE_FAILED_COLOR};" if failed else "")
        self.result_label.setVisible(bool(text))


__all__ = ["PythonInterpreterField"]
