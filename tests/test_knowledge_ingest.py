"""Tests for aida.knowledge.rag.ingest — a tiny fixture corpus + the
deterministic MockEmbeddings fake embedder, no network."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from aida.config.settings import KnowledgeBaseConfig
from aida.knowledge.rag import index as kb_index
from aida.knowledge.rag.ingest import (
    EMBED_BATCH_SIZE,
    INGESTIBLE_SUFFIXES,
    normalize_source_folder,
    rebuild,
    update,
)
from aida.providers.mock_embeddings import MockEmbeddings


def _kb(source_folder: Path, **overrides) -> KnowledgeBaseConfig:
    defaults = dict(name="test-kb", source_folders=[str(source_folder)], embedding_profile="mock")
    defaults.update(overrides)
    return KnowledgeBaseConfig(**defaults)


@pytest.mark.asyncio
async def test_rebuild_ingests_every_discovered_file(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_text("# A\n\nContent A.")
    (corpus / "b.txt").write_text("Content B.")
    (corpus / "ignored.png").write_bytes(b"\x89PNG")  # not an ingestible suffix

    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(corpus), MockEmbeddings())

    assert len(result.added_files) == 2
    assert result.chunk_count == 2
    assert kb_index.chunk_count(conn) == 2
    conn.close()


# --- a source_folders entry pointing at a single file, not a folder --------
# (real request: "index just this one file" without making a folder for it —
# previously reported as a missing folder even though the file existed.)


@pytest.mark.asyncio
async def test_rebuild_ingests_a_single_file_source_entry(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    single_file = corpus / "0 Instrument devise notes.md"
    single_file.write_text("# Instrument\n\nDevice notes content.")

    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(single_file), MockEmbeddings())

    assert result.missing_folders == []
    assert result.added_files == [str(single_file)]
    assert result.chunk_count == 1
    conn.close()


@pytest.mark.asyncio
async def test_rebuild_reports_a_single_file_entry_with_a_non_ingestible_suffix_as_missing(
    tmp_path: Path,
):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    image = corpus / "diagram.png"
    image.write_bytes(b"\x89PNG")

    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(image), MockEmbeddings())

    # The path itself exists — it's just not a text format this can chunk —
    # so it's not reported as "missing"; it simply contributes no chunks.
    assert result.missing_folders == []
    assert result.added_files == []
    assert result.chunk_count == 0
    conn.close()


@pytest.mark.asyncio
async def test_update_skips_an_unchanged_single_file_entry(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    single_file = corpus / "notes.md"
    single_file.write_text("# Notes\n\nContent.")

    conn = kb_index.connect(tmp_path / "kb.db")
    kb = _kb(single_file)
    await rebuild(conn, kb, MockEmbeddings())

    embedder = MockEmbeddings()
    result = await update(conn, kb, embedder)

    assert result.added_files == []
    assert embedder.calls == [], "an unchanged single-file entry must not be re-embedded"
    conn.close()


@pytest.mark.asyncio
async def test_rebuild_prunes_files_no_longer_present(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    doomed = corpus / "will_be_deleted.md"
    doomed.write_text("# Doomed\n\nThis file will be removed before the next rebuild.")

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())
    assert kb_index.chunk_count(conn) == 1

    doomed.unlink()
    result = await rebuild(conn, _kb(corpus), MockEmbeddings())

    assert str(doomed) in result.removed_files
    assert kb_index.chunk_count(conn) == 0
    conn.close()


@pytest.mark.asyncio
async def test_update_skips_unchanged_files_no_reembedding(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_text("# A\n\nContent A.")

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    embedder = MockEmbeddings()
    result = await update(conn, _kb(corpus), embedder)

    assert result.added_files == []
    assert result.updated_files == []
    assert embedder.calls == [], "an unchanged file must not be re-embedded"
    conn.close()


@pytest.mark.asyncio
async def test_update_reembeds_only_the_touched_file(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    a = corpus / "a.md"
    a.write_text("# A\n\nOriginal content A.")
    b = corpus / "b.md"
    b.write_text("# B\n\nContent B, never touched.")

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    # Ensure a strictly later mtime than the first write.
    time.sleep(0.05)
    a.write_text("# A\n\nUpdated content A, now different.")

    embedder = MockEmbeddings()
    result = await update(conn, _kb(corpus), embedder)

    assert result.updated_files == [str(a)]
    assert result.added_files == []
    assert embedder.calls == [["Updated content A, now different."]] or all(
        "Updated content" in text for call in embedder.calls for text in call
    )
    stored = kb_index.all_chunks(conn)
    assert any("Updated content A" in c.text for c in stored)
    assert any("Content B" in c.text for c in stored), "the untouched file's chunks must survive"
    conn.close()


@pytest.mark.asyncio
async def test_update_adds_a_new_file_and_removes_a_deleted_one(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    a = corpus / "a.md"
    a.write_text("# A\n\nContent A.")

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    a.unlink()
    b = corpus / "b.md"
    b.write_text("# B\n\nContent B.")

    result = await update(conn, _kb(corpus), MockEmbeddings())

    assert result.added_files == [str(b)]
    assert result.removed_files == [str(a)]
    conn.close()


@pytest.mark.asyncio
async def test_ingest_skips_unreadable_file_without_aborting_the_pass(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "good.md").write_text("# Good\n\nReadable content.")
    bad = corpus / "bad.pdf"
    bad.write_bytes(b"not actually a pdf")  # will fail to parse

    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(corpus), MockEmbeddings())

    assert any("bad.pdf" in entry for entry in result.skipped_files)
    assert any("good.md" in entry for entry in result.added_files)
    conn.close()


def test_ingestible_suffixes_cover_planned_formats():
    for suffix in [".md", ".txt", ".rst", ".py", ".pdf", ".docx"]:
        assert suffix in INGESTIBLE_SUFFIXES


# --- real-use bug: a `file://` URI pasted into source_folders ---------------
# (Obsidian's "Copy as URI"/a file manager's "Copy Path" produces this; a
# knowledge base configured with one silently indexed zero files, with no
# error anywhere, because Path("file:///Users/...").is_dir() is just False.)


def test_normalize_source_folder_strips_file_uri_scheme():
    assert normalize_source_folder("file:///Users/jan/notes") == "/Users/jan/notes"


def test_normalize_source_folder_percent_decodes():
    assert normalize_source_folder("file:///Users/jan/USAXS%20notes") == "/Users/jan/USAXS notes"


def test_normalize_source_folder_leaves_plain_path_alone():
    assert normalize_source_folder("/Users/jan/notes") == "/Users/jan/notes"
    assert normalize_source_folder("  /Users/jan/notes  ") == "/Users/jan/notes"


def test_normalize_source_folder_strips_leading_slash_from_windows_drive_uri():
    """A Windows file URI is `file:///C:/Users/...` — urlparse().path keeps
    the leading slash, giving "/C:/Users/..." which PureWindowsPath parses
    as a *relative* path with a literal folder named "C:", not the C:
    drive. Must be stripped so a Windows user's pasted URI round-trips to a
    real absolute path instead of silently failing the same way the
    un-normalized URI did before this module existed."""
    assert normalize_source_folder("file:///C:/Users/jan/notes") == "C:/Users/jan/notes"
    assert (
        normalize_source_folder("file:///C:/Users/jan/USAXS%20notes") == "C:/Users/jan/USAXS notes"
    )


def test_normalize_source_folder_never_silently_falls_back_to_the_cwd():
    """A malformed file:// string — found via a Windows CI test bug where
    f"file://{windows_path}" glued backslashes straight onto the scheme
    with no "/" boundary — leaves urlparse() with an empty path component.
    Path("") silently resolves to the current working directory; returning
    the unmodified original string instead means the entry fails
    _folder_is_usable and gets reported as missing, rather than silently
    ingesting whatever directory happens to be the cwd."""
    malformed = "file://C:\\Users\\runneradmin\\AppData\\Local\\Temp\\corpus"
    assert normalize_source_folder(malformed) == malformed


@pytest.mark.asyncio
async def test_rebuild_ingests_a_folder_configured_as_a_file_uri(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_text("# A\n\nContent A.")

    conn = kb_index.connect(tmp_path / "kb.db")
    # Path.as_uri() (not f"file://{corpus}") — a real file:// URI needs
    # forward slashes and, on Windows, a leading slash before the drive
    # letter ("file:///C:/Users/..."); naively f-stringing a WindowsPath
    # produces "file://C:\\Users\\..." which urlparse can't parse into a
    # path at all (no "/" after the scheme means the whole remainder is
    # read as netloc, not path) — normalize_source_folder silently fell
    # back to "" -> the current working directory, and ingest picked up
    # the entire repo (169 files) instead of the fixture corpus.
    kb = _kb(corpus, source_folders=[corpus.as_uri()])
    result = await rebuild(conn, kb, MockEmbeddings())

    assert len(result.added_files) == 1
    assert result.missing_folders == []
    conn.close()


@pytest.mark.asyncio
async def test_rebuild_reports_a_folder_that_does_not_exist(tmp_path: Path):
    missing = tmp_path / "does-not-exist"
    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(missing), MockEmbeddings())

    assert result.missing_folders == [str(missing)]
    assert result.added_files == []
    assert result.chunk_count == 0


@pytest.mark.asyncio
async def test_rebuild_with_one_good_and_one_missing_folder_ingests_the_good_one(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_text("# A\n\nContent A.")
    missing = tmp_path / "does-not-exist"

    conn = kb_index.connect(tmp_path / "kb.db")
    kb = _kb(corpus, source_folders=[str(corpus), str(missing)])
    result = await rebuild(conn, kb, MockEmbeddings())

    assert len(result.added_files) == 1
    assert result.missing_folders == [str(missing)]
    conn.close()


@pytest.mark.skipif(
    sys.platform == "win32", reason="chmod-based permission denial isn't meaningful on Windows"
)
@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can list a chmod 000 folder, so there is nothing to deny (e.g. in a container)",
)
@pytest.mark.asyncio
async def test_rebuild_reports_a_folder_it_cannot_actually_list(tmp_path: Path):
    """A folder can pass `is_dir()` while still being unreadable — the case
    found investigating a real report: a cloud-synced (iCloud Drive)
    Obsidian vault raised `PermissionError` the moment something tried to
    enumerate it, well after the `file://` URI bug (fixed separately) had
    already been ruled out. Simulated here with chmod rather than an actual
    cloud mount."""
    unreadable = tmp_path / "unreadable"
    unreadable.mkdir()
    (unreadable / "a.md").write_text("# A\n\nContent A.")
    os.chmod(unreadable, 0o000)
    try:
        conn = kb_index.connect(tmp_path / "kb.db")
        result = await rebuild(conn, _kb(unreadable), MockEmbeddings())

        assert result.missing_folders == [str(unreadable)]
        assert result.added_files == []
        conn.close()
    finally:
        os.chmod(unreadable, 0o755)  # so tmp_path cleanup can actually remove it


# --- embedding batching ----------------------------------------------------
#
# Review finding: every chunk of a file went into one embeddings.create
# call. A 200-page PDF at chunk_size 1000 is ~1000 inputs in a single
# request — over Ollama's practical limit and near OpenAI's — so the request
# failed and, since ingest records a failing file as skipped, the whole
# document was silently dropped from the index.


class _BatchRecordingEmbeddings(MockEmbeddings):
    """MockEmbeddings that remembers the size of each request it received."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.batch_sizes: list[int] = []

    async def embed(self, texts):
        self.batch_sizes.append(len(texts))
        return await super().embed(texts)


