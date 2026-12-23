"""Finding Python environments and testing one (``aida.coding.interpreters``)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from aida.coding import interpreters
from aida.coding.interpreters import find_python_environments, probe_python


def _fake_env(prefix: Path) -> Path:
    python = prefix / ("python.exe" if sys.platform == "win32" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_text("")
    (prefix / "conda-meta").mkdir()
    return python


def test_finds_conda_environments_beside_its_own(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "miniconda3"
    base = _fake_env(root)
    pyirena = _fake_env(root / "envs" / "pyirena")
    own = _fake_env(root / "envs" / "aida")
    monkeypatch.setattr(interpreters.sys, "prefix", str(root / "envs" / "aida"))
    monkeypatch.setattr(interpreters.sys, "executable", str(own))
    monkeypatch.delenv("CONDA_EXE", raising=False)
    monkeypatch.setattr(interpreters.Path, "home", lambda: tmp_path / "home")

    found = find_python_environments()

    assert found[0].name == "AIDA's own (aida)"
    assert {(e.name, e.path) for e in found[1:]} == {("base", str(base)), ("pyirena", str(pyirena))}


@pytest.mark.skipif(sys.platform == "win32", reason="a venv's python is a symlink on POSIX")
def test_a_venv_made_from_conda_base_and_base_are_both_listed(tmp_path: Path, monkeypatch) -> None:
    """The venv's python links to base's, so the two resolve to one file;
    they are still two environments."""
    root = tmp_path / "miniconda3"
    base = _fake_env(root)
    venv = tmp_path / "home" / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").symlink_to(base)
    monkeypatch.setattr(interpreters.sys, "prefix", str(venv))
    monkeypatch.setattr(interpreters.sys, "executable", str(venv / "bin" / "python"))
    monkeypatch.setenv("CONDA_EXE", str(root / "bin" / "conda"))
    monkeypatch.setattr(interpreters.Path, "home", lambda: tmp_path / "home")

    found = find_python_environments()

    assert [(e.name, e.path) for e in found] == [
        ("AIDA's own (.venv)", str(venv / "bin" / "python")),
        ("base", str(base)),
    ]


def test_probe_reports_the_version_of_a_working_python() -> None:
    probe = probe_python(sys.executable)
    assert probe.ok
    assert probe.version == sys.version.split()[0]
    assert probe.summary().startswith(f"Python {probe.version} · ")


def test_probe_reports_a_missing_interpreter(tmp_path: Path) -> None:
    probe = probe_python(str(tmp_path / "no-python"))
    assert not probe.ok
    assert "no such file" in probe.summary()
