"""Walk a knowledge base's source folders, chunk, embed, and store — full
rebuild or incremental-by-mtime (Phase 8).

Reuses ``aida.documents.readers.read_document`` (Phase 6) for text
extraction rather than reimplementing PDF/DOCX/PPTX parsing — this module
only adds chunking + embedding + storage on top of what that already
returns.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aida.artifacts.base import JsonArtifact, TableArtifact, TextArtifact
from aida.config.logging_setup import get_logger
from aida.config.paths import normalize_pasted_path
from aida.config.settings import KnowledgeBaseConfig
from aida.documents.readers import read_document
from aida.knowledge.rag import index as kb_index
from aida.knowledge.rag.chunking import Chunk, chunk_markdown, chunk_plain_text
from aida.providers.embeddings_base import EmbeddingsProvider

logger = get_logger("knowledge.ingest")

_MD_SUFFIXES = {".md", ".markdown"}

#: Extensions ingest actually walks. PLAN.md's own list ("MD, PDF, TXT,
#: RST, PY, DOCX — reuse Phase 6 readers"), plus .pptx and .markdown as a
#: harmless superset since the same readers already support them. A
#: knowledge base indexes *text* content — the image/spreadsheet formats
#: ``read_document`` also supports (for the agent's own ``read_file`` tool)
#: have nothing for an embedding to act on and are deliberately excluded.
INGESTIBLE_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".py", ".pdf", ".docx", ".pptx"}

#: read_document()'s own defaults (DEFAULT_MAX_CHARS=20_000,
#: DEFAULT_MAX_PDF_PAGES=50) exist to keep a single tool-result response
#: bounded for a model's context window — exactly the constraint RAG
#: ingestion must *not* inherit, since chunking's whole job is covering a
#: long document across many chunks. These overrides are "large enough
#: that no real single document hits the ceiling," not "unlimited".
_INGEST_MAX_CHARS = 2_000_000
_INGEST_MAX_PDF_PAGES = 2000

#: How many chunk texts go into a single ``embeddings.create`` request.
#:
#: Every chunk of a file used to go in *one* call: a 200-page PDF at
#: chunk_size 1000 is roughly a thousand inputs in a single request — past
#: Ollama's practical batch limit and close to OpenAI's, so the request
#: failed and, because ingest treats a failing file as skipped, the entire
#: document was silently dropped from the index. 64 is a conservative batch
#: size every embeddings backend AIDA talks to handles comfortably.
EMBED_BATCH_SIZE = 64


@dataclass
class IngestResult:
    """What one build/update pass did — the GUI's progress display and
    ``aida kb build/update`` print this."""

    added_files: list[str] = field(default_factory=list)
    updated_files: list[str] = field(default_factory=list)
    removed_files: list[str] = field(default_factory=list)
    #: Unreadable files are recorded, not silently dropped — but don't
    #: abort the rest of the pass over one bad file.
    skipped_files: list[str] = field(default_factory=list)
    #: Real-use bug: a configured source folder that doesn't resolve to a
    #: real, listable directory — a typo, a folder later deleted/unmounted,
    #: a permissions error on a cloud-synced folder (iCloud Drive/OneDrive
    #: placeholder mounts are the common case), or — the case that actually
    #: surfaced this — a `file://` URI pasted from a file manager's "Copy
    #: as URI"/"Copy Path" action. All used to fail completely silently:
    #: `_discover_files` just skipped the folder, so a build reported
    #: "added 0, updated 0" with no indication why. Recorded here so the
    #: CLI/GUI can print an actionable warning instead.
    missing_folders: list[str] = field(default_factory=list)
    #: Files still in the index whose source root could not be enumerated
    #: this pass, so nothing could confirm whether they still exist. They
    #: are deliberately *kept* — see ``_run_ingest``'s pruning step — and
    #: reported here so the CLI/GUI can say "N cached files could not be
    #: re-checked" instead of either lying about them or deleting them.
    unverified_files: list[str] = field(default_factory=list)
    #: Folders beneath a source folder that could not be listed (no
    #: permission, a placeholder mount). Files indexed from them are kept
    #: as unverified, and new files in them cannot be found.
    unreadable_folders: list[str] = field(default_factory=list)
    #: The index had been built with another embedding profile, model or
    #: chunk settings, so this pass built a new one beside it and replaced
    #: the old index with it once it was complete.
    index_rebuilt: bool = False
    chunk_count: int = 0


class IndexKeptError(RuntimeError):
    """A knowledge base built with other embedding or chunk settings had to
    be rebuilt, and the new index could not be completed: an embedding
    request failed, or a source folder was missing or unreadable. The old
    index was kept unchanged and still answers queries."""


class _EmbeddingFailedError(Exception):
    """A file's text was read but could not be embedded. Carries the
    original error's message, so a skipped file reads as before."""


