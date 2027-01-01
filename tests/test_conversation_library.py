"""``aida.ui.conversation_library.ConversationLibrary``, without a window."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from aida.persistence.store import TITLE_MANUAL, ConversationStore
from aida.providers.base import Message
from aida.ui.conversation_library import ConversationLibrary

OLD = "2026-01-01T00:00:00+00:00"
NEW = "2026-12-30T00:00:00+00:00"


def _library(tmp_path: Path) -> tuple[ConversationLibrary, Path]:
    db = tmp_path / "aida.db"
    return ConversationLibrary(lambda: tmp_path / "records", db_path=db), db


def _conversation(db: Path, *, when: str = NEW, text: str | None = "hi", user=None) -> str:
    with ConversationStore(db) as store:
        conv = store.create_conversation(timestamp=when, title="t", user=user)
        if text is not None:
            store.append_message(conv, Message(role="user", content=text), timestamp=when)
    return conv


def _get(db: Path, conv: str):
    with ConversationStore(db) as store:
        return store.get_conversation(conv)


def test_listing_merges_remembered_and_used_names(tmp_path: Path):
    library, db = _library(tmp_path)
    _conversation(db, user="Jan")
    summaries, names = library.listing(["jan", "Eva"])
    assert len(summaries) == 1
    assert names == ["Eva", "Jan"]  # case-insensitive union, the database's spelling
    assert library.known_users(["Eva"]) == ["Eva", "Jan"]


def test_rename_locks_the_title(tmp_path: Path):
    library, db = _library(tmp_path)
    conv = _conversation(db)
    library.rename(conv, "Scheduling")
    summary = _get(db, conv)
    assert summary.title == "Scheduling" and summary.title_source == TITLE_MANUAL


def test_pin_archive_and_move(tmp_path: Path):
    library, db = _library(tmp_path)
    a, b = _conversation(db), _conversation(db)
    library.set_pinned([a], True)
    library.set_archived([b], True)
    assert _get(db, a).pinned and _get(db, b).archived
    assert library.move_to_user([a, b], "Eva") == 2
    assert _get(db, a).user == "Eva"


def test_search_finds_message_text(tmp_path: Path):
    library, db = _library(tmp_path)
    conv = _conversation(db, text="background subtraction for AgBehenate")
    _conversation(db, text="something else")
    assert library.search("AgBehenate") == {conv}


def test_delete_and_delete_if_empty(tmp_path: Path):
    library, db = _library(tmp_path)
    used, empty = _conversation(db), _conversation(db, text=None)
    assert library.delete_if_empty(used) is False
    assert library.delete_if_empty(empty) is True
    assert library.delete_if_empty(None) is False
    assert _get(db, empty) is None
    library.delete([used])
    assert _get(db, used) is None


def test_clean_up_keeps_recent_pinned_and_archived(tmp_path: Path):
    library, db = _library(tmp_path)
    stale = _conversation(db, when=OLD)
    pinned = _conversation(db, when=OLD)
    archived = _conversation(db, when=OLD)
    recent = _conversation(db, when=NEW)
    library.set_pinned([pinned], True)
    library.set_archived([archived], True)

    deleted = library.clean_up_older_than(30, now=datetime(2027, 1, 1, tzinfo=UTC))
    assert deleted == 1
    assert _get(db, stale) is None
    assert all(_get(db, c) is not None for c in (pinned, archived, recent))
