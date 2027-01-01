"""Find Matilda's MCP server on this machine and configure it in one step
— the ``matilda`` counterpart to ``aida.mcp.pyirena_setup``.

[Matilda](https://github.com/APS-USAXS/Matilda) reduces the USAXS/SAXS/WAXS
data of APS 12-ID-E. Its ``matilda-mcp`` console script lets the model
re-reduce a user's data (another blank, thickness, Qmin, desmearing method;
copies only, originals untouched), check the instrument from live EPICS PVs
and read tune-scan verdicts from Tiled. Matilda is taking over aievaluator's
instrument checks, which is why the instrument group is in its defaults.

Detection reuses ``aida.mcp.env_discovery``, so Matilda in its own conda
environment (``~/miniconda3/envs/matilda``) is found the same way pyIrena
is. AIDA never imports Matilda; it launches the server over stdio.

Matilda ships its skills as package data (``matilda/skills/*.md``), so
``find_matilda_skills_dir`` asks the server's own interpreter where the
installed ``matilda`` package is. That works for editable checkouts and
ordinary installs alike, unlike the repo-root ``skills/`` folder aievaluator
uses.

Deliberately an **offer, never automatic**, same as every other preset: this
module only *finds* things and *builds* a config object. Writing it to
``mcp.json`` is the caller's (and so the user's) action
(``aida mcp add-matilda``).
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

from aida.config.settings import McpServerConfig
from aida.mcp.env_discovery import (
    ScriptCandidate,
    epics_ca_env,
    find_console_script,
    interpreter_for,
    launch_path,
)

#: Default server name written into ``mcp.json`` (Matilda's ``docs/mcp.md``
#: uses the same name in its example config).
DEFAULT_SERVER_NAME = "matilda"

#: ``matilda`` for a workspace that only re-reduces or checks the
#: instrument; ``pyirena-analysis`` because re-reduction is the step right
#: before fitting and the re-reduced copies go straight to pyIrena's merge
#: and fit tools; ``instrument-status`` because Matilda carries the
#: instrument checks that aievaluator used to provide there.
DEFAULT_GROUPS = ("matilda", "pyirena-analysis", "instrument-status")

#: Skills shipped inside Matilda's package (``matilda/skills/``).
#: ``usaxs-instrument`` is shipped too but not attached by default: the
#: same name is still installed from aievaluator during its retirement, and
#: ``install_skills_from`` never overwrites a skill a user already has.
DEFAULT_SKILLS = ("matilda-usage", "usaxs-rereduction")

#: The one tool that writes files (re-reduced copies): AIDA asks the user
#: before every call, independent of the workspace's safety mode.
DEFAULT_CONFIRM_TOOLS = ("matilda_reduce",)

_SCRIPT_NAME = "matilda-mcp"
_MODULE_FALLBACK = ["-m", "matilda.mcp.server"]

#: Alias kept for symmetry with ``pyirena_setup.PyirenaMcpCandidate``.
MatildaMcpCandidate = ScriptCandidate

_SKILLS_PROBE = (
    "import importlib.util, os; "
    "spec = importlib.util.find_spec('matilda'); "
    "print(os.path.join(os.path.dirname(spec.origin), 'skills') if spec and spec.origin else '')"
)


def _matilda_importable() -> bool:
    try:
        return importlib.util.find_spec("matilda.mcp.server") is not None
    except (ImportError, ValueError):
        return False


def find_matilda_mcp() -> list[ScriptCandidate]:
    """Every way to launch ``matilda-mcp`` found on this machine, best first.
    Never raises; an empty list means "not found"."""
    return find_console_script(
        _SCRIPT_NAME, importable=_matilda_importable, module_fallback=_MODULE_FALLBACK
    )


def _run_interpreter(candidate: ScriptCandidate, code: str) -> str | None:
    """Output of ``python -c code`` in the candidate's own interpreter, or
    ``None``. Never starts the MCP server itself, and a wedged install
    times out instead of hanging a setup run."""
    python = interpreter_for(candidate)
    if python is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - a python interpreter path we resolved ourselves
            [python, "-c", code], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (proc.stdout.strip() or None) if proc.returncode == 0 else None


def matilda_version(candidate: ScriptCandidate) -> str | None:
    """The Matilda version behind a candidate, or ``None`` if unknown."""
    return _run_interpreter(
        candidate, "from importlib.metadata import version; print(version('matilda'))"
    )


def find_matilda_skills_dir(candidate: ScriptCandidate) -> Path | None:
    """Where the candidate's installed ``matilda/skills/`` folder is, or
    ``None`` if it can't be determined (no interpreter, Matilda too old to
    ship skills)."""
    output = _run_interpreter(candidate, _SKILLS_PROBE)
    if not output:
        return None
    skills = Path(output)
    return skills if skills.is_dir() else None


def matilda_server_config(
    candidate: ScriptCandidate,
    *,
    name: str = DEFAULT_SERVER_NAME,
    ca_addr_list: str | None = None,
    ca_auto_addr_list: str | None = "NO",
    data_root: str | None = None,
    output_root: str | None = None,
    groups: tuple[str, ...] | list[str] = DEFAULT_GROUPS,
    skills: tuple[str, ...] | list[str] = DEFAULT_SKILLS,
    confirm_tools: tuple[str, ...] | list[str] = DEFAULT_CONFIRM_TOOLS,
) -> McpServerConfig:
    """Build the ``McpServerConfig`` for one found candidate.

    ``ca_addr_list`` / ``ca_auto_addr_list`` set the Channel Access
    variables the instrument tools need (AIDA builds an explicit ``env``
    per server, so the launching shell's values never arrive on their own).

    ``data_root`` sets ``MATILDA_DATA_ROOT``: every file the server reads,
    and every re-reduced copy it writes, must stay inside it. The copies go
    into a sibling ``<folder>_rereduced`` folder, so the root should be the
    user or experiment folder, not a single technique folder.

    ``output_root`` sets ``MATILDA_OUTPUT_ROOT``: put the re-reduced copies
    there instead of next to the originals.

    ``PATH`` is set from the candidate's own environment prefix when one can
    be identified (see ``env_discovery.launch_path``).
    """
    env: dict[str, str] = {}
    path_value = launch_path(candidate)
    if path_value:
        env["PATH"] = path_value
    env.update(epics_ca_env(ca_addr_list, ca_auto_addr_list))
    if data_root:
        env["MATILDA_DATA_ROOT"] = str(Path(data_root).expanduser())
    if output_root:
        env["MATILDA_OUTPUT_ROOT"] = str(Path(output_root).expanduser())
    return McpServerConfig(
        name=name,
        command=candidate.command,
        args=list(candidate.args),
        env=env,
        groups=list(groups),
        skills=list(skills),
        confirm_tools=list(confirm_tools),
        # Re-reductions write data and instrument checks talk to EPICS:
        # Stop waits for a call to finish instead of leaving it running.
        wait_on_stop=True,
    )


__all__ = [
    "DEFAULT_CONFIRM_TOOLS",
    "DEFAULT_GROUPS",
    "DEFAULT_SERVER_NAME",
    "DEFAULT_SKILLS",
    "MatildaMcpCandidate",
    "find_matilda_mcp",
    "find_matilda_skills_dir",
    "matilda_server_config",
    "matilda_version",
]