@pytest.mark.asyncio
async def test_a_large_file_is_embedded_in_bounded_batches(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    # ~300 chunks at chunk_size 100.
    (corpus / "big.txt").write_text("\n\n".join(f"paragraph {i} " + "x" * 90 for i in range(300)))

    embedder = _BatchRecordingEmbeddings()
    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(corpus, chunk_size=100, chunk_overlap=10), embedder)
    conn.close()

    assert result.skipped_files == []
    assert result.chunk_count > EMBED_BATCH_SIZE
    assert len(embedder.batch_sizes) > 1  # actually split, not one giant call
    assert max(embedder.batch_sizes) <= EMBED_BATCH_SIZE
    assert sum(embedder.batch_sizes) == result.chunk_count  # every chunk embedded exactly once


@pytest.mark.asyncio
async def test_batching_preserves_chunk_order(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "big.txt").write_text("\n\n".join(f"paragraph {i} " + "y" * 90 for i in range(150)))

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus, chunk_size=100, chunk_overlap=10), MockEmbeddings())
    rows = conn.execute(
        "SELECT chunk_index FROM chunks WHERE source_path = ? ORDER BY rowid",
        [str(corpus / "big.txt")],
    ).fetchall()
    conn.close()

    assert [row[0] for row in rows] == sorted(row[0] for row in rows)


