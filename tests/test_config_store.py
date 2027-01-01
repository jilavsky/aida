"""``aida.config.store``: the three-way merge, and ``ConfigStore`` as two
windows sharing one ``~/.aida`` use it (two stores on one folder)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from aida.config.settings import (
    McpServerConfig,
    WorkspaceConfig,
    load_mcp_config,
    load_settings,
    load_workspaces_config,
    save_workspaces_config,
)
from aida.config.store import MISSING, WINDOW_STATE_FIELDS, ConfigStore, merge3

# --- merge3 ------------------------------------------------------------------


@dataclass
class _Entry:
    name: str = ""
    value: int = 0
    tags: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)


def test_a_change_on_one_side_wins():
    assert merge3(1, 2, 1) == (2, [])
    assert merge3(1, 1, 3) == (3, [])
    assert merge3(1, 4, 4) == (4, [])


def test_a_scalar_changed_differently_on_both_sides_is_a_conflict():
    assert merge3(1, 2, 3) == (3, [""])
    assert merge3(1, 2, 3, prefer="mine") == (2, [""])


def test_mapping_entries_added_and_removed_on_either_side():
    base = {"a": 1, "b": 2}
    mine = {"a": 1, "b": 2, "c": 3}  # added c
    theirs = {"a": 1}  # removed b
    assert merge3(base, mine, theirs) == ({"a": 1, "c": 3}, [])


def test_removing_an_entry_the_other_side_changed_is_a_conflict():
    merged, conflicts = merge3({"a": 1}, {}, {"a": 2})
    assert conflicts == ["a"] and merged == {"a": 2}
    merged, conflicts = merge3({"a": 1}, {}, {"a": 2}, prefer="mine")
    assert merged == {}


def test_dataclasses_merge_field_by_field():
    base = _Entry("x", 1, ["a"], {"K": "1"})
    mine = _Entry("x", 2, ["a", "b"], {"K": "1"})
    theirs = _Entry("x", 1, [], {"K": "1", "L": "2"})
    merged, conflicts = merge3(base, mine, theirs)
    assert conflicts == []
    assert merged == _Entry("x", 2, ["b"], {"K": "1", "L": "2"})


def test_conflict_paths_name_the_field():
    base = {"w1": _Entry("w1", 1)}
    merged, conflicts = merge3(base, {"w1": _Entry("w1", 2)}, {"w1": _Entry("w1", 3)})
    assert conflicts == ["w1/value"]
    assert merged["w1"].value == 3


def test_the_same_entry_added_on_both_sides_merges_where_it_agrees():
    merged, conflicts = merge3({}, {"n": _Entry("n", 1, ["a"])}, {"n": _Entry("n", 2, ["b"])})
    assert conflicts == ["n/value"]
    assert merged["n"].tags == ["b", "a"]


def test_merge_results_share_nothing_with_the_inputs():
    mine = {"a": [1]}
    merged, _ = merge3({}, mine, {})
    merged["a"].append(2)
    assert mine == {"a": [1]}


def test_missing_is_a_single_marker():
    assert repr(MISSING) == "<missing>"
    with pytest.raises(ValueError):
        merge3(1, 2, 3, prefer="nobody")


# --- ConfigStore: two windows on one folder ----------------------------------


def _two_windows(tmp_path: Path) -> tuple[ConfigStore, ConfigStore]:
    load_settings(tmp_path)  # writes the default files
    return ConfigStore(base_dir=tmp_path), ConfigStore(base_dir=tmp_path)


def _with_workspaces(tmp_path: Path, *names: str) -> None:
    cfg = load_workspaces_config(tmp_path)
    for name in names:
        cfg.workspaces[name] = WorkspaceConfig(name=name, safety="relaxed")
    save_workspaces_config(cfg, tmp_path)


def test_two_windows_adding_different_servers_keep_both(tmp_path: Path):
    a, b = _two_windows(tmp_path)
    a.settings.mcp.servers["x"] = McpServerConfig(name="x", command="/x")
    assert a.save("mcp").saved
    b.settings.mcp.servers["y"] = McpServerConfig(name="y", command="/y")  # b's copy is stale
    assert b.save("mcp").saved
    assert set(load_mcp_config(tmp_path).servers) == {"x", "y"}
    assert set(b.settings.mcp.servers) == {"x", "y"}


def test_editing_one_workspace_does_not_undo_another_windows_change(tmp_path: Path):
    """R1: window B set w2 to confirm and wrote notes; window A edited w1
    from its older copy. w2 must keep B's changes."""
    _with_workspaces(tmp_path, "w1", "w2")
    a, b = _two_windows(tmp_path)
    b.settings.workspaces.workspaces["w2"].safety = "confirm"
    b.settings.workspaces.workspaces["w2"].notes = "beamtime plan"
    assert b.save("workspaces").saved

    a.settings.workspaces.workspaces["w1"].target_folder = "/data/out"
    assert a.save("workspaces").saved
    saved = load_workspaces_config(tmp_path).workspaces
    assert saved["w2"].safety == "confirm" and saved["w2"].notes == "beamtime plan"
    assert saved["w1"].target_folder == "/data/out"


