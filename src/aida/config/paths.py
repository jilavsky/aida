"""Resolve and create AIDA's on-device directories.

Two roots (PLAN.md §4):

- ``~/.aida/`` — app state: config files, secrets refs, the SQLite DB,
  binary artifacts, and logs. Never inside a repo; never contains secrets.
- ``~/Documents/Aida/`` (configurable via ``config.yaml``'s ``records_dir``)
  — human-readable conversation records / exported transcripts. Safe to
  browse, safe to delete.

Every function here is idempotent: calling it repeatedly, or on first run
with nothing on disk yet, must succeed and create what's missing.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import unquote, urlparse

APP_DIR_ENV_VAR = "AIDA_HOME"
DEFAULT_RECORDS_DIRNAME = "Aida"


def app_dir() -> Path:
    """Return ``~/.aida/`` (or ``$AIDA_HOME`` if set), creating it if needed.

    ``AIDA_HOME`` override exists for tests and for headless/CI use so tests
    never touch a developer's real ``~/.aida``.
    """
    override = os.environ.get(APP_DIR_ENV_VAR)
    base = Path(override).expanduser() if override else Path.home() / ".aida"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_dir() -> Path:
    """Directory holding config.yaml, providers.yaml, workspaces.yaml, mcp.json."""
    d = app_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def artifacts_dir() -> Path:
    """Directory for binary tool-result artifacts (PNGs, etc.) — files, not DB blobs."""
    d = app_dir() / "artifacts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ocr_cache_dir() -> Path:
    """Directory for PDF pages already converted by a vision model
    (``aida.documents.ocr.vlm``), keyed by file hash. Safe to delete."""
    return app_dir() / "cache" / "ocr"


def logs_dir() -> Path:
    """Directory for rotating log files."""
    d = app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def skills_dir() -> Path:
    """Directory holding the user's own skills markdown files."""
    d = app_dir() / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def bundled_skills_dir() -> Path | None:
    """Where AIDA's own sample skills live, or ``None`` if they aren't
    there.

    They are authored once, at `skills/` in the repo — editable,
    reviewable, and linked from the docs — and `pyproject.toml`
    force-includes that folder into the wheel as
    `aida/resources/skills`, so there is one source file and two places it
    can be found depending on how AIDA was installed. Checked in that
    order: the packaged copy (a real `pip install`), then the repo folder
    two levels above `src/aida` (an editable/`-e` install, where
    force-include does not apply).

    Before this existed, `skills/` was repo-only: a `pip install
    aida-workbench` user had no skills at all, while the `workspaces.yaml`
    examples and the one-click pyIrena MCP setup both reference them by
    name — so a new user got "skill file(s) not found (will be skipped)"
    and nothing to copy from.
    """
    packaged = Path(__file__).resolve().parent.parent / "resources" / "skills"
    if packaged.is_dir():
        return packaged
    repo = Path(__file__).resolve().parents[3] / "skills"
    return repo if repo.is_dir() else None


def install_skills_from(source_dir: Path, names: Sequence[str] | None = None) -> list[str]:
    """Copy skills (`*.md` files and `<name>/SKILL.md` folders) from an arbitrary `source_dir` into
    `~/.aida/skills/`, skipping any that already exist, and return the names
    actually installed.

    Never overwrites: once a skill is in the user's skills folder it is
    *theirs* — edited, tailored to their beamline — and a later upgrade
    silently replacing it would be the worst kind of data loss. `names`
    limits the copy to specific skills; `None` installs all of them.

    Generic version of what `install_bundled_skills` used to do inline —
    factored out so a sibling package's one-click MCP setup (aievaluator's
    skills live in *its* repo checkout, not AIDA's) can install skills from
    wherever they actually are, not only from AIDA's own bundled folder.
    """
    target_dir = skills_dir()
    installed: list[str] = []
    for source in sorted(source_dir.glob("*.md")):
        if source.stem == "README" or (names is not None and source.stem not in names):
            continue
        destination = target_dir / source.name
        if destination.exists() or (target_dir / source.stem).exists():
            continue
        try:
            shutil.copyfile(source, destination)
        except OSError:
            continue  # a read-only or full home directory must not break setup
        installed.append(source.stem)
    # Folder skills (<name>/SKILL.md plus scripts and reference files) are
    # copied whole, under the same never-overwrite rule.
    for folder in sorted(p for p in source_dir.iterdir() if p.is_dir()):
        if not (folder / "SKILL.md").is_file():
            continue
        if names is not None and folder.name not in names:
            continue
        destination = target_dir / folder.name
        if destination.exists() or (target_dir / f"{folder.name}.md").exists():
            continue
        try:
            shutil.copytree(
                folder, destination, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".*")
            )
        except OSError:
            continue
        installed.append(folder.name)
    return sorted(installed)