# --- a file that disappears mid-pass --------------------------------------
#
# Review finding: this path.stat() sat outside the try, so a file deleted
# between discovery and the mtime check raised straight out of _run_ingest
# and aborted the entire pass, rather than skipping the one file.


@pytest.mark.asyncio
async def test_a_file_deleted_between_discovery_and_stat_skips_only_that_file(
    tmp_path: Path, monkeypatch
):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.txt").write_text("Content A.")
    doomed = corpus / "gone.txt"
    doomed.write_text("Content B.")
    (corpus / "c.txt").write_text("Content C.")

    # Let discovery see the file (that pass stats it once, via is_file()),
    # then make it vanish — the exact window the bug lived in.
    real_stat = Path.stat
    seen: dict[str, int] = {}

    def _stat(self, *args, **kwargs):
        if self == doomed:
            seen[str(self)] = seen.get(str(self), 0) + 1
            if seen[str(self)] > 1:
                raise FileNotFoundError(2, "No such file or directory", str(doomed))
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", _stat)

    conn = kb_index.connect(tmp_path / "kb.db")
    result = await rebuild(conn, _kb(corpus), MockEmbeddings())
    conn.close()

    assert sorted(Path(p).name for p in result.added_files) == ["a.txt", "c.txt"]
    assert len(result.skipped_files) == 1
    assert "gone.txt" in result.skipped_files[0]


