"""Find Anisa's MCP server on this machine and configure it in one step —
the ``anisa`` counterpart to ``aida.mcp.bernardyn_setup``.

[Anisa](https://github.com/jilavsky/Anisa) models and fits small-angle
scattering from populations of anisotropic spheroids measured along several
directions of Q. Its ``anisa-mcp`` console script exposes nine tools, all
prefixed ``anisa_`` (list files, describe a project, calculate, fit, the
anisotropy at fixed |Q|, read saved results, export to Bernardyn, and two
for synthetic test systems). Anisa reads its data through pyIrena's reader
and depends on pyIrena, so anyone who has it also has pyIrena, and the same
reasoning as for the other presets applies: the wiring is mechanical, and
getting it wrong by hand is the hardest part of setting AIDA up.

Detection reuses ``aida.mcp.env_discovery``, so Anisa in its own conda
environment (``~/miniconda3/envs/anisa``) is found the same way pyIrena and
Bernardyn are. AIDA never imports Anisa.

An **offer, never automatic**, like every other preset: this module only
finds things and builds a config object. Writing it to ``mcp.json`` is the
caller's — and so the user's — action (``aida mcp add-anisa``, the MCP
dialog's "Add Anisa…" button, or the onboarding screen's combined button).
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

from aida.config.settings import McpServerConfig
from aida.mcp.env_discovery import (
    ScriptCandidate,
    find_console_script,
    interpreter_for,
    launch_path,
)

#: Default server name written into ``mcp.json``; what Anisa's own README
#: uses (``aida mcp server add anisa --command anisa-mcp``).
DEFAULT_SERVER_NAME = "anisa"

#: Groups the server is put in, both by default. ``pyirena-analysis`` for
#: the reason Bernardyn is in it: Anisa requires pyIrena, fits the same kind
#: of data, and nine tools cost little next to pyirena-mcp's, so an analysis
#: workspace gets it without a second configuration step. ``anisa`` is for a
#: workspace that wants only the anisotropic models.
DEFAULT_GROUPS = ("pyirena-analysis", "anisa")

#: No skills: Anisa ships none, AIDA bundles none for it, and the server's
#: MCP ``instructions`` already give the model the workflow and the units.
DEFAULT_SKILLS: tuple[str, ...] = ()

_SCRIPT_NAME = "anisa-mcp"
_MODULE_FALLBACK = ["-m", "anisa.mcp.server"]


def _anisa_importable() -> bool:
    try:
        return importlib.util.find_spec("anisa.mcp.server") is not None
    except (ImportError, ValueError):
        return False


def find_anisa_mcp() -> list[ScriptCandidate]:
    """Every way to launch ``anisa-mcp`` found on this machine, best first.
    Never raises; an empty list means "not found", the normal state for
    anyone who does not use Anisa."""
    return find_console_script(
        _SCRIPT_NAME, importable=_anisa_importable, module_fallback=_MODULE_FALLBACK
    )


def anisa_version(candidate: ScriptCandidate) -> str | None:
    """The Anisa version behind a candidate, or ``None`` if it can't be
    determined. Runs the candidate's interpreter, never the server, with a
    short timeout, so a broken install reports ``None`` instead of hanging."""
    python = interpreter_for(candidate)
    if python is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - a python interpreter path we resolved ourselves
            [python, "-c", "from importlib.metadata import version; print(version('anisa'))"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() or None if proc.returncode == 0 else None


def anisa_server_config(
    candidate: ScriptCandidate,
    *,
    name: str = DEFAULT_SERVER_NAME,
    data_root: str | None = None,
    groups: tuple[str, ...] | list[str] = DEFAULT_GROUPS,
    skills: tuple[str, ...] | list[str] = DEFAULT_SKILLS,
) -> McpServerConfig:
    """Build the ``McpServerConfig`` for one found candidate.

    ``data_root`` sets ``ANISA_DATA_ROOT``, the folder tree every file the
    server reads or writes must be in (projects, the data files they refer
    to, fit results). Left unset, Anisa uses its working directory, which
    for a server AIDA starts is not a folder the user chose, so the callers
    pass the workspace's source folder whenever there is one.

    ``PATH`` is set from the candidate's own environment prefix when one can
    be identified (``env_discovery.launch_path``): a cross-environment stdio
    server otherwise fails to load numpy, scipy and h5py on Windows.
    """
    env: dict[str, str] = {}
    path_value = launch_path(candidate)
    if path_value:
        env["PATH"] = path_value
    if data_root:
        env["ANISA_DATA_ROOT"] = str(Path(data_root).expanduser())
    return McpServerConfig(
        name=name,
        command=candidate.command,
        args=list(candidate.args),
        env=env,
        groups=list(groups),
        skills=list(skills),
    )


__all__ = [
    "DEFAULT_GROUPS",
    "DEFAULT_SERVER_NAME",
    "DEFAULT_SKILLS",
    "anisa_server_config",
    "anisa_version",
    "find_anisa_mcp",
]
