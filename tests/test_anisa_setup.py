"""Tests for aida.mcp.anisa_setup — detection of Anisa's MCP server and the
one-click config it produces. The search itself is
``env_discovery.find_console_script`` (tests/test_env_discovery.py)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from aida.mcp.anisa_setup import (
    DEFAULT_GROUPS,
    DEFAULT_SERVER_NAME,
    anisa_server_config,
    anisa_version,
    find_anisa_mcp,
)
from aida.mcp.env_discovery import ScriptCandidate

SCRIPT_NAME = "anisa-mcp.exe" if os.name == "nt" else "anisa-mcp"
BIN_DIRNAME = "Scripts" if os.name == "nt" else "bin"


@pytest.fixture(autouse=True)
def _no_real_installations(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("aida.mcp.env_discovery.shutil.which", lambda _name: None)
    monkeypatch.setattr("aida.mcp.env_discovery.candidate_env_dirs", list)
    monkeypatch.setattr("aida.mcp.anisa_setup._anisa_importable", lambda: False)
    fake_bin = tmp_path / "empty-env" / BIN_DIRNAME
    fake_bin.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(fake_bin / "python"))


def test_no_installation_found_is_an_empty_list_not_an_error():
    assert find_anisa_mcp() == []


def test_finds_a_sibling_conda_environment(monkeypatch, tmp_path: Path):
    envs = tmp_path / "miniconda3" / "envs"
    script_dir = envs / "anisa" / BIN_DIRNAME
    script_dir.mkdir(parents=True)
    script = script_dir / SCRIPT_NAME
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("aida.mcp.env_discovery.candidate_env_dirs", lambda: [envs])

    candidates = find_anisa_mcp()
    assert [c.command for c in candidates] == [str(script)]
    assert "anisa" in candidates[0].source


def test_server_config_defaults():
    config = anisa_server_config(ScriptCandidate(command="anisa-mcp", source="PATH"))
    assert config.name == DEFAULT_SERVER_NAME == "anisa"
    assert config.command == "anisa-mcp" and config.args == []
    assert config.groups == list(DEFAULT_GROUPS) == ["pyirena-analysis", "anisa"]
    assert config.skills == []
    assert "ANISA_DATA_ROOT" not in config.env
    assert config.wait_on_stop is False  # fits can be left running on Stop


def test_server_config_sets_the_data_root_with_a_tilde_expanded():
    config = anisa_server_config(ScriptCandidate(command="anisa-mcp"), data_root="~/data")
    assert config.env["ANISA_DATA_ROOT"] == str(Path("~/data").expanduser())


def test_server_config_puts_the_candidates_environment_first_on_path(tmp_path: Path):
    bin_dir = tmp_path / "envs" / "anisa" / BIN_DIRNAME
    bin_dir.mkdir(parents=True)
    (bin_dir / SCRIPT_NAME).write_text("", encoding="utf-8")
    config = anisa_server_config(ScriptCandidate(command=str(bin_dir / SCRIPT_NAME)))
    entries = config.env["PATH"].split(os.pathsep)
    # The environment's own folders come first: bin/ on POSIX; on Windows
    # the prefix, then Library\bin ... Scripts, as `conda activate` does.
    prefix = bin_dir.parent
    assert str(bin_dir) in entries[:6]
    assert Path(entries[0]) in (bin_dir, prefix)


def test_server_config_custom_name_and_groups():
    config = anisa_server_config(ScriptCandidate(command="x"), name="anisa-2", groups=["g"])
    assert config.name == "anisa-2" and config.groups == ["g"]


def test_version_is_none_when_the_interpreter_cannot_be_found():
    assert anisa_version(ScriptCandidate(command="/nowhere/anisa-mcp")) is None
