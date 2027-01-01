"""Tests for aida.mcp.matilda_setup — detection of Matilda's MCP server and
the one-click config it produces.

``find_matilda_mcp`` is a thin wrapper around
``env_discovery.find_console_script`` (see tests/test_env_discovery.py);
these tests cover what is specific to Matilda: the config shape (EPICS,
data/output roots, confirm tool), and finding the skills that ship inside
the installed ``matilda`` package.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from aida.mcp.matilda_setup import (
    DEFAULT_CONFIRM_TOOLS,
    DEFAULT_GROUPS,
    DEFAULT_SERVER_NAME,
    DEFAULT_SKILLS,
    MatildaMcpCandidate,
    find_matilda_mcp,
    find_matilda_skills_dir,
    matilda_server_config,
)

SCRIPT_NAME = "matilda-mcp.exe" if os.name == "nt" else "matilda-mcp"
BIN_DIRNAME = "Scripts" if os.name == "nt" else "bin"
PYTHON_NAME = "python.exe" if os.name == "nt" else "python"
#: The interpreter running the tests, captured before the autouse fixture fakes it.
REAL_PYTHON = sys.executable


@pytest.fixture(autouse=True)
def _no_real_installations(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("aida.mcp.env_discovery.shutil.which", lambda _name: None)
    monkeypatch.setattr("aida.mcp.env_discovery.candidate_env_dirs", list)
    fake_bin = tmp_path / "empty-env" / BIN_DIRNAME
    fake_bin.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(fake_bin / "python"))


def test_no_installation_found_is_an_empty_list_not_an_error():
    assert find_matilda_mcp() == []


def test_finds_a_sibling_conda_environment(monkeypatch, tmp_path: Path):
    envs = tmp_path / "miniconda3" / "envs"
    script_dir = envs / "matilda" / BIN_DIRNAME
    script_dir.mkdir(parents=True)
    script = script_dir / SCRIPT_NAME
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("aida.mcp.env_discovery.candidate_env_dirs", lambda: [envs])

    candidates = find_matilda_mcp()

    assert [c.command for c in candidates] == [str(script)]
    assert "matilda" in candidates[0].source


def test_server_config_defaults():
    config = matilda_server_config(MatildaMcpCandidate(command="/opt/envs/matilda/bin/matilda-mcp"))

    assert config.name == DEFAULT_SERVER_NAME == "matilda"
    assert config.command == "/opt/envs/matilda/bin/matilda-mcp"
    assert config.groups == list(DEFAULT_GROUPS)
    assert "instrument-status" in config.groups and "pyirena-analysis" in config.groups
    assert config.skills == list(DEFAULT_SKILLS)
    assert "usaxs-instrument" not in config.skills  # still aievaluator's name until cutover
    assert config.confirm_tools == list(DEFAULT_CONFIRM_TOOLS) == ["matilda_reduce"]
    assert config.wait_on_stop is True
    assert config.env["EPICS_CA_AUTO_ADDR_LIST"] == "NO"
    assert "MATILDA_DATA_ROOT" not in config.env


def test_server_config_sets_epics_and_roots(tmp_path: Path):
    config = matilda_server_config(
        MatildaMcpCandidate(command="matilda-mcp"),
        ca_addr_list="10.54.122.102:16661 10.54.122.63:16661",
        data_root=str(tmp_path / "data"),
        output_root="~/rereduced",
    )
    assert config.env["EPICS_CA_ADDR_LIST"] == "10.54.122.102:16661 10.54.122.63:16661"
    assert config.env["MATILDA_DATA_ROOT"] == str(tmp_path / "data")
    assert config.env["MATILDA_OUTPUT_ROOT"] == str(Path("~/rereduced").expanduser())


def test_server_config_custom_name_and_groups():
    config = matilda_server_config(
        MatildaMcpCandidate(command="matilda-mcp"), name="matilda-staff", groups=["staff"]
    )
    assert config.name == "matilda-staff" and config.groups == ["staff"]


def test_find_skills_dir_none_when_interpreter_cannot_be_found():
    candidate = MatildaMcpCandidate(command="/does/not/exist/matilda-mcp")
    assert find_matilda_skills_dir(candidate) is None


def _fake_env(tmp_path: Path) -> Path:
    """A conda-like env: bin/matilda-mcp next to bin/python (the real interpreter)."""
    bin_dir = tmp_path / "env" / BIN_DIRNAME
    bin_dir.mkdir(parents=True)
    script = bin_dir / SCRIPT_NAME
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    try:
        (bin_dir / PYTHON_NAME).symlink_to(REAL_PYTHON)
    except OSError:
        pytest.skip("cannot create a symlink to the interpreter here")
    return script


def test_find_skills_dir_asks_the_installed_package(monkeypatch, tmp_path: Path):
    """The probe runs in the candidate's interpreter and finds matilda/skills
    wherever the package is installed (editable checkout or site-packages)."""
    site = tmp_path / "site"
    (site / "matilda" / "skills").mkdir(parents=True)
    (site / "matilda" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(site))
    script = _fake_env(tmp_path)

    found = find_matilda_skills_dir(MatildaMcpCandidate(command=str(script)))

    assert found is not None and found.resolve() == (site / "matilda" / "skills").resolve()


def test_find_skills_dir_none_for_a_matilda_without_skills(monkeypatch, tmp_path: Path):
    site = tmp_path / "site"
    (site / "matilda").mkdir(parents=True)
    (site / "matilda" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(site))
    script = _fake_env(tmp_path)

    assert find_matilda_skills_dir(MatildaMcpCandidate(command=str(script))) is None
