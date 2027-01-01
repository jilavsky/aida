"""``aida.core.renames``: renaming a provider profile, an MCP server or an
MCP group rewrites every reference, and the reference scans Remove uses."""

from __future__ import annotations

from pathlib import Path

import pytest

from aida.config.settings import (
    McpServerConfig,
    ProviderProfile,
    ScheduleEntry,
    WorkflowConfig,
    WorkspaceConfig,
    load_app_config,
    load_mcp_config,
    load_providers_config,
    load_schedules_config,
    load_settings,
    load_workflow,
    load_workspaces_config,
    save_workflow,
)
from aida.config.store import ConfigStore
from aida.core import renames
from aida.core.renames import (
    RenameError,
    group_references,
    profile_references,
    rename_mcp_group,
    rename_profile,
    rename_server,
    server_references,
)


@pytest.fixture
def setup(tmp_path: Path):
    settings = load_settings(tmp_path)
    store = ConfigStore(settings, base_dir=tmp_path)
    s = store.settings
    s.providers.profiles = {
        "first": ProviderProfile(name="first", model="a"),
        "argo": ProviderProfile(name="argo", model="claude"),
        "last": ProviderProfile(name="last", model="z"),
    }
    store.save("providers")
    s.mcp.servers = {
        "pyirena": McpServerConfig(
            name="pyirena", command="/x", groups=["analysis", "solo"], skills=["pyirena-usage"]
        ),
        "bait": McpServerConfig(name="bait", command="/y", groups=["analysis", "beamline"]),
    }
    store.save("mcp")
    s.workspaces.workspaces = {
        "saxs": WorkspaceConfig(name="saxs", profile="argo", mcp_group="analysis"),
        "solo-ws": WorkspaceConfig(name="solo-ws", profile="first", mcp_group="solo"),
    }
    store.save("workspaces")
    s.schedules.schedules = {
        "nightly": ScheduleEntry(
            name="nightly", workflow="report", preapproved_tools=["pyirena__fit", "bait__caget"]
        )
    }
    store.save("schedules")
    store.update_app(
        {
            "ocr_profile": "argo",
            "last_profile_name": "argo",
            "tool_result_char_caps": {"pyirena__*": 5000, "web*": 100},
        }
    )
    workflows = tmp_path / "workflows"
    save_workflow(
        WorkflowConfig(
            name="report",
            profile="argo",
            mcp_group="analysis",
            preapproved_tools=["pyirena__plot"],
        ),
        workflows,
    )
    return store, tmp_path, workflows


# --- provider profiles ----------------------------------------------------------


def test_rename_profile_rewrites_every_reference(setup):
    store, base, workflows = setup
    result = rename_profile(store, "argo", "argo-claude", workflows_dir=workflows)
    assert result.failed == []
    profiles = load_providers_config(base).profiles
    assert list(profiles) == ["first", "argo-claude", "last"]  # same place in the list
    assert (
        profiles["argo-claude"].name == "argo-claude" and profiles["argo-claude"].model == "claude"
    )
    assert load_workspaces_config(base).workspaces["saxs"].profile == "argo-claude"
    assert load_workspaces_config(base).workspaces["solo-ws"].profile == "first"
    app = load_app_config(base)
    assert app.ocr_profile == "argo-claude" and app.last_profile_name == "argo-claude"
    assert load_workflow("report", workflows).profile == "argo-claude"
    assert [str(r) for r in result.references] == [
        "workspace saxs (profile)",
        "Settings (page conversion profile)",
        "workflow report (profile)",
    ]
    assert store.settings.app.last_profile_name == "argo-claude"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("nope", "x", "no provider profile named"),
        ("argo", "first", "already exists"),
        ("argo", "  ", "needs a name"),
        ("argo", "argo", "already named"),
    ],
)
def test_rename_profile_refuses_bad_names(setup, old, new, message):
    store, _base, workflows = setup
    with pytest.raises(RenameError, match=message):
        rename_profile(store, old, new, workflows_dir=workflows)


def test_profile_references_for_remove(setup):
    store, _base, workflows = setup
    refs = [str(r) for r in profile_references(store, "argo", workflows_dir=workflows)]
    assert refs == [
        "workspace saxs (profile)",
        "workflow report (profile)",
        "Settings (page conversion profile)",
    ]
    assert profile_references(store, "last", workflows_dir=workflows) == []


# --- MCP servers ----------------------------------------------------------------


