"""SQLite storage for one knowledge base's chunks + embeddings (Phase 8).

Deliberately its own small schema and its own ``connect()`` — not
``aida.persistence.db.connect()``, which bakes in *that* module's own
conversations/messages/artifacts schema via its migration list; reusing it
here would create those unrelated tables inside every knowledge base's own
db file. Same ``PRAGMA user_version`` + migrations-dict *pattern*, applied
independently, one file per knowledge base
(``aida.config.paths.knowledge_db_path``).

Embeddings are stored as raw little-endian float32 bytes (``struct.pack``)
— no numpy dependency needed for storage, matching this phase's "minimal,
no vector DB" decision (see planning/completed/phase08_rag.md).
"""

from __future__ import annotations

import json
import sqlite3
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aida.persistence.migrate import apply_migrations

CURRENT_SCHEMA_VERSION = 1

_MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_path TEXT NOT NULL,
        heading TEXT,
        chunk_index INTEGER NOT NULL,
        mtime REAL NOT NULL,
        text TEXT NOT NULL,
        embedding BLOB NOT NULL
    );

    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_chunks_source_path ON chunks(source_path);
    """,
}

#: The ``meta`` key recording which embedding profile last built (or
#: extended) this index — the "guard" task item: querying with a different
#: profile than the one that built the index is a nonsense comparison
#: (different models' vector spaces aren't comparable), so retrieval checks
#: this before running similarity search.
_EMBEDDING_PROFILE_META_KEY = "embedding_profile"

#: The ``meta`` key holding, as JSON, what every chunk in the index was
#: built with: embedding profile, embedding model, chunk size and overlap
#: (``aida.knowledge.rag.ingest``). Ingest clears the index before adding
#: a chunk built any other way, so the chunks never mix two of them.
_BUILD_FINGERPRINT_META_KEY = "build_fingerprint"


@dataclass
class StoredChunk:
    """One chunk as read back from the index, embedding included — what
    ``aida.knowledge.rag.retrieval`` loads into memory to rank."""

    source_path: str
    heading: str | None
    chunk_index: int
    text: str
    embedding: list[float]


def pack_embedding(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_embedding(blob: bytes) -> list[float]:
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def connect(path: Path) -> sqlite3.Connection:
    """Open (creating the file and/or migrating the schema if needed) one
    knowledge base's index. Rows come back as ``sqlite3.Row``, same
    dict-like access convention as ``aida.persistence.db.connect``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    _migrate(conn)
    return conn


#: Appended to an index file's name for the index built beside it when its
#: settings changed (``aida.knowledge.rag.ingest``). Exists only while that
#: build runs; a leftover from an interrupted build is removed by the next.
BUILD_FILE_SUFFIX = ".building"


def database_file(conn: sqlite3.Connection) -> Path | None:
    """The file ``conn`` has open as its main database, or ``None`` for an
    in-memory one."""
    row = conn.execute("PRAGMA database_list").fetchone()
    file = row[2] if row is not None else ""
    return Path(file) if file else None


def build_file_for(index_path: Path) -> Path:
    """Where the index replacing ``index_path`` is built."""
    return index_path.with_name(index_path.name + BUILD_FILE_SUFFIX)


def open_build_target(index_path: Path | None) -> sqlite3.Connection:
    """An empty index to build a replacement for ``index_path`` in: the
    file beside it, or memory when ``index_path`` is ``None``. A leftover
    file from an interrupted build is removed first."""
    if index_path is None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _migrate(conn)
        return conn
    build_path = build_file_for(index_path)
    build_path.unlink(missing_ok=True)
    return connect(build_path)


def continue_chunk_ids(target: sqlite3.Connection, source: sqlite3.Connection) -> None:
    """Make ``target``'s next chunk id follow the highest ``source`` ever
    used, so ids are never reused when ``target`` replaces ``source``.

    A chat's vector cache (``aida.knowledge.rag.retrieval.VectorCache``)
    reloads when the row count or the highest id changes; a replacement
    numbered from 1 again could match both and leave the chat scoring
    against the old vectors.
    """
    row = source.execute(
        "SELECT MAX(seq) FROM (SELECT seq FROM sqlite_sequence WHERE name = 'chunks' "
        "UNION ALL SELECT MAX(id) FROM chunks)"
    ).fetchone()
    highest = int(row[0] or 0) if row is not None else 0
    target.execute("DELETE FROM sqlite_sequence WHERE name = 'chunks'")
    target.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('chunks', ?)", (highest,))
    target.commit()