def install_bundled_skills(names: Sequence[str] | None = None) -> list[str]:
    """Copy AIDA's own bundled sample skills into `~/.aida/skills/` — see
    `install_skills_from` for the shared copy behavior. `names` limits the
    copy to specific skills (the pyIrena setup path installs only the two it
    attaches); `None` installs all of them."""
    source_dir = bundled_skills_dir()
    if source_dir is None:
        return []
    return install_skills_from(source_dir, names)


def workflows_dir() -> Path:
    """Directory holding stored named workflows (Phase 10)."""
    d = app_dir() / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    """Path to the SQLite database file (created lazily by aida.persistence)."""
    return app_dir() / "aida.db"


def schedules_path() -> Path:
    """Path to the schedule store (``~/.aida/schedules.yaml``, Phase 10) —
    one shared YAML file, unlike ``workflows_dir()``'s one-file-per-workflow
    layout, since a schedule is a short config row rather than an editable
    document (planning/completed/phase10_scheduling_design.md §5)."""
    return app_dir() / "schedules.yaml"


def scheduler_lock_path() -> Path:
    """Path to the scheduler's cross-process advisory lock file (Phase 10)
    — see ``aida.core.proc_lock``. Not the DB and not a config file: purely
    a lock, so it lives at the top level of ``~/.aida/`` next to ``aida.db``
    rather than under any of the directories above."""
    return app_dir() / "scheduler.lock"


def app_config_path() -> Path:
    """Path to ``config.yaml`` (general app settings)."""
    return config_dir() / "config.yaml"


def providers_config_path() -> Path:
    """Path to ``providers.yaml`` (LLM provider/profile config)."""
    return config_dir() / "providers.yaml"


def workspaces_config_path() -> Path:
    """Path to ``workspaces.yaml``."""
    return config_dir() / "workspaces.yaml"


def mcp_config_path() -> Path:
    """Path to ``mcp.json`` (MCP server definitions)."""
    return config_dir() / "mcp.json"


def knowledge_config_path() -> Path:
    """Path to ``knowledge.yaml`` (RAG knowledge-base definitions — not to
    be confused with ``knowledge_dir()``, which holds the actual per-KB
    SQLite index files)."""
    return config_dir() / "knowledge.yaml"


def knowledge_dir() -> Path:
    """Directory holding one SQLite file per RAG knowledge base
    (``<kb_name>.db``, created lazily by ``aida.knowledge.rag.index``) —
    PLAN.md Phase 8: "index stored under ``~/.aida/`` per knowledge base"."""
    d = app_dir() / "knowledge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def knowledge_db_path(kb_name: str) -> Path:
    """Path to one knowledge base's own SQLite index file. A deliberately
    separate file per KB (not shared with ``aida.db`` or with each other)
    so deleting/rebuilding one knowledge base can never touch another's
    data, or the conversations DB — same isolation reasoning as the
    per-conversation sidecar folders in ``aida.persistence.records``."""
    return knowledge_dir() / f"{kb_name}.db"


def default_records_dir() -> Path:
    """Default location for human-readable conversation records.

    Overridable per-install via ``config.yaml``'s ``records_dir`` — callers
    that need the *effective* records dir should read it from settings, not
    call this directly, except as the fallback default.
    """
    return Path.home() / "Documents" / DEFAULT_RECORDS_DIRNAME


def ensure_records_dir(path: Path | None = None) -> Path:
    """Create (if needed) and return the records dir, honoring an override."""
    target = Path(path).expanduser() if path else default_records_dir()
    target.mkdir(parents=True, exist_ok=True)
    return target