def _extract_text(path: Path) -> str:
    """Flatten a file's ``read_document()`` artifacts into one text blob
    for chunking."""
    artifacts = read_document(
        path, max_chars=_INGEST_MAX_CHARS, max_pdf_pages=_INGEST_MAX_PDF_PAGES
    )
    parts: list[str] = []
    for artifact in artifacts:
        if isinstance(artifact, TextArtifact):
            parts.append(artifact.text)
        elif isinstance(artifact, TableArtifact):
            parts.append(" | ".join(artifact.columns))
            parts.extend(" | ".join(str(cell) for cell in row) for row in artifact.rows)
        elif isinstance(artifact, JsonArtifact):
            parts.append(json.dumps(artifact.data, default=str))
    return "\n\n".join(parts)


def normalize_source_folder(raw: str) -> str:
    """A knowledge-base source folder as the plain path it names.

    Thin wrapper over ``aida.config.paths.normalize_pasted_path`` (quotes,
    shell escapes, ``file://`` URIs), kept under this name because the CLI,
    the GUI and tests import it from here.
    """
    return normalize_pasted_path(raw)


def _resolved_folder(folder: str) -> Path:
    return Path(normalize_source_folder(folder)).expanduser()


def _folder_is_usable(root: Path) -> bool:
    """A source entry is usable if it's a listable directory *or* an
    individual readable file — ``source_folders`` accepts either (a real
    request: "index just this one file" shouldn't require making a folder
    for it). A cloud-synced folder (iCloud Drive, OneDrive, ...) can pass
    ``is_dir()`` while still raising a permission error the moment
    something tries to enumerate it — a placeholder-mount quirk, or a
    folder the OS hasn't granted this process access to (macOS TCC being
    the common case). Treated the same as "doesn't exist" — both end in
    "nothing was indexed from this entry", and the fix (grant access /
    check the path) is the same shape either way."""
    if root.is_file():
        return True
    if not root.is_dir():
        return False
    try:
        next(root.iterdir(), None)
    except OSError:
        return False
    return True


def _missing_source_folders(source_folders: list[str]) -> list[str]:
    """Which configured source entries don't resolve to a real, listable
    directory or readable file — see ``IngestResult.missing_folders``'s
    docstring."""
    return [folder for folder in source_folders if not _folder_is_usable(_resolved_folder(folder))]


@dataclass
class _Discovery:
    """What one walk of the source entries found."""

    files: list[Path] = field(default_factory=list)
    #: Source entries walked end to end, apart from ``blocked``.
    enumerated_roots: list[Path] = field(default_factory=list)
    #: Folders beneath an enumerated root that could not be listed.
    blocked: list[Path] = field(default_factory=list)


def _walk_folder(root: Path) -> tuple[list[Path], list[Path]]:
    """``(every file under root, folders beneath it that could not be
    listed)``. ``os.walk`` with an error callback, because
    ``Path.rglob`` skips a folder it may not list without saying so."""
    files: list[Path] = []
    blocked: list[Path] = []

    def on_error(exc: OSError) -> None:
        blocked.append(Path(exc.filename) if exc.filename else root)

    for dirpath, _dirnames, filenames in os.walk(root, onerror=on_error):
        base = Path(dirpath)
        files.extend(base / name for name in filenames)
    return files, blocked


def _discover_files(source_folders: list[str]) -> _Discovery:
    """Find the ingestible files under the source entries, and record which
    parts of them were actually listed.

    That record is what makes pruning safe: an indexed file not found
    again is only confirmed gone when the folder it was in was listed.
    "Not found" on an unplugged drive, a dropped network share, a
    cloud-sync placeholder or a folder that lost permission means "could
    not look", and such files are kept as unverified instead of deleted.
    """
    discovery = _Discovery()
    for folder in source_folders:
        root = _resolved_folder(folder)
        if root.is_file():
            if root.suffix.lower() in INGESTIBLE_SUFFIXES:
                discovery.files.append(root)
            # A single configured *file* is its own root: reaching here
            # means it was resolvable, so its index entry is verifiable.
            discovery.enumerated_roots.append(root)
            continue
        if not _folder_is_usable(root):
            continue
        candidates, blocked = _walk_folder(root)
        discovery.files.extend(
            path
            for path in sorted(candidates)
            if path.suffix.lower() in INGESTIBLE_SUFFIXES and path.is_file()
        )
        discovery.enumerated_roots.append(root)
        discovery.blocked.extend(blocked)
    return discovery


