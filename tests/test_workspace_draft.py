"""``aida.ui.workspace_draft.WorkspaceDraft``, without a window: one store
is this window, a second store on the same folder is another window."""

from __future__ import annotations

from pathlib import Path

import pytest

from aida.config.settings import (
    QuickTask,
    WorkspaceConfig,
    load_settings,
    load_workspaces_config,
    save_workspaces_config,
)
from aida.config.store import ConfigStore
from aida.ui.workspace_draft import (
    PANEL_WORKSPACE_FIELDS,
    SessionUpdates,
    WorkspaceDraft,
    WorkspaceGoneError,
    panel_field_labels,
    panel_fields_differ,
)


def _setup(tmp_path: Path, **fields) -> tuple[WorkspaceDraft, ConfigStore]:
    load_settings(tmp_path)
    cfg = load_workspaces_config(tmp_path)
    cfg.workspaces["ws"] = WorkspaceConfig(name="ws", safety="confirm", **fields)
    cfg.workspaces["other"] = WorkspaceConfig(
        name="other", source_folders=["/data/b", "/data/{user}"], target_folder="/out/b"
    )
    save_workspaces_config(cfg, tmp_path)
    mine = ConfigStore(base_dir=tmp_path)
    draft = WorkspaceDraft(mine)
    draft.load(mine.settings.workspaces.workspaces["ws"])
    return draft, ConfigStore(base_dir=tmp_path)


def _on_disk(tmp_path: Path) -> WorkspaceConfig:
    return load_workspaces_config(tmp_path).workspaces["ws"]


def test_load_keeps_separate_copies(tmp_path: Path):
    draft, _other = _setup(tmp_path)
    assert draft.name == "ws"
    draft.draft.target_folder = "/t"
    assert draft.baseline.target_folder is None
    assert draft.saved().target_folder is None
    draft.load(None)
    assert draft.name is None and draft.saved() is None


def test_save_fields_writes_only_those_and_updates_the_draft(tmp_path: Path):
    draft, other = _setup(tmp_path)
    other.update_workspace("ws", {"notes": "theirs"})
    draft.draft.target_folder = "/unsaved"
    draft.save_fields({"source_folders": ["/in"]})
    saved = _on_disk(tmp_path)
    assert saved.source_folders == ["/in"] and saved.notes == "theirs"
    assert saved.target_folder is None  # unsaved edit stays unsaved
    assert draft.draft.source_folders == ["/in"] and draft.baseline.source_folders == ["/in"]


def test_save_fields_without_an_active_workspace_raises(tmp_path: Path):
    draft, _other = _setup(tmp_path)
    draft.load(None)
    with pytest.raises(WorkspaceGoneError):
        draft.save_fields({"notes": "x"})


def test_quick_tasks_added_in_two_windows_are_both_kept(tmp_path: Path):
    draft, other = _setup(tmp_path, quick_tasks=[QuickTask("A", "a")])
    other.update_workspace("ws", {"quick_tasks": [QuickTask("A", "a"), QuickTask("B", "b")]})
    saved = draft.save_quick_tasks([QuickTask("A", "a"), QuickTask("C", "c")])
    assert [t.name for t in saved] == ["A", "B", "C"]
    assert [t.name for t in _on_disk(tmp_path).quick_tasks] == ["A", "B", "C"]


def test_save_skills_reports_the_ones_another_window_added(tmp_path: Path):
    draft, other = _setup(tmp_path, skills=["a"])
    other.update_workspace("ws", {"skills": ["a", "b"]})
    assert draft.save_skills(["a", "c"]) == ["b"]
    assert _on_disk(tmp_path).skills == ["a", "b", "c"]


def test_notes_changed_only_here_are_saved(tmp_path: Path):
    draft, _other = _setup(tmp_path, notes="start")
    assert draft.save_notes("mine") is None
    assert _on_disk(tmp_path).notes == "mine" and draft.draft.notes == "mine"


def test_notes_changed_in_both_windows_return_the_other_text(tmp_path: Path):
    draft, other = _setup(tmp_path, notes="start")
    other.update_workspace("ws", {"notes": "theirs"})
    assert draft.save_notes("mine") == "theirs"
    assert _on_disk(tmp_path).notes == "theirs"
    draft.keep_notes("mine")
    assert _on_disk(tmp_path).notes == "mine"


def test_accepting_the_other_notes_updates_the_draft_only(tmp_path: Path):
    draft, other = _setup(tmp_path, notes="start")
    other.update_workspace("ws", {"notes": "theirs"})
    draft.save_notes("mine")
    draft.accept_notes("theirs")
    assert draft.draft.notes == "theirs"