def default_scratch_dir() -> Path:
    """Default location for transient working files (scripts, downloads,
    intermediate MCP-tool output) that agents and MCP servers need
    *somewhere* to write.

    Lives under ``~/.aida/`` rather than under ``~/Documents/Aida/`` on
    purpose: this folder churns (many small files written and deleted in
    quick succession), and ``~/Documents/Aida/`` may be inside a
    cloud-synced folder (iCloud Drive, OneDrive, ...) — the same class of
    problem already seen with cloud-synced Obsidian vaults raising
    ``PermissionError`` on rapid writes (see ``test_knowledge_ingest.py``).
    Overridable per-install via ``config.yaml``'s ``scratch_dir``; callers
    that need the *effective* scratch dir should read it from settings, not
    call this directly, except as the fallback default.
    """
    return app_dir() / "tmp"


def ensure_scratch_dir(path: Path | None = None) -> Path:
    """Create (if needed) and return the scratch dir, honoring an override."""
    target = Path(path).expanduser() if path else default_scratch_dir()
    target.mkdir(parents=True, exist_ok=True)
    return target


def unique_destination(path: Path) -> Path:
    """Collision-safe destination: ``name.ext`` -> ``name (1).ext`` ->
    ``name (2).ext`` ... — used by every writer that must never silently
    clobber an existing file (trash moves, report/transcript writers, the
    artifact store).

    Lives in this leaf module rather than next to its most obvious caller
    (``aida.workspace.safety``, which still re-exports it for compatibility)
    only because ``aida.artifacts.store`` needs it too, and
    ``artifacts -> workspace`` is a cycle: ``aida.workspace``'s package
    ``__init__`` reaches ``aida.mcp``, which imports ``ArtifactStore``.
    ``aida.config.paths`` imports nothing from AIDA at all, so everyone can
    depend on it.
    """
    if not path.exists():
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


_WINDOWS_DRIVE_URI_PATH = re.compile(r"^/[A-Za-z]:/")
_SHELL_ESCAPE = re.compile(r"\\([^A-Za-z0-9])")


def normalize_pasted_path(raw: str, *, posix: bool | None = None) -> str:
    """Turn a path as a user pasted it into the plain filesystem path it names.

    File managers and terminals put paths on the clipboard in several
    shapes, and a typed-in path field stores whatever it is given. Each of
    these is reduced to a plain path; anything else is returned stripped
    of surrounding whitespace and otherwise unchanged:

    - ``"C:\\Users\\jan\\My Notes"`` or ``'/Users/jan/My Notes'``: one
      pair of matching surrounding quotes is removed (Windows Explorer's
      "Copy as path" adds double quotes).
    - ``/Users/jan/Mobile\\ Documents/iCloud\\~md\\~obsidian``: on POSIX,
      shell backslash escapes are removed (macOS can put the escaped form
      on the clipboard). Only a backslash before a non-alphanumeric
      character is treated as an escape, and never inside single quotes,
      where a shell keeps backslashes literally. On Windows the backslash
      is the path separator and is left alone.
    - ``file:///Users/jan/USAXS%20notes``: the URI path is extracted and
      percent-decoded ("Copy as URI", Obsidian's "Copy path"). For a
      Windows drive URI (``file:///C:/...``) the leading slash before the
      drive letter is dropped, so the result is an absolute Windows path.

    No filesystem access happens here, so it is safe on slow or absent
    network mounts. ``~`` is not expanded; callers keep calling
    ``Path.expanduser()`` as before.

    Args:
        raw: The pasted or typed text.
        posix: Whether to apply POSIX shell un-escaping. ``None`` means
            "this platform is not Windows".

    Returns:
        The normalized path string.
    """
    if posix is None:
        posix = os.name != "nt"
    text = raw.strip()
    single_quoted = False
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        single_quoted = text[0] == "'"
        text = text[1:-1].strip()
    if text.startswith("file://"):
        path = unquote(urlparse(text).path)
        if _WINDOWS_DRIVE_URI_PATH.match(path):
            path = path[1:]
        # A malformed file:// string can leave urlparse with an empty path
        # (for example f"file://{windows_path}" glues backslashes onto the
        # scheme, so the remainder parses as netloc). Path("") would resolve
        # to the current directory; returning the text unchanged makes the
        # caller report it as missing instead.
        return path or text
    if posix and not single_quoted:
        text = _SHELL_ESCAPE.sub(r"\1", text)
    return text
