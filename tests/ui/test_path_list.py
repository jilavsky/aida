"""``PathListEdit``: Add / Remove / type / paste for path lists in forms."""

from __future__ import annotations

import os

from PySide6.QtTest import QTest

from aida.ui.qt._qt import QApplication, QKeySequence, Qt
from aida.ui.qt.path_list import PathListEdit


def test_paths_round_trip_and_skip_blank_rows(qapp) -> None:
    edit = PathListEdit(["/data/one", "/data/two"])
    assert edit.paths() == ["/data/one", "/data/two"]
    edit.set_paths(["/x", "  ", ""])
    assert edit.paths() == ["/x"]


def test_add_folder_uses_the_picker_and_skips_duplicates(qapp, monkeypatch) -> None:
    edit = PathListEdit(["/data/one"])
    changes: list[None] = []
    edit.changed.connect(lambda: changes.append(None))
    monkeypatch.setattr(
        "aida.ui.qt.path_list.QFileDialog.getExistingDirectory", lambda *a, **k: "/data/new"
    )
    edit.add_folder_button.click()
    edit.add_folder_button.click()
    # Qt's "/" becomes the platform's separator (a no-op off Windows).
    assert edit.paths() == ["/data/one", os.path.normpath("/data/new")]
    assert len(changes) == 1


def test_cancelled_picker_changes_nothing(qapp, monkeypatch) -> None:
    edit = PathListEdit(["/data/one"])
    monkeypatch.setattr("aida.ui.qt.path_list.QFileDialog.getExistingDirectory", lambda *a, **k: "")
    edit.add_folder_button.click()
    assert edit.paths() == ["/data/one"]


def test_add_files_is_offered_only_when_asked_for(qapp, monkeypatch) -> None:
    assert PathListEdit().add_files_button is None
    edit = PathListEdit(allow_files=True)
    monkeypatch.setattr(
        "aida.ui.qt.path_list.QFileDialog.getOpenFileNames",
        lambda *a, **k: (["/notes/a.md", "/notes/b.md"], ""),
    )
    edit.add_files_button.click()
    assert edit.paths() == [os.path.normpath("/notes/a.md"), os.path.normpath("/notes/b.md")]


def test_type_a_path_adds_an_editable_row(qapp) -> None:
    edit = PathListEdit()
    edit.type_button.click()
    item = edit.list_widget.item(0)
    assert item.flags() & Qt.ItemFlag.ItemIsEditable
    assert edit.paths() == []  # an empty row is not a path
    item.setText("/home/{user}/data")
    assert edit.paths() == ["/home/{user}/data"]


def test_remove_drops_the_selected_rows(qapp) -> None:
    edit = PathListEdit(["/a", "/b", "/c"])
    edit.list_widget.item(1).setSelected(True)
    edit.remove_button.click()
    assert edit.paths() == ["/a", "/c"]
    edit.set_paths([])
    assert edit.remove_button.isEnabled() is False


def test_pasting_into_the_list_adds_one_row_per_line(qapp) -> None:
    edit = PathListEdit(["/a"])
    QApplication.clipboard().setText("/b\n\n/c\n/a\n")
    paste = QKeySequence(QKeySequence.StandardKey.Paste)[0]
    QTest.keyClick(edit.list_widget, paste.key(), paste.keyboardModifiers())
    assert edit.paths() == ["/a", "/b", "/c"]


def _drop(edit: PathListEdit, path) -> None:
    from aida.ui.qt._qt import QDropEvent, QMimeData, QPointF, QUrl

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    edit.list_widget.dropEvent(event)


def test_a_folders_only_list_ignores_a_dropped_file(qapp, tmp_path) -> None:
    file = tmp_path / "a.dat"
    file.write_text("x")
    edit = PathListEdit([])
    _drop(edit, file)
    assert edit.paths() == []
    _drop(edit, tmp_path)
    assert edit.paths() == [str(tmp_path)]


def test_a_list_that_allows_files_takes_a_dropped_file(qapp, tmp_path) -> None:
    file = tmp_path / "a.dat"
    file.write_text("x")
    edit = PathListEdit([], allow_files=True)
    _drop(edit, file)
    assert edit.paths() == [str(file)]


def test_native_path_keeps_a_cancelled_dialogs_empty_result(qapp, tmp_path) -> None:
    """``os.path.normpath("")`` is ``"."``; a cancelled dialog must still add
    nothing. A Qt path (``/`` separators) comes back in the platform's form."""
    from aida.ui.qt.path_list import native_path

    assert native_path("") == ""
    assert native_path(tmp_path.as_posix()) == str(tmp_path)
