"""Find the Python environments on this machine and check what one has.

Used by the GUI's Python interpreter fields: a list of environments found
beside the one AIDA runs under, so nobody has to know where
``envs/<name>/bin/python`` lives, and a **Test** that reports the Python
version and whether pyIrena imports there.

Discovery only looks in the usual places and never walks a disk:

- the Python AIDA runs under;
- a conda installation's base and every ``envs/<name>``, found from AIDA's
  own ``sys.prefix``, from ``CONDA_EXE`` and from conda's own list of
  environments (``~/.conda/environments.txt``);
- a ``.venv`` in the user's home folder.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

#: The longest a Test may take: importing pyIrena in a cold environment
#: (NumPy, SciPy, h5py from a network home folder) can take several seconds.
PROBE_TIMEOUT_SECONDS = 30.0

#: Printed by the Test's child Python as one JSON line.
_PROBE_SCRIPT = """
import json, sys
info = {"version": sys.version.split()[0], "executable": sys.executable}
try:
    import pyirena
    info["pyirena"] = getattr(pyirena, "__version__", None) or "installed"
except Exception as exc:
    info["pyirena"] = None
    info["pyirena_error"] = f"{type(exc).__name__}: {exc}"
print(json.dumps(info))
"""


@dataclass(frozen=True)
class PythonEnvironment:
    """One Python found on this machine.

    Attributes:
        name: What to call it in a menu ("pyirena", "base", "AIDA's own").
        path: The interpreter executable.
    """

    name: str
    path: str


@dataclass(frozen=True)
class PythonProbe:
    """What a Test found.

    Attributes:
        ok: The interpreter ran.
        version: Its Python version, e.g. ``"3.12.4"``.
        pyirena: pyIrena's version when it imports, else None.
        error: Why the interpreter did not run, or why pyIrena did not import.
    """

    ok: bool
    version: str | None = None
    pyirena: str | None = None
    error: str | None = None

    def summary(self) -> str:
        """One line for the GUI: ``Python 3.12.4 · pyIrena 0.9.2``."""
        if not self.ok:
            return f"Does not run: {self.error}"
        pyirena = f"pyIrena {self.pyirena}" if self.pyirena else "pyIrena not available"
        return f"Python {self.version} · {pyirena}"


def _python_in(prefix: Path) -> Path | None:
    """The interpreter of the environment at ``prefix``, if there is one."""
    candidates = (
        [prefix / "python.exe", prefix / "Scripts" / "python.exe"]
        if os.name == "nt"
        else [prefix / "bin" / "python", prefix / "bin" / "python3"]
    )
    return next((path for path in candidates if path.is_file()), None)


def _conda_roots() -> list[Path]:
    roots: list[Path] = []
    prefix = Path(sys.prefix)
    if (prefix / "conda-meta").is_dir():
        roots.append(prefix.parent.parent if prefix.parent.name == "envs" else prefix)
    conda_exe = os.environ.get("CONDA_EXE")
    if conda_exe:
        # <root>/bin/conda, or <root>\Scripts\conda.exe on Windows.
        roots.append(Path(conda_exe).parent.parent)
    return roots


def _conda_listed_prefixes() -> list[Path]:
    listing = Path.home() / ".conda" / "environments.txt"
    try:
        lines = listing.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [Path(line.strip()) for line in lines if line.strip()]


def _environment_name(prefix: Path) -> str:
    if (prefix / "conda-meta").is_dir() and prefix.parent.name != "envs":
        return "base"
    return prefix.name


def find_python_environments() -> list[PythonEnvironment]:
    """The Python environments found in the usual places (see the module
    docstring), AIDA's own first, the rest by name. Each environment is
    listed once.

    An environment is identified by its folder, not by its interpreter: a
    venv's ``python`` is a link to the Python it was made from, so with AIDA
    in a venv made from conda base both would resolve to one executable and
    one of them would be missing from the list."""
    found: dict[str, PythonEnvironment] = {}

    def add(name: str, path: Path, prefix: Path) -> None:
        try:
            key = str(prefix.resolve())
        except OSError:
            key = str(prefix)
        found.setdefault(key, PythonEnvironment(name=name, path=str(path)))

    own_prefix = Path(sys.prefix)
    add(f"AIDA's own ({_environment_name(own_prefix)})", Path(sys.executable), own_prefix)
    prefixes: list[Path] = []
    for root in _conda_roots():
        prefixes.append(root)
        envs = root / "envs"
        if envs.is_dir():
            with contextlib.suppress(OSError):
                prefixes.extend(sorted(child for child in envs.iterdir() if child.is_dir()))
    prefixes.extend(_conda_listed_prefixes())
    prefixes.append(Path.home() / ".venv")
    others: list[tuple[str, Path, Path]] = []
    for prefix in prefixes:
        python = _python_in(prefix)
        if python is not None:
            others.append((_environment_name(prefix), python, prefix))
    for name, python, prefix in sorted(others, key=lambda item: item[0].casefold()):
        add(name, python, prefix)
    return list(found.values())


def probe_python(path: str, *, timeout: float = PROBE_TIMEOUT_SECONDS) -> PythonProbe:
    """Run ``path`` and report its Python version and whether pyIrena
    imports there. Blocks for up to ``timeout`` seconds: call it off the GUI
    thread. ``~`` is expanded, as ``run_python_script`` does."""
    executable = os.path.expanduser(path.strip()) if path and path.strip() else sys.executable
    try:
        completed = subprocess.run(
            [executable, "-c", _PROBE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=timeout,
            # Not the user's current folder: a stray pyirena/ there would
            # be imported instead of the installed one.
            cwd=tempfile.gettempdir(),
            check=False,
        )
    except FileNotFoundError:
        return PythonProbe(ok=False, error=f"no such file: {executable}")
    except PermissionError:
        return PythonProbe(ok=False, error=f"not executable: {executable}")
    except subprocess.TimeoutExpired:
        return PythonProbe(ok=False, error=f"no answer within {timeout:.0f} s")
    except OSError as exc:
        return PythonProbe(ok=False, error=str(exc))
    lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
    if completed.returncode != 0 or not lines:
        detail = (completed.stderr.strip().splitlines() or ["it did not report a version"])[-1]
        return PythonProbe(ok=False, error=detail)
    try:
        info = json.loads(lines[-1])
    except json.JSONDecodeError:
        return PythonProbe(ok=False, error="it did not report a version")
    return PythonProbe(
        ok=True,
        version=info.get("version"),
        pyirena=info.get("pyirena"),
        error=info.get("pyirena_error"),
    )


__all__ = [
    "PROBE_TIMEOUT_SECONDS",
    "PythonEnvironment",
    "PythonProbe",
    "find_python_environments",
    "probe_python",
]