# --- progress and cancellation (the panel's "N of M files" and Cancel) ----


@pytest.mark.asyncio
async def test_progress_counts_only_the_files_a_pass_indexes(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for name in ("a.md", "b.md", "c.md"):
        (corpus / name).write_text(f"# {name}\n\ntext")
    conn = kb_index.connect(tmp_path / "kb.db")
    seen: list[tuple[int, int]] = []
    await rebuild(conn, _kb(corpus), MockEmbeddings(), on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(0, 3), (1, 3), (2, 3), (3, 3)]

    time.sleep(0.01)
    (corpus / "b.md").write_text("# b\n\nchanged")
    os.utime(corpus / "b.md", (time.time() + 5, time.time() + 5))
    seen.clear()
    await update(conn, _kb(corpus), MockEmbeddings(), on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(0, 1), (1, 1)]
    conn.close()


@pytest.mark.asyncio
async def test_a_cancelled_pass_keeps_the_files_it_finished(tmp_path: Path):
    import asyncio

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for name in ("a.md", "b.md", "c.md"):
        (corpus / name).write_text(f"# {name}\n\ntext")
    conn = kb_index.connect(tmp_path / "kb.db")
    task: asyncio.Task | None = None

    def stop_after_first(done: int, _total: int) -> None:
        if done == 1 and task is not None:
            task.cancel()

    task = asyncio.ensure_future(
        rebuild(conn, _kb(corpus), MockEmbeddings(), on_progress=stop_after_first)
    )
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(kb_index.indexed_source_mtimes(conn)) == 1

    result = await update(conn, _kb(corpus), MockEmbeddings())
    assert len(result.added_files) == 2  # carries on with the rest
    conn.close()


# --- index consistency across embedding and chunk settings -----------------


def _write_corpus(corpus: Path, names: tuple[str, ...] = ("a.md", "b.md", "c.md")) -> None:
    corpus.mkdir()
    for name in names:
        (corpus / name).write_text(f"# {name}\n\ntext about {name}")


async def _cancelled_rebuild(conn, kb, embedder, *, after: int) -> None:
    import asyncio

    task: asyncio.Task | None = None

    def stop(done: int, _total: int) -> None:
        if done == after and task is not None:
            task.cancel()

    task = asyncio.ensure_future(rebuild(conn, kb, embedder, on_progress=stop))
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_a_cancelled_profile_switch_keeps_the_old_index_whole(tmp_path: Path):
    """The new index is built beside the old one; cancelling leaves the
    old one exactly as it was, and the next Update builds the new one."""
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))
    fingerprint_a = kb_index.build_fingerprint(conn)

    kb_b = _kb(corpus, embedding_profile="B")
    await _cancelled_rebuild(conn, kb_b, MockEmbeddings(dim=32), after=1)
    assert kb_index.embedding_sizes(conn) == {64}
    assert len(kb_index.indexed_source_mtimes(conn)) == 3
    assert kb_index.build_fingerprint(conn) == fingerprint_a
    assert not kb_index.build_file_for(tmp_path / "kb.db").exists()

    result = await update(conn, kb_b, MockEmbeddings(dim=32))
    assert result.index_rebuilt is True
    assert len(result.added_files) == 3
    assert kb_index.embedding_sizes(conn) == {32}
    assert len(kb_index.indexed_source_mtimes(conn)) == 3
    conn.close()