def test_rename_server_rewrites_tool_names_and_keeps_its_settings(setup):
    store, base, workflows = setup
    result = rename_server(store, "pyirena", "pyirena-mcp", workflows_dir=workflows)
    assert result.failed == []
    servers = load_mcp_config(base).servers
    assert list(servers) == ["pyirena-mcp", "bait"]
    moved = servers["pyirena-mcp"]
    assert moved.name == "pyirena-mcp" and moved.groups == ["analysis", "solo"]
    assert moved.skills == ["pyirena-usage"]
    schedule = load_schedules_config(base).schedules["nightly"]
    assert schedule.preapproved_tools == ["pyirena-mcp__fit", "bait__caget"]
    assert load_workflow("report", workflows).preapproved_tools == ["pyirena-mcp__plot"]
    assert load_app_config(base).tool_result_char_caps == {"pyirena-mcp__*": 5000, "web*": 100}
    assert len(result.references) == 3


def test_a_server_name_that_sanitizes_the_same_keeps_its_tool_names(setup):
    """pyirena and pyirena. both give tools named pyirena_..."""
    store, base, workflows = setup
    rename_server(store, "bait", "bait.", workflows_dir=workflows)
    assert "bait." in load_mcp_config(base).servers
    assert "bait__caget" in load_schedules_config(base).schedules["nightly"].preapproved_tools or (
        renames.tool_name_prefix("bait.") != renames.tool_name_prefix("bait")
    )


def test_rename_server_refuses_a_taken_name(setup):
    store, _base, workflows = setup
    with pytest.raises(RenameError, match="already exists"):
        rename_server(store, "pyirena", "bait", workflows_dir=workflows)


def test_server_references_include_groups_it_alone_serves(setup):
    store, _base, workflows = setup
    refs = [str(r) for r in server_references(store, "pyirena", workflows_dir=workflows)]
    assert "schedule nightly (pre-approved tool pyirena__fit)" in refs
    assert "workflow report (pre-approved tool pyirena__plot)" in refs
    assert "Settings (tool result limit pyirena__*)" in refs
    # solo has only pyirena; analysis also has bait, so it is not listed.
    assert "workspace solo-ws (MCP group solo, only this server)" in refs
    assert not any("analysis" in ref for ref in refs)


# --- MCP groups -----------------------------------------------------------------


def test_rename_group_rewrites_servers_workspaces_and_workflows(setup):
    """The bug this fixes: a group rename used to leave workspaces on the
    old name, with no tools."""
    store, base, workflows = setup
    result = rename_mcp_group(store, "analysis", "saxs-analysis", workflows_dir=workflows)
    assert result.failed == []
    servers = load_mcp_config(base).servers
    assert servers["pyirena"].groups == ["saxs-analysis", "solo"]
    assert servers["bait"].groups == ["saxs-analysis", "beamline"]
    assert load_workspaces_config(base).workspaces["saxs"].mcp_group == "saxs-analysis"
    assert load_workflow("report", workflows).mcp_group == "saxs-analysis"
    assert [str(r) for r in result.references] == [
        "workspace saxs (MCP group)",
        "workflow report (MCP group)",
    ]


def test_renaming_a_group_onto_another_merges_them(setup):
    store, base, workflows = setup
    rename_mcp_group(store, "solo", "analysis", workflows_dir=workflows)
    assert load_mcp_config(base).servers["pyirena"].groups == ["analysis"]
    assert load_workspaces_config(base).workspaces["solo-ws"].mcp_group == "analysis"


@pytest.mark.parametrize(("old", "new"), [("nope", "x"), ("analysis", "none"), ("analysis", "")])
def test_rename_group_refuses_bad_names(setup, old, new):
    store, _base, workflows = setup
    with pytest.raises(RenameError):
        rename_mcp_group(store, old, new, workflows_dir=workflows)


def test_group_references(setup):
    store, _base, workflows = setup
    refs = [str(r) for r in group_references(store, "analysis", workflows_dir=workflows)]
    assert refs == ["workspace saxs (MCP group)", "workflow report (MCP group)"]


# --- failures are reported, the rest still happens ------------------------------


def test_a_workflow_that_cannot_be_written_is_reported(setup, monkeypatch):
    store, base, workflows = setup

    def _fail(*_args, **_kwargs):
        raise OSError("read-only folder")

    monkeypatch.setattr(renames, "save_workflow", _fail)
    result = rename_profile(store, "argo", "argo-claude", workflows_dir=workflows)
    assert result.failed == ["workflow report: read-only folder"]
    assert load_workspaces_config(base).workspaces["saxs"].profile == "argo-claude"