def copy_index_into(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """Replace everything in ``target`` with the content of ``source``.

    SQLite's backup, in one step: a single write transaction on ``target``,
    so a reader sees the old index or the new one, never a mix. No file is
    renamed, so it works while other connections (a running chat) have the
    target open, also on Windows, and they see the new index afterwards.
    """
    source.commit()
    target.commit()
    source.backup(target, pages=-1)


def _migrate(conn: sqlite3.Connection) -> None:
    apply_migrations(
        conn, _MIGRATIONS, CURRENT_SCHEMA_VERSION, database_label="Knowledge-base index"
    )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def embedding_profile_used(conn: sqlite3.Connection) -> str | None:
    """Which embedding profile built this index, or ``None`` for an empty/
    never-built one."""
    return get_meta(conn, _EMBEDDING_PROFILE_META_KEY)


def build_fingerprint(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """What the index's chunks were built with (see
    ``_BUILD_FINGERPRINT_META_KEY``), or None for an index built before
    this was recorded."""
    raw = get_meta(conn, _BUILD_FINGERPRINT_META_KEY)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def set_build_fingerprint(conn: sqlite3.Connection, fingerprint: dict[str, Any]) -> None:
    set_meta(conn, _BUILD_FINGERPRINT_META_KEY, json.dumps(fingerprint, sort_keys=True))
    conn.commit()


def clear_index(
    conn: sqlite3.Connection, *, fingerprint: dict[str, Any], embedding_profile: str
) -> None:
    """Delete every chunk and record what the chunks added next are built
    with, in one transaction."""
    conn.execute("DELETE FROM chunks")
    set_meta(conn, _EMBEDDING_PROFILE_META_KEY, embedding_profile)
    set_meta(conn, _BUILD_FINGERPRINT_META_KEY, json.dumps(fingerprint, sort_keys=True))
    conn.commit()


def embedding_sizes(conn: sqlite3.Connection) -> set[int]:
    """The distinct vector lengths stored; more than one means the index
    mixes embedding models."""
    rows = conn.execute("SELECT DISTINCT length(embedding) FROM chunks").fetchall()
    return {row[0] // 4 for row in rows}


def replace_file_chunks(
    conn: sqlite3.Connection,
    *,
    source_path: str,
    mtime: float,
    chunks_with_embeddings: list[tuple[object, list[float]]],
    embedding_profile: str,
) -> None:
    """Delete a file's existing chunks (if any) and insert its current
    ones — the unit of work for both a first-time ingest and a re-ingest of
    a changed file. ``chunks_with_embeddings`` pairs each
    ``aida.knowledge.rag.chunking.Chunk`` with its embedding vector, same
    order. Recording ``embedding_profile`` on every call (not just once)
    means the guard reflects whichever profile most recently touched the
    index, matching "rebuilt per profile" from the phase's acceptance
    criteria.
    """
    conn.execute("DELETE FROM chunks WHERE source_path = ?", (source_path,))
    conn.executemany(
        "INSERT INTO chunks (source_path, heading, chunk_index, mtime, text, embedding) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                source_path,
                chunk.heading,
                chunk.chunk_index,
                mtime,
                chunk.text,
                pack_embedding(vector),
            )
            for chunk, vector in chunks_with_embeddings
        ],
    )
    set_meta(conn, _EMBEDDING_PROFILE_META_KEY, embedding_profile)
    conn.commit()


def delete_source(conn: sqlite3.Connection, source_path: str) -> None:
    """Remove every chunk belonging to a file — used when ingest notices a
    previously-indexed file no longer exists."""
    conn.execute("DELETE FROM chunks WHERE source_path = ?", (source_path,))
    conn.commit()


def indexed_source_mtimes(conn: sqlite3.Connection) -> dict[str, float]:
    """``{source_path: mtime}`` for every distinct file currently indexed —
    what ``aida.knowledge.rag.ingest``'s incremental-update pass diffs
    against the folder's real files."""
    rows = conn.execute(
        "SELECT source_path, MAX(mtime) AS mtime FROM chunks GROUP BY source_path"
    ).fetchall()
    return {row["source_path"]: row["mtime"] for row in rows}


def all_chunks(conn: sqlite3.Connection) -> list[StoredChunk]:
    """Every chunk + its embedding — what retrieval loads into memory to
    rank against a query. Fine at the corpus sizes this phase targets
    (hundreds to low thousands of chunks per knowledge base); a knowledge
    base that grows far beyond that is a documented follow-up, not handled
    here (see planning/completed/phase08_rag.md)."""
    rows = conn.execute(
        "SELECT source_path, heading, chunk_index, text, embedding FROM chunks"
    ).fetchall()
    return [
        StoredChunk(
            source_path=row["source_path"],
            heading=row["heading"],
            chunk_index=row["chunk_index"],
            text=row["text"],
            embedding=unpack_embedding(row["embedding"]),
        )
        for row in rows
    ]


def chunk_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]


__all__ = [
    "BUILD_FILE_SUFFIX",
    "CURRENT_SCHEMA_VERSION",
    "StoredChunk",
    "all_chunks",
    "build_file_for",
    "build_fingerprint",
    "chunk_count",
    "clear_index",
    "connect",
    "continue_chunk_ids",
    "copy_index_into",
    "database_file",
    "delete_source",
    "embedding_profile_used",
    "embedding_sizes",
    "get_meta",
    "indexed_source_mtimes",
    "open_build_target",
    "pack_embedding",
    "replace_file_chunks",
    "set_build_fingerprint",
    "set_meta",
    "unpack_embedding",
]