def test_always_allow_saves_one_pattern_and_keeps_other_edits_unsaved(tmp_path: Path):
    draft, _other = _setup(tmp_path, command_allowlist=["git status"])
    draft.draft.command_allowlist = ["git status", "ls *"]  # unsaved edit
    assert draft.add_allowed_command("pwd") is True
    assert _on_disk(tmp_path).command_allowlist == ["git status", "pwd"]
    assert draft.draft.command_allowlist == ["git status", "ls *", "pwd"]
    assert draft.baseline.command_allowlist == ["git status", "pwd"]


def test_always_allow_on_a_removed_workspace_changes_only_the_draft(tmp_path: Path):
    draft, other = _setup(tmp_path)
    other.delete_workspace("ws")
    assert draft.add_allowed_command("pwd") is False
    assert draft.draft.command_allowlist == ["pwd"]
    assert "ws" not in load_workspaces_config(tmp_path).workspaces


def test_save_panel_fields_keeps_what_another_window_saved(tmp_path: Path):
    draft, other = _setup(tmp_path)
    other.update_workspace("ws", {"python_interpreter": "/opt/py", "notes": "n"})
    draft.draft.target_folder = "/mine"
    asked = []
    result = draft.save_panel_fields(lambda fields: asked.append(fields))
    assert asked == []
    saved = _on_disk(tmp_path)
    assert saved.target_folder == "/mine" and saved.python_interpreter == "/opt/py"
    assert result.taken_in == ["python_interpreter"]
    assert draft.draft.python_interpreter == "/opt/py"
    assert not panel_fields_differ(draft.draft, draft.baseline)


@pytest.mark.parametrize(("answer", "expected"), [(True, "/mine"), (False, "/theirs")])
def test_a_panel_field_changed_in_both_places_is_asked_about(tmp_path, answer, expected):
    draft, other = _setup(tmp_path)
    other.update_workspace("ws", {"target_folder": "/theirs"})
    draft.draft.target_folder = "/mine"
    asked = []

    def ask(fields):
        asked.append(fields)
        return answer

    draft.save_panel_fields(ask)
    assert asked == [["target_folder"]]
    assert _on_disk(tmp_path).target_folder == expected


def test_cancelling_the_panel_save_question_writes_nothing(tmp_path: Path):
    draft, other = _setup(tmp_path)
    other.update_workspace("ws", {"target_folder": "/theirs"})
    draft.draft.target_folder = "/mine"
    assert draft.save_panel_fields(lambda fields: None) is None
    assert _on_disk(tmp_path).target_folder == "/theirs"
    assert draft.draft.target_folder == "/mine"


def test_take_in_keeps_unsaved_panel_edits_the_save_left_alone(tmp_path: Path):
    draft, other = _setup(tmp_path)
    draft.draft.target_folder = "/mine"  # unsaved panel edit
    other.update_workspace("ws", {"safety": "relaxed", "notes": "n"})
    draft._store.reload_changed()
    result = draft.take_in_saved(lambda fields: pytest.fail("nothing to ask"))
    assert result.current.target_folder == "/mine"
    assert result.current.safety == "relaxed" and result.current.notes == "n"
    assert result.unsaved is True
    assert SessionUpdates.between(result.previous, result.current) == SessionUpdates(
        folders=False, coding=False, safety=True
    )


@pytest.mark.parametrize(("keep", "expected"), [(True, "/mine"), (False, "/theirs")])
def test_take_in_asks_about_a_field_both_changed(tmp_path, keep, expected):
    draft, other = _setup(tmp_path)
    draft.draft.target_folder = "/mine"
    other.update_workspace("ws", {"target_folder": "/theirs"})
    draft._store.reload_changed()
    asked = []

    def keep_mine(fields):
        asked.append(fields)
        return keep

    result = draft.take_in_saved(keep_mine)
    assert asked == [["target_folder"]]
    assert result.current.target_folder == expected


def test_take_in_of_a_removed_workspace_does_nothing(tmp_path: Path):
    draft, other = _setup(tmp_path)
    other.delete_workspace("ws")
    draft._store.reload_changed()
    assert draft.take_in_saved(lambda fields: True) is None
    assert draft.draft is not None  # the chat keeps running as it is


def test_session_updates_name_what_changed():
    a = WorkspaceConfig(name="w")
    b = WorkspaceConfig(name="w", source_folders=["/x"], command_allowlist=["ls"])
    assert SessionUpdates.between(a, b) == SessionUpdates(folders=True, coding=True)
    assert SessionUpdates.between(a, a) == SessionUpdates()


def test_folders_used_elsewhere_leave_out_this_workspace_and_user_paths(tmp_path: Path):
    draft, _other = _setup(tmp_path, source_folders=["/data/mine"])
    assert draft.folders_used_elsewhere() == ["/data/b", "/out/b"]


def test_labels_name_the_panel_fields():
    assert panel_field_labels(["target_folder", "safety"]) == "target folder, safety mode"
    assert "notes" not in PANEL_WORKSPACE_FIELDS