@pytest.mark.asyncio
async def test_a_model_switch_with_the_same_profile_and_dimension_reindexes(tmp_path: Path):
    class OtherModel(MockEmbeddings):
        @property
        def model_identity(self) -> str:
            return "other-model"

    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    result = await update(conn, _kb(corpus), OtherModel())
    assert result.index_rebuilt is True
    assert len(result.added_files) == 3
    assert kb_index.build_fingerprint(conn)["embedding_model"] == "other-model"
    conn.close()


@pytest.mark.asyncio
async def test_an_embedding_failure_during_a_profile_switch_keeps_the_old_index(
    tmp_path: Path,
):
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))

    class FailsOnB(MockEmbeddings):
        async def embed(self, texts):
            if any("b.md" in text for text in texts):
                raise RuntimeError("embedding service error")
            return await super().embed(texts)

    from aida.knowledge.rag.ingest import IndexKeptError

    kb_b = _kb(corpus, embedding_profile="B")
    with pytest.raises(IndexKeptError, match="b.md could not be embedded"):
        await rebuild(conn, kb_b, FailsOnB(dim=32))
    assert kb_index.embedding_sizes(conn) == {64}
    assert len(kb_index.indexed_source_mtimes(conn)) == 3
    assert not kb_index.build_file_for(tmp_path / "kb.db").exists()

    retry = await update(conn, kb_b, MockEmbeddings(dim=32))
    assert len(retry.added_files) == 3
    assert kb_index.embedding_sizes(conn) == {32}
    conn.close()


@pytest.mark.asyncio
async def test_changed_chunk_settings_reindex_on_update(tmp_path: Path):
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    unchanged = await update(conn, _kb(corpus), MockEmbeddings())
    assert unchanged.index_rebuilt is False and unchanged.added_files == []

    result = await update(conn, _kb(corpus, chunk_size=500), MockEmbeddings())
    assert result.index_rebuilt is True
    assert len(result.added_files) == 3
    conn.close()


