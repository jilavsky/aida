"""Configuration dialogs reopen at the size they were closed at."""

from __future__ import annotations

import pytest

from aida.ui.qt._qt import QDialog
from aida.ui.qt.window_state import DialogSizeMemory, dialog_sizes, remember_dialog_size


class _SampleDialog(QDialog):
    pass


@pytest.fixture
def memory():
    store: dict[str, list[int]] = {}
    saves: list[dict[str, list[int]]] = []
    dialog_sizes.attach(lambda: store, lambda _key, _size: saves.append(dict(store)))
    yield store, saves
    dialog_sizes.detach()


def test_first_open_uses_the_default_size(qapp, memory) -> None:
    dialog = _SampleDialog()
    remember_dialog_size(dialog, 610, 410)
    assert (dialog.width(), dialog.height()) == (610, 410)


def test_closing_records_the_size_and_reopening_uses_it(qapp, memory) -> None:
    store, saves = memory
    dialog = _SampleDialog()
    remember_dialog_size(dialog, 610, 410)
    dialog.resize(700, 450)
    dialog.reject()
    assert store == {"_SampleDialog": [700, 450]}
    assert len(saves) == 1

    again = _SampleDialog()
    remember_dialog_size(again, 610, 410)
    assert (again.width(), again.height()) == (700, 450)


def test_closing_at_the_same_size_does_not_save(qapp, memory) -> None:
    store, saves = memory
    store["_SampleDialog"] = [610, 410]
    dialog = _SampleDialog()
    remember_dialog_size(dialog, 500, 300)
    dialog.accept()
    assert saves == []


def test_a_saved_size_never_exceeds_the_screen(qapp, memory) -> None:
    store, _saves = memory
    store["_SampleDialog"] = [100_000, 100_000]
    dialog = _SampleDialog()
    remember_dialog_size(dialog, 500, 300)
    available = dialog.screen().availableGeometry()
    assert dialog.width() <= available.width()
    assert dialog.height() <= available.height()


def test_unattached_memory_records_nothing(qapp) -> None:
    unattached = DialogSizeMemory()
    dialog = _SampleDialog()
    unattached.apply(dialog, dialog.sizeHint().expandedTo(dialog.minimumSize()))
    dialog.reject()  # must not raise