def test_two_windows_changing_the_same_field_get_a_conflict(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, b = _two_windows(tmp_path)
    a.settings.workspaces.workspaces["w1"].notes = "from A"
    a.save("workspaces")

    b.settings.workspaces.workspaces["w1"].notes = "from B"
    result = b.save("workspaces")
    assert not result.saved and result.conflicts == ["workspaces/w1/notes"]
    assert load_workspaces_config(tmp_path).workspaces["w1"].notes == "from A"
    # B's edit is kept in memory, for the question about it.
    assert b.settings.workspaces.workspaces["w1"].notes == "from B"

    assert b.save("workspaces", prefer="mine").saved
    assert load_workspaces_config(tmp_path).workspaces["w1"].notes == "from B"


def test_prefer_theirs_keeps_the_other_windows_value(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, b = _two_windows(tmp_path)
    a.settings.workspaces.workspaces["w1"].notes = "from A"
    a.save("workspaces")
    b.settings.workspaces.workspaces["w1"].notes = "from B"
    b.settings.workspaces.workspaces["w1"].target_folder = "/b"
    assert b.save("workspaces", prefer="theirs").saved
    saved = load_workspaces_config(tmp_path).workspaces["w1"]
    assert saved.notes == "from A" and saved.target_folder == "/b"
    assert b.settings.workspaces.workspaces["w1"].notes == "from A"


def test_reload_takes_in_what_another_window_saved(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, b = _two_windows(tmp_path)
    seen: list[set[str]] = []
    b.on_external_change = seen.append
    a.update_workspace("w1", {"notes": "new"})

    assert b.reload_changed() == {"workspaces"}
    assert b.settings.workspaces.workspaces["w1"].notes == "new"
    assert seen == [{"workspaces"}]
    assert b.reload_changed() == set()


def test_a_windows_own_writes_are_not_changes_made_elsewhere(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, _b = _two_windows(tmp_path)
    seen: list[set[str]] = []
    a.on_external_change = seen.append
    a.update_workspace("w1", {"notes": "mine"})
    a.settings.mcp.servers["x"] = McpServerConfig(name="x", command="/x")
    a.save("mcp")
    assert a.reload_changed() == set()
    assert seen == []


def test_a_save_that_merged_changes_made_elsewhere_reports_them(tmp_path: Path):
    _with_workspaces(tmp_path, "w1", "w2")
    a, b = _two_windows(tmp_path)
    seen: list[set[str]] = []
    b.on_external_change = seen.append
    a.update_workspace("w1", {"notes": "A"})
    b.update_workspace("w2", {"notes": "B"})
    assert seen == [{"workspaces"}]
    assert b.settings.workspaces.workspaces["w1"].notes == "A"


def test_reloading_config_yaml_keeps_this_windows_own_state(tmp_path: Path):
    a, b = _two_windows(tmp_path)
    b.settings.app.active_user = "Eva"
    b.settings.app.splitter_sizes = [100, 200, 300]
    a.update_app({"active_user": "Jan", "command_allowlist": ["git status"], "font_size": 14})

    assert b.reload_changed() == {"app"}
    assert b.settings.app.command_allowlist == ["git status"]
    assert b.settings.app.font_size == 14
    assert b.settings.app.active_user == "Eva"
    assert b.settings.app.splitter_sizes == [100, 200, 300]
    assert "active_user" in WINDOW_STATE_FIELDS


def test_update_workspace_writes_only_its_fields(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, b = _two_windows(tmp_path)
    a.update_workspace("w1", {"notes": "A"})
    written = b.update_workspace("w1", {"target_folder": "/t"})
    assert written.notes == "A" and written.target_folder == "/t"
    with pytest.raises(KeyError):
        b.update_workspace("w1", {"not_a_field": 1})
    with pytest.raises(KeyError):
        b.update_workspace("nope", {"notes": "x"})
    created = b.update_workspace("new", {"notes": "n"}, if_missing=WorkspaceConfig(name="tmpl"))
    assert created.name == "new" and created.notes == "n"


def test_update_app_merges_dict_entries(tmp_path: Path):
    a, b = _two_windows(tmp_path)
    a.update_app(dict_entries={"dialog_sizes": {"Settings": [600, 400]}})
    saved = b.update_app(dict_entries={"dialog_sizes": {"MCP": [800, 600]}})
    assert saved.dialog_sizes == {"Settings": [600, 400], "MCP": [800, 600]}
    with pytest.raises(KeyError):
        b.update_app({"bogus": 1})


def test_delete_workspace_keeps_the_others(tmp_path: Path):
    _with_workspaces(tmp_path, "w1", "w2")
    a, b = _two_windows(tmp_path)
    a.update_workspace("w2", {"notes": "keep"})
    b.delete_workspace("w1")
    saved = load_workspaces_config(tmp_path).workspaces
    assert set(saved) == {"w2"} and saved["w2"].notes == "keep"
    b.delete_workspace("w1")  # gone already: nothing to do


def test_a_store_made_from_a_stale_copy_reads_the_files_first(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    stale = load_settings(tmp_path)
    a = ConfigStore(base_dir=tmp_path)
    a.update_workspace("w1", {"notes": "saved elsewhere"})

    dialog_store = ConfigStore(stale, base_dir=tmp_path, known=False)
    assert dialog_store.refresh("workspaces") is True
    assert stale.workspaces.workspaces["w1"].notes == "saved elsewhere"


def test_an_unreadable_file_on_reload_keeps_the_loaded_copy(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, _b = _two_windows(tmp_path)
    (tmp_path / "workspaces.yaml").write_text("workspaces: [unclosed\n")
    assert a.reload_changed() == set()
    assert "w1" in a.settings.workspaces.workspaces


def test_changed_on_disk_lists_files_without_reading_them(tmp_path: Path):
    a, b = _two_windows(tmp_path)
    a.update_app({"font_size": 13})
    assert b.changed_on_disk() == ["app"]
    assert b.settings.app.font_size != 13


def test_an_unsaved_edit_in_memory_survives_writes_and_reloads(tmp_path: Path):
    """The baseline is the file; what the copy in memory holds beyond it is
    this side's own edit, kept until it is saved or replaced."""
    a, b = _two_windows(tmp_path)
    b.settings.app.auto_title_conversations = False  # not saved
    b.update_app({"font_size": 13})
    assert b.settings.app.auto_title_conversations is False
    a.update_app({"log_level": "DEBUG"})
    b.reload_changed()
    assert b.settings.app.auto_title_conversations is False
    assert b.settings.app.log_level == "DEBUG"


def test_a_whole_file_save_makes_the_copy_what_was_written(tmp_path: Path):
    _with_workspaces(tmp_path, "w1")
    a, b = _two_windows(tmp_path)
    a.settings.workspaces.workspaces["w1"].notes = "A"
    a.save("workspaces")
    b.settings.workspaces.workspaces["w1"].notes = "B"
    b.save("workspaces", prefer="theirs")
    assert b.settings.workspaces.workspaces["w1"].notes == "A"


def test_writing_a_window_state_field_keeps_the_written_value(tmp_path: Path):
    """Window state is kept from memory on reloads, but a field this window
    just wrote is its own value."""
    a, _b = _two_windows(tmp_path)
    a.update_app({"last_profile_name": "argo"})
    assert a.settings.app.last_profile_name == "argo"