@pytest.mark.asyncio
async def test_changed_settings_with_the_endpoint_down_keep_the_index(tmp_path: Path):
    """An Update after a chunk-size change, with the endpoint down, fails
    and leaves every chunk in place."""
    from aida.knowledge.rag.ingest import IndexKeptError

    class Down(MockEmbeddings):
        async def embed(self, texts):
            raise ConnectionError("connection refused")

    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())
    chunks_before = kb_index.chunk_count(conn)
    fingerprint_before = kb_index.build_fingerprint(conn)
    assert chunks_before > 0

    with pytest.raises(IndexKeptError, match="connection refused"):
        await update(conn, _kb(corpus, chunk_size=500), Down())

    assert kb_index.chunk_count(conn) == chunks_before
    assert len(kb_index.indexed_source_mtimes(conn)) == 3
    assert kb_index.build_fingerprint(conn) == fingerprint_before
    conn.close()


@pytest.mark.asyncio
async def test_an_index_from_before_fingerprints_is_kept_when_its_profile_matches(
    tmp_path: Path,
):
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())
    conn.execute("DELETE FROM meta WHERE key = 'build_fingerprint'")
    conn.commit()

    result = await update(conn, _kb(corpus), MockEmbeddings())
    assert result.index_rebuilt is False
    assert result.added_files == [] and result.updated_files == []
    assert kb_index.build_fingerprint(conn) is not None
    conn.close()


@pytest.mark.asyncio
async def test_a_reader_sees_the_old_index_during_the_build_and_the_new_one_after(
    tmp_path: Path,
):
    """A running chat keeps its own connection to the index file. While the
    new index is built it still searches the old one, and afterwards it
    sees the new one, without reopening anything."""
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    path = tmp_path / "kb.db"
    conn = kb_index.connect(path)
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))
    chat = kb_index.connect(path)
    seen_during: list[set[int]] = []

    def watch(done: int, _total: int) -> None:
        seen_during.append(kb_index.embedding_sizes(chat))

    await rebuild(
        conn, _kb(corpus, embedding_profile="B"), MockEmbeddings(dim=32), on_progress=watch
    )
    assert seen_during and all(sizes == {64} for sizes in seen_during)
    assert kb_index.embedding_sizes(chat) == {32}
    assert len(kb_index.indexed_source_mtimes(chat)) == 3
    assert kb_index.build_fingerprint(chat)["embedding_profile"] == "B"
    assert not kb_index.build_file_for(path).exists()
    chat.close()
    conn.close()


@pytest.mark.asyncio
async def test_a_chats_vector_cache_reloads_after_a_same_size_rebuild(tmp_path: Path):
    """A model switch over the same files gives the same number of chunks;
    the chat's cache must still notice and reload."""
    from aida.knowledge.rag.retrieval import VectorCache

    class OtherModel(MockEmbeddings):
        @property
        def model_identity(self) -> str:
            return "other-model"

        async def embed(self, texts):
            return [[-value for value in vector] for vector in await super().embed(texts)]

    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    path = tmp_path / "kb.db"
    conn = kb_index.connect(path)
    await rebuild(conn, _kb(corpus), MockEmbeddings())
    chat = kb_index.connect(path)
    cache = VectorCache()
    cache.refresh(chat)
    before = (cache.signature, cache.row_ids)

    await update(conn, _kb(corpus), OtherModel())
    cache.refresh(chat)
    assert kb_index.chunk_count(chat) == len(before[1])  # same size
    assert cache.signature != before[0]
    assert min(cache.row_ids) > max(before[1])  # ids are never reused
    chat.close()
    conn.close()