def _is_under(path: Path, root: Path) -> bool:
    """Whether ``path`` is ``root`` itself or lives beneath it. Plain
    ``Path`` comparison, no filesystem access — the indexed path may well
    be on a volume that is not currently mounted, which is precisely the
    case this is used to reason about."""
    return path == root or root in path.parents


def _chunk_file(path: Path, text: str, *, chunk_size: int, overlap: int) -> list[Chunk]:
    if path.suffix.lower() in _MD_SUFFIXES:
        return chunk_markdown(text, chunk_size=chunk_size, overlap=overlap)
    return chunk_plain_text(text, chunk_size=chunk_size, overlap=overlap)


async def _embed_in_batches(
    embeddings_provider: EmbeddingsProvider, texts: list[str], *, batch_size: int = EMBED_BATCH_SIZE
) -> list[list[float]]:
    """Embed ``texts`` in fixed-size batches, preserving order — see
    ``EMBED_BATCH_SIZE``. A failure in any batch propagates, so the caller's
    per-file error handling still records the whole file as skipped rather
    than storing a half-embedded document."""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(await embeddings_provider.embed(texts[start : start + batch_size]))
    return vectors


async def _ingest_file(
    conn: sqlite3.Connection,
    path: Path,
    *,
    mtime: float,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
) -> int:
    """Chunk, embed, and store one file. Returns the chunk count written.
    Raises on an unreadable file (an ``OSError``, a document-reader-
    specific parse error, ...) — callers record it as skipped rather than
    aborting the pass.

    ``mtime`` is the file's modification time read *before* its text is:
    a file edited while it is being embedded is then stored with the older
    time, and the next Update indexes it again."""
    # _extract_text -> read_document() is synchronous (PDF/DOCX/PPTX
    # parsing, disk I/O) and this runs on the one shared background loop
    # that also drives chat turns and MCP calls — a large PDF parse would
    # otherwise freeze the whole app for its duration. Embedding calls are
    # already async (embeddings_provider.embed); this is the one remaining
    # blocking step in the ingest path.
    text = await asyncio.to_thread(_extract_text, path)
    chunks = _chunk_file(path, text, chunk_size=kb.chunk_size, overlap=kb.chunk_overlap)
    if not chunks:
        kb_index.delete_source(conn, str(path))
        return 0
    try:
        embeddings = await _embed_in_batches(embeddings_provider, [chunk.text for chunk in chunks])
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised, marked as an embedding failure
        raise _EmbeddingFailedError(str(exc)) from exc
    kb_index.replace_file_chunks(
        conn,
        source_path=str(path),
        mtime=mtime,
        chunks_with_embeddings=list(zip(chunks, embeddings, strict=True)),
        embedding_profile=kb.embedding_profile or "",
    )
    return len(chunks)


#: ``on_progress(done, total)``: files (re-)indexed so far, of those this
#: pass has to (re-)index. Unchanged files an update skips are not counted.
IngestProgress = Callable[[int, int], None]


def _report_progress(on_progress: IngestProgress | None, done: int, total: int) -> None:
    if on_progress is None:
        return
    try:
        on_progress(done, total)
    except Exception:  # a display hook must never break a build
        logger.exception("knowledge base progress callback failed")


def _model_identity(embeddings_provider: EmbeddingsProvider) -> str:
    """``model_identity``, or empty for an embedder that does not subclass
    ``EmbeddingsProvider`` and so cannot say."""
    return getattr(embeddings_provider, "model_identity", "") or ""


def _build_fingerprint(
    kb: KnowledgeBaseConfig, embeddings_provider: EmbeddingsProvider
) -> dict[str, Any]:
    """What a chunk built now is built with; chunks built any other way do
    not belong in the same index."""
    return {
        "embedding_profile": kb.embedding_profile or "",
        "embedding_model": _model_identity(embeddings_provider),
        "chunk_size": kb.chunk_size,
        "chunk_overlap": kb.chunk_overlap,
    }


def _index_matches(conn: sqlite3.Connection, fingerprint: dict[str, Any]) -> bool:
    """Whether every chunk in the index was built the way ``fingerprint``
    says. An index from before fingerprints were recorded matches when its
    embedding profile does and its vectors all have one length."""
    if kb_index.chunk_count(conn) == 0:
        return True
    if len(kb_index.embedding_sizes(conn)) > 1:
        return False
    stored = kb_index.build_fingerprint(conn)
    if stored is None:
        return kb_index.embedding_profile_used(conn) == fingerprint["embedding_profile"]
    return stored == fingerprint


