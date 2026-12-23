"""``KnowledgePanel``: Update / Rebuild for the workspace's knowledge bases."""

from __future__ import annotations

from aida.ui.qt.knowledge_panel import KnowledgePanel


def test_rows_and_buttons_report_their_knowledge_base(qapp) -> None:
    panel = KnowledgePanel()
    panel.set_knowledge_bases([("usaxs-notes", 11800), ("pyirena-docs", 0)])
    updates: list[str] = []
    rebuilds: list[str] = []
    panel.update_requested.connect(updates.append)
    panel.rebuild_requested.connect(rebuilds.append)

    update_0, rebuild_0, update_1, _rebuild_1 = panel._buttons
    update_0.click()
    rebuild_0.click()
    update_1.click()
    assert updates == ["usaxs-notes", "pyirena-docs"]
    assert rebuilds == ["usaxs-notes"]
    assert panel.names == ["usaxs-notes", "pyirena-docs"]
    assert panel.summary() == "2 knowledge bases"
    assert panel._empty_label.isHidden()


def test_busy_disables_every_button(qapp) -> None:
    panel = KnowledgePanel()
    panel.set_knowledge_bases([("usaxs-notes", 10)])
    panel.set_busy(True, "Updating usaxs-notes…")
    assert all(not button.isEnabled() for button in panel._buttons)
    assert panel.summary() == "building…"
    assert panel._status_label.text() == "Updating usaxs-notes…"
    panel.set_busy(False, "done")
    assert all(button.isEnabled() for button in panel._buttons)


def test_empty_workspace_says_where_to_add_one(qapp) -> None:
    panel = KnowledgePanel()
    panel.set_knowledge_bases([])
    assert not panel._empty_label.isHidden()
    assert panel.summary() == "none"


def test_busy_panel_shows_progress_and_offers_cancel(qapp) -> None:
    panel = KnowledgePanel()
    panel.set_knowledge_bases([("notes", 0)])
    cancelled: list[bool] = []
    panel.cancel_requested.connect(lambda: cancelled.append(True))
    panel.set_busy(True, "Updating notes…")
    assert panel._cancel_button.isVisibleTo(panel)
    panel.set_progress(12, 340)
    assert panel._status_label.text() == "Updating notes… 12 of 340 files"
    panel._cancel_button.click()
    assert cancelled == [True]
    assert panel._cancel_button.isEnabled() is False
    panel.set_busy(False, "done")
    assert not panel._cancel_button.isVisibleTo(panel)