@pytest.mark.asyncio
async def test_a_missing_source_folder_during_a_switch_keeps_the_old_index(tmp_path: Path):
    """A new index built without an unplugged drive's files would replace
    the old one that has them; the old one is kept instead."""
    from aida.knowledge.rag.ingest import IndexKeptError

    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    offline = tmp_path / "offline"
    _write_corpus(offline, names=("d.md",))
    kb_a = _kb(corpus, embedding_profile="A", source_folders=[str(corpus), str(offline)])
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, kb_a, MockEmbeddings(dim=64))
    for child in offline.iterdir():
        child.unlink()
    offline.rmdir()

    kb_b = _kb(corpus, embedding_profile="B", source_folders=[str(corpus), str(offline)])
    with pytest.raises(IndexKeptError, match="not available"):
        await update(conn, kb_b, MockEmbeddings(dim=32))
    assert kb_index.embedding_sizes(conn) == {64}
    assert len(kb_index.indexed_source_mtimes(conn)) == 4
    conn.close()


@pytest.mark.asyncio
async def test_an_unreadable_file_is_skipped_and_the_switch_still_completes(tmp_path: Path):
    """A file that cannot be read is skipped in any pass; it does not stop
    the new index from replacing the old one."""
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))
    (corpus / "broken.pdf").write_bytes(b"not a pdf at all")

    result = await rebuild(conn, _kb(corpus, embedding_profile="B"), MockEmbeddings(dim=32))
    assert result.index_rebuilt is True
    assert len(result.skipped_files) == 1 and "broken.pdf" in result.skipped_files[0]
    assert kb_index.embedding_sizes(conn) == {32}
    assert len(kb_index.indexed_source_mtimes(conn)) == 3
    conn.close()


@pytest.mark.asyncio
async def test_a_switch_reports_files_the_new_index_no_longer_holds(tmp_path: Path):
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))
    (corpus / "c.md").unlink()

    result = await update(conn, _kb(corpus, embedding_profile="B"), MockEmbeddings(dim=32))
    assert result.removed_files == [str(corpus / "c.md")]
    assert len(result.added_files) == 2
    conn.close()


@pytest.mark.asyncio
async def test_a_leftover_build_file_is_replaced_by_the_next_build(tmp_path: Path):
    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    path = tmp_path / "kb.db"
    conn = kb_index.connect(path)
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))
    kb_index.build_file_for(path).write_bytes(b"left by a crash")

    result = await update(conn, _kb(corpus, embedding_profile="B"), MockEmbeddings(dim=32))
    assert result.index_rebuilt is True
    assert kb_index.embedding_sizes(conn) == {32}
    assert not kb_index.build_file_for(path).exists()
    conn.close()


@pytest.mark.asyncio
async def test_an_in_memory_index_is_rebuilt_too(tmp_path: Path):
    import sqlite3

    corpus = tmp_path / "corpus"
    _write_corpus(corpus)
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    kb_index._migrate(conn)
    await rebuild(conn, _kb(corpus, embedding_profile="A"), MockEmbeddings(dim=64))

    result = await update(conn, _kb(corpus, embedding_profile="B"), MockEmbeddings(dim=32))
    assert result.index_rebuilt is True
    assert kb_index.embedding_sizes(conn) == {32}
    conn.close()


# --- pruning sources that are no longer configured -------------------------


@pytest.mark.asyncio
async def test_narrowing_the_sources_to_one_file_removes_the_others_text(tmp_path: Path):
    from aida.knowledge.rag.retrieval import retrieve

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "kept.md").write_text("# Kept\n\nbeamline alignment notes")
    (corpus / "excluded.md").write_text("# Excluded\n\nconfidential proposal draft")
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    result = await rebuild(conn, _kb(corpus / "kept.md"), MockEmbeddings())
    assert result.removed_files == [str(corpus / "excluded.md")]
    assert result.unverified_files == []
    passages = await retrieve(
        conn,
        "confidential proposal draft",
        embeddings_provider=MockEmbeddings(),
        embedding_profile_name="mock",
        top_k=10,
        score_threshold=-1.0,  # every stored chunk, however unrelated
    )
    assert [p.source_path for p in passages] == [str(corpus / "kept.md")]
    conn.close()