async def _run_ingest(
    conn: sqlite3.Connection,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
    *,
    force: bool,
    on_progress: IngestProgress | None = None,
) -> IngestResult:
    """One Rebuild or Update of the index ``conn`` has open.

    An index built with the current embedding profile, model and chunk
    settings is updated in place, file by file (``_ingest_pass``).

    An index built any other way cannot take new chunks beside its old
    ones, so a new index is built beside it (``_build_beside``) and copied
    over it only once complete. Until then the old index is untouched and
    keeps answering queries; a cancelled or failed build leaves it as it
    was.

    Raises:
        IndexKeptError: A new index was needed and could not be completed.
    """
    fingerprint = _build_fingerprint(kb, embeddings_provider)
    if _index_matches(conn, fingerprint):
        kb_index.set_build_fingerprint(conn, fingerprint)
        return await _ingest_pass(
            conn, kb, embeddings_provider, force=force, on_progress=on_progress
        )
    return await _build_beside(conn, kb, embeddings_provider, fingerprint, on_progress=on_progress)


async def _build_beside(
    conn: sqlite3.Connection,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
    fingerprint: dict[str, Any],
    *,
    on_progress: IngestProgress | None,
) -> IngestResult:
    """Build a complete new index for ``kb`` beside the one ``conn`` has
    open, then copy it in (``kb_index.copy_index_into``).

    "Complete" means every source folder was found and listed and every
    file that was read was embedded; a file that cannot be read (a corrupt
    PDF) is skipped, as in any pass. Anything less raises
    ``IndexKeptError`` before the copy, as does cancellation, and the build
    file is removed either way.
    """
    logger.warning(
        "knowledge base %r was built with other embedding or chunk settings — building a "
        "new index beside it",
        kb.name,
    )
    old_sources = set(kb_index.indexed_source_mtimes(conn))
    index_path = kb_index.database_file(conn)
    new_conn = kb_index.open_build_target(index_path)
    try:
        kb_index.continue_chunk_ids(new_conn, conn)
        kb_index.clear_index(
            new_conn, fingerprint=fingerprint, embedding_profile=kb.embedding_profile or ""
        )
        result = await _ingest_pass(
            new_conn, kb, embeddings_provider, force=True, on_progress=on_progress, strict=True
        )
        kb_index.copy_index_into(new_conn, conn)
    finally:
        new_conn.close()
        if index_path is not None:
            kb_index.build_file_for(index_path).unlink(missing_ok=True)
    result.index_rebuilt = True
    result.removed_files = sorted(old_sources - set(result.added_files))
    return result


def _kept_error(kb: KnowledgeBaseConfig, reason: str) -> IndexKeptError:
    return IndexKeptError(
        f"Knowledge base {kb.name!r} was built with other embedding or chunk settings and "
        f"has to be rebuilt, but {reason}. The old index was kept and still answers "
        "queries; run Update again once this is fixed."
    )


