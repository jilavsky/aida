"""Finding Python environments and testing one (``aida.coding.interpreters``)."""

from __future__ import annotations

import sys
from pathlib import Path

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


def test_probe_reports_the_version_of_a_working_python() -> None:
    probe = probe_python(sys.executable)
    assert probe.ok
    assert probe.version == sys.version.split()[0]
    assert probe.summary().startswith(f"Python {probe.version} · ")


def test_probe_reports_a_missing_interpreter(tmp_path: Path) -> None:
    probe = probe_python(str(tmp_path / "no-python"))
    assert not probe.ok
    assert "no such file" in probe.summary()