@pytest.mark.asyncio
async def test_removing_one_of_two_folders_removes_its_files(tmp_path: Path):
    first = tmp_path / "first"
    first.mkdir()
    (first / "a.md").write_text("# A\n\nstays")
    second = tmp_path / "second"
    second.mkdir()
    (second / "b.md").write_text("# B\n\ngoes")
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(first, source_folders=[str(first), str(second)]), MockEmbeddings())

    result = await update(conn, _kb(first), MockEmbeddings())
    assert result.removed_files == [str(second / "b.md")]
    assert list(kb_index.indexed_source_mtimes(conn)) == [str(first / "a.md")]
    conn.close()


@pytest.mark.asyncio
async def test_a_still_configured_offline_folder_keeps_its_files(tmp_path: Path):
    first = tmp_path / "first"
    first.mkdir()
    (first / "a.md").write_text("# A\n\nhere")
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / "b.md").write_text("# B\n\non the drive")
    kb = _kb(first, source_folders=[str(first), str(drive)])
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, kb, MockEmbeddings())

    drive.rename(tmp_path / "drive-unplugged")
    result = await rebuild(conn, kb, MockEmbeddings())
    assert result.removed_files == []
    assert result.unverified_files == [str(drive / "b.md")]
    assert len(kb_index.indexed_source_mtimes(conn)) == 2
    conn.close()


# --- a subfolder that cannot be listed -------------------------------------


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 000 does not block listing on Windows or for root",
)
@pytest.mark.asyncio
async def test_an_unreadable_subfolder_keeps_its_files_and_is_reported(tmp_path: Path):
    corpus = tmp_path / "corpus"
    sub = corpus / "sub"
    sub.mkdir(parents=True)
    (corpus / "top.md").write_text("# Top\n\ntop")
    gone = corpus / "gone.md"
    gone.write_text("# Gone\n\ndeleted later")
    (sub / "nested.md").write_text("# Nested\n\nnested")
    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), MockEmbeddings())

    gone.unlink()
    os.chmod(sub, 0o000)
    try:
        result = await update(conn, _kb(corpus), MockEmbeddings())
    finally:
        os.chmod(sub, 0o755)
    assert result.removed_files == [str(gone)]
    assert result.unverified_files == [str(sub / "nested.md")]
    assert result.unreadable_folders == [str(sub)]
    assert str(sub / "nested.md") in kb_index.indexed_source_mtimes(conn)
    conn.close()


def test_walking_a_folder_reports_a_subfolder_it_could_not_list(tmp_path: Path, monkeypatch):
    from aida.knowledge.rag import ingest

    (tmp_path / "a.md").write_text("a")
    blocked = tmp_path / "blocked"

    def fake_walk(root, onerror=None):
        onerror(PermissionError(13, "Permission denied", str(blocked)))
        yield str(root), ["blocked"], ["a.md"]

    monkeypatch.setattr(ingest.os, "walk", fake_walk)
    files, unreadable = ingest._walk_folder(tmp_path)
    assert files == [tmp_path / "a.md"]
    assert unreadable == [blocked]


# --- a file edited while it is being embedded ------------------------------


@pytest.mark.asyncio
async def test_a_file_edited_during_embedding_is_indexed_again_on_update(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    note = corpus / "note.md"
    note.write_text("# Note\n\nold instructions")

    class EditsWhileEmbedding(MockEmbeddings):
        async def embed(self, texts):
            note.write_text("# Note\n\nnew instructions")
            os.utime(note, (time.time() + 10, time.time() + 10))
            return await super().embed(texts)

    conn = kb_index.connect(tmp_path / "kb.db")
    await rebuild(conn, _kb(corpus), EditsWhileEmbedding())

    result = await update(conn, _kb(corpus), MockEmbeddings())
    assert result.updated_files == [str(note)]
    texts = [chunk.text for chunk in kb_index.all_chunks(conn)]
    assert any("new instructions" in text for text in texts)
    conn.close()