async def _ingest_pass(
    conn: sqlite3.Connection,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
    *,
    force: bool,
    on_progress: IngestProgress | None = None,
    strict: bool = False,
) -> IngestResult:
    """Index ``kb``'s files into ``conn``. Each file is committed on its
    own, so a cancelled pass (``asyncio`` cancellation, the GUI's Cancel)
    leaves every file it finished indexed and the rest as they were; the
    next Update carries on from there. Pruning happens only at the end of
    a full pass.

    ``strict`` is for a new index built beside an old one: a missing or
    unreadable source folder, or a file that cannot be embedded, raises
    ``IndexKeptError`` instead of being reported, since the build would
    otherwise replace the old index with one that lacks those files.
    """
    result = IngestResult()
    result.missing_folders = _missing_source_folders(kb.source_folders)
    if strict and result.missing_folders:
        raise _kept_error(
            kb, f"these source folders are not available: {', '.join(result.missing_folders)}"
        )
    indexed_mtimes = kb_index.indexed_source_mtimes(conn)
    seen_paths: set[str] = set()
    to_index: list[tuple[Path, float, bool]] = []

    discovery = _discover_files(kb.source_folders)
    if strict and discovery.blocked:
        blocked = ", ".join(sorted({str(folder) for folder in discovery.blocked})[:5])
        raise _kept_error(kb, f"these folders could not be listed: {blocked}")
    configured_roots = [_resolved_folder(folder) for folder in kb.source_folders]
    for path in discovery.files:
        key = str(path)
        already_indexed = key in indexed_mtimes
        # This stat() sat outside the try below, so a file deleted (or a
        # network share unmounted) between discovery and this check raised
        # straight out of _run_ingest and aborted the whole pass — the one
        # thing every other failure here is careful not to do. It's also
        # what decides whether the file still exists at all, so it happens
        # before seen_paths records it: a file that has genuinely vanished
        # should be pruned from the index below, not kept alive by having
        # been discovered a moment earlier.
        try:
            mtime = path.stat().st_mtime
        except OSError as exc:
            result.skipped_files.append(f"{key}: {exc}")
            continue

        seen_paths.add(key)
        if not force and already_indexed and indexed_mtimes[key] == mtime:
            continue  # unchanged since the last build/update — skip re-embedding it
        to_index.append((path, mtime, already_indexed))

    total = len(to_index)
    _report_progress(on_progress, 0, total)
    for done, (path, mtime, already_indexed) in enumerate(to_index, start=1):
        key = str(path)
        try:
            count = await _ingest_file(
                conn, path, mtime=mtime, kb=kb, embeddings_provider=embeddings_provider
            )
        except _EmbeddingFailedError as exc:
            if strict:
                raise _kept_error(kb, f"{key} could not be embedded ({exc})") from exc
            result.skipped_files.append(f"{key}: {exc}")
            _report_progress(on_progress, done, total)
            continue
        except Exception as exc:  # noqa: BLE001 - one bad file must not abort a pass over many
            # Deliberately broad, not just (OSError, UnsupportedDocumentFormatError):
            # verified a real corrupt-but-.pdf-named file raises
            # pymupdf.FileDataError, a library-specific exception type that
            # isn't a subclass of either — the same "a crash from one item
            # must not take down the whole batch" reasoning
            # aida.core.agent.AgentLoop._run_turns already documents for
            # tool calls applies here across potentially hundreds of files.
            result.skipped_files.append(f"{key}: {exc}")
            _report_progress(on_progress, done, total)
            continue

        (result.updated_files if already_indexed else result.added_files).append(key)
        result.chunk_count += count
        _report_progress(on_progress, done, total)

    # Prune what this pass confirmed is gone, and what is no longer in the
    # knowledge base's sources at all. A file under a configured source
    # that could not be listed this pass (an unplugged drive, a dropped
    # share, a folder without permission) is kept and reported as
    # unverified: "could not look" is not "deleted", and keeping the
    # offline copy is what the index is for.
    for indexed_path in set(indexed_mtimes) - seen_paths:
        candidate = Path(indexed_path)
        in_sources = any(_is_under(candidate, root) for root in configured_roots)
        listed = any(_is_under(candidate, root) for root in discovery.enumerated_roots) and not any(
            _is_under(candidate, folder) for folder in discovery.blocked
        )
        if not in_sources or listed:
            kb_index.delete_source(conn, indexed_path)
            result.removed_files.append(indexed_path)
        else:
            result.unverified_files.append(indexed_path)

    result.unreadable_folders = sorted({str(folder) for folder in discovery.blocked})
    if result.unreadable_folders:
        logger.warning(
            "%d folder(s) in knowledge base %r could not be listed: %s",
            len(result.unreadable_folders),
            kb.name,
            ", ".join(result.unreadable_folders[:5]),
        )

    if result.unverified_files:
        result.unverified_files.sort()
        logger.warning(
            "%d indexed file(s) could not be re-checked because their source folder was "
            "unavailable this pass — keeping their chunks rather than pruning them",
            len(result.unverified_files),
        )

    return result


async def rebuild(
    conn: sqlite3.Connection,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
    *,
    on_progress: IngestProgress | None = None,
) -> IngestResult:
    """Full re-ingest: every discovered file is (re-)chunked and
    (re-)embedded regardless of whether its mtime already matches the
    index, and anything indexed but no longer discovered is pruned.
    ``on_progress(done, total)`` is called before the first file and after
    each one."""
    return await _run_ingest(conn, kb, embeddings_provider, force=True, on_progress=on_progress)


async def update(
    conn: sqlite3.Connection,
    kb: KnowledgeBaseConfig,
    embeddings_provider: EmbeddingsProvider,
    *,
    on_progress: IngestProgress | None = None,
) -> IngestResult:
    """Incremental re-ingest: a file whose mtime matches what's already
    indexed is skipped entirely (no re-embedding cost); new/changed files
    are (re-)ingested; files no longer discovered are pruned.
    ``on_progress(done, total)`` counts only the files that need indexing."""
    return await _run_ingest(conn, kb, embeddings_provider, force=False, on_progress=on_progress)


__all__ = [
    "EMBED_BATCH_SIZE",
    "INGESTIBLE_SUFFIXES",
    "IndexKeptError",
    "IngestProgress",
    "IngestResult",
    "normalize_source_folder",
    "rebuild",
    "update",
]
