from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from aida.persistence.db import _MIGRATIONS, CURRENT_SCHEMA_VERSION, connect


def test_connect_creates_db_file(tmp_path: Path):
    path = tmp_path / "aida.db"
    assert not path.exists()
    conn = connect(path)
    conn.close()
    assert path.exists()


def test_connect_creates_expected_tables(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    tables = {
        row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"conversations", "messages", "artifacts", "schedule_runs"} <= tables
    conn.close()


def test_connect_sets_user_version(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == CURRENT_SCHEMA_VERSION
    conn.close()


def test_connect_enables_wal_journal_mode(tmp_path: Path):
    """planning/completed/improvement_plan_2026-09.md §3: readers (sidebar refresh
    queries) must never block the writer (a running session's inserts) and
    vice versa — the default rollback journal serializes them, WAL
    doesn't."""
    conn = connect(tmp_path / "aida.db")
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
    conn.close()


def test_wal_mode_persists_across_a_reopen(tmp_path: Path):
    """WAL is a property of the database file itself, not the connection —
    a later connect() on the same file must find it already in WAL mode
    without needing to set it again."""
    path = tmp_path / "aida.db"
    conn1 = connect(path)
    conn1.close()

    conn2 = sqlite3.connect(path)  # bypass connect() to check the raw file state
    mode = conn2.execute("PRAGMA journal_mode").fetchone()[0]
    conn2.close()
    assert mode.lower() == "wal"


def test_reopening_existing_db_is_a_no_op_migration(tmp_path: Path):
    path = tmp_path / "aida.db"
    conn1 = connect(path)
    conn1.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    conn1.commit()
    conn1.close()

    # Reopening a DB already at CURRENT_SCHEMA_VERSION must not touch
    # existing data or re-run any CREATE TABLE (which would raise on an
    # already-existing table) — this is the "migration machinery proven,
    # even though v1 is the only real step today" acceptance criterion.
    conn2 = connect(path)
    row = conn2.execute("SELECT * FROM conversations WHERE id = 'c1'").fetchone()
    assert row is not None
    assert row["id"] == "c1"
    conn2.close()


def test_row_factory_allows_dict_like_access(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    conn.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM conversations").fetchone()
    assert row["id"] == "c1"
    assert isinstance(row, sqlite3.Row)
    conn.close()


def test_concurrent_first_connect_from_two_threads_does_not_raise_database_is_locked(
    tmp_path: Path,
):
    """Real-use bug: the GUI opens the first-ever connection to a fresh DB
    file from two threads at once (MainWindow.__init__ starts a session on
    the background loop thread while its own Qt-thread constructor opens a
    ConversationStore for the sidebar) — both see PRAGMA user_version == 0
    and race to run the migration. Windows CI hit this as a real
    sqlite3.OperationalError: database is locked. connect()'s in-process
    _migrate_lock (aida/persistence/db.py) must serialize the race away."""
    path = tmp_path / "aida.db"
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def _connect_and_close() -> None:
        barrier.wait(timeout=5.0)
        try:
            conn = connect(path)
            conn.close()
        except Exception as exc:  # noqa: BLE001 - captured to fail the test explicitly, not to swallow it
            errors.append(exc)

    threads = [threading.Thread(target=_connect_and_close) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)

    assert not errors, f"concurrent first connect() raised: {errors}"


def test_artifacts_table_has_a_seq_column(tmp_path: Path):
    """U6(b): "add a seq/message anchor to artifact records at write time
    so resumed images can interleave at their original positions" —
    schema v2."""
    conn = connect(tmp_path / "aida.db")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(artifacts)")}
    assert "seq" in columns
    conn.close()


def test_migrating_from_v1_adds_artifacts_seq_column_without_data_loss(tmp_path: Path):
    """Builds a genuine v1-only DB by hand (bypassing connect(), which
    always migrates straight to CURRENT_SCHEMA_VERSION) so the v1->v2 step
    itself — not just "works on a brand new DB" — is proven additive: an
    existing artifact row survives with seq defaulting to NULL."""
    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    raw.executescript(_MIGRATIONS[1])
    raw.execute("PRAGMA user_version = 1")
    raw.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    raw.execute(
        "INSERT INTO artifacts (id, conversation_id, kind, created_at) VALUES (?, ?, ?, ?)",
        ("a1", "c1", "ImageArtifact", "2026-01-01T00:00:00"),
    )
    raw.commit()
    raw.close()

    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    row = conn.execute("SELECT * FROM artifacts WHERE id = 'a1'").fetchone()
    assert row["id"] == "a1"  # pre-migration row survived
    assert row["seq"] is None  # new column, no data for a pre-existing row
    conn.close()


def test_conversations_table_has_an_origin_column(tmp_path: Path):
    """Phase 10: distinguishes an interactive chat conversation (``origin``
    NULL) from one ``aida.core.workflows.run_workflow`` created
    (``"workflow"``/``"schedule"``) — schema v3."""
    conn = connect(tmp_path / "aida.db")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
    assert "origin" in columns
    conn.close()


def test_connect_creates_schedule_runs_table(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    tables = {
        row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "schedule_runs" in tables
    conn.close()


def test_migrating_from_v2_adds_origin_column_and_schedule_runs_table(tmp_path: Path):
    """Same "build a genuine old-version DB by hand" pattern as the v1->v2
    test above, proving the v2->v3 step itself is additive: an existing
    conversation row survives with ``origin`` defaulting to NULL."""
    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    raw.executescript(_MIGRATIONS[1])
    raw.executescript(_MIGRATIONS[2])
    raw.execute("PRAGMA user_version = 2")
    raw.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    raw.commit()
    raw.close()

    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    row = conn.execute("SELECT * FROM conversations WHERE id = 'c1'").fetchone()
    assert row["id"] == "c1"  # pre-migration row survived
    assert row["origin"] is None  # new column, no data for a pre-existing row
    conn.execute(
        "INSERT INTO schedule_runs (schedule_name, fired_at, status) VALUES (?, ?, ?)",
        ("nightly-report", "2026-01-01T00:00:00", "ok"),
    )
    conn.commit()
    conn.close()


def test_connect_creates_schedule_pins_table(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    tables = {
        row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "schedule_pins" in tables
    conn.close()


def test_migrating_from_v5_adds_schedule_pins_table(tmp_path: Path):
    """Same "build a genuine old-version DB by hand" pattern as the earlier
    migration tests — proving the v5->v6 step is additive and an existing
    conversation row is untouched (schedule_pins references it by id, but
    creating no rows there doesn't touch conversations at all)."""
    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    for version in range(1, 6):
        raw.executescript(_MIGRATIONS[version])
    raw.execute("PRAGMA user_version = 5")
    raw.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    raw.commit()
    raw.close()

    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    row = conn.execute("SELECT * FROM conversations WHERE id = 'c1'").fetchone()
    assert row["id"] == "c1"  # pre-migration row survived
    conn.execute(
        "INSERT INTO schedule_pins (schedule_name, conversation_id, pinned_at) VALUES (?, ?, ?)",
        ("hourly-check", "c1", "2026-01-01T00:00:00"),
    )
    conn.commit()
    conn.close()


def test_migrating_from_v6_recreates_schedule_runs_with_on_delete_set_null(tmp_path: Path):
    """v3 shipped ``schedule_runs.conversation_id`` with no ``ON DELETE``
    clause, which meant deleting *any* conversation a schedule had ever run
    against raised a bare ``IntegrityError`` — this is the migration that
    fixes existing (already-shipped, schema v5+) databases in place, and
    must preserve every existing row while doing the rename/recreate/copy."""
    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    for version in range(1, 7):
        raw.executescript(_MIGRATIONS[version])
    raw.execute("PRAGMA user_version = 6")
    raw.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    raw.execute(
        "INSERT INTO schedule_runs (schedule_name, fired_at, status, conversation_id) "
        "VALUES (?, ?, ?, ?)",
        ("nightly", "2026-01-01T00:00:00", "ok", "c1"),
    )
    raw.commit()
    raw.close()

    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    row = conn.execute("SELECT * FROM schedule_runs WHERE schedule_name = 'nightly'").fetchone()
    assert row["conversation_id"] == "c1"  # pre-migration row survived, unchanged

    conn.execute("DELETE FROM conversations WHERE id = 'c1'")  # must not raise post-fix
    conn.commit()
    row = conn.execute("SELECT * FROM schedule_runs WHERE schedule_name = 'nightly'").fetchone()
    assert row["conversation_id"] is None  # SET NULL, run history row itself survives
    conn.close()


def test_conversations_table_has_a_title_source_column(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
    assert "title_source" in columns
    conn.close()


def test_migrating_from_v7_calls_every_existing_title_derived(tmp_path: Path):
    """A conversation that predates automatic titling carries, by
    definition, a first-line placeholder: nothing was ever locked and
    nothing was ever generated. So it starts as 'derived' and gets a real
    name on its next turn. That is the intended upgrade behaviour, not a
    regression — those rows are exactly what this feature exists to
    replace."""
    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    for version in range(1, 8):
        raw.executescript(_MIGRATIONS[version])
    raw.execute("PRAGMA user_version = 7")
    raw.execute(
        "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        ("c1", "an old chat", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    raw.commit()
    raw.close()

    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    row = conn.execute("SELECT * FROM conversations WHERE id = 'c1'").fetchone()
    assert row["title"] == "an old chat"  # pre-migration row survived intact
    assert row["title_source"] == "derived"
    conn.close()


def test_deleting_a_conversation_referenced_by_schedule_runs_nulls_the_reference(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    conn.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    conn.execute(
        "INSERT INTO schedule_runs (schedule_name, fired_at, status, conversation_id) "
        "VALUES (?, ?, ?, ?)",
        ("nightly", "2026-01-01T00:00:00", "ok", "c1"),
    )
    conn.commit()

    conn.execute("DELETE FROM conversations WHERE id = 'c1'")  # used to raise IntegrityError
    conn.commit()

    row = conn.execute("SELECT * FROM schedule_runs WHERE schedule_name = 'nightly'").fetchone()
    assert row["conversation_id"] is None
    conn.close()


def test_deleting_a_conversation_removes_its_schedule_pin(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    conn.execute(
        "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
        ("c1", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    conn.execute(
        "INSERT INTO schedule_pins (schedule_name, conversation_id, pinned_at) VALUES (?, ?, ?)",
        ("hourly-check", "c1", "2026-01-01T00:00:00"),
    )
    conn.commit()

    conn.execute("DELETE FROM conversations WHERE id = 'c1'")  # cascades
    conn.commit()

    assert conn.execute("SELECT * FROM schedule_pins").fetchone() is None
    conn.close()


def test_foreign_keys_enforced(tmp_path: Path):
    conn = connect(tmp_path / "aida.db")
    try:
        conn.execute(
            "INSERT INTO messages (conversation_id, seq, role, content, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("does-not-exist", 0, "user", "hi", "2026-01-01T00:00:00"),
        )
        conn.commit()
        raised = False
    except sqlite3.IntegrityError:
        raised = True
    assert raised, "foreign key constraint should reject a message with no matching conversation"
    conn.close()


def test_migration_9_upgrades_a_v8_database_with_nothing_pinned_or_archived(tmp_path: Path):
    """Existing conversations come through the upgrade unchanged: not
    pinned, not archived, same timestamps."""
    from aida.persistence.migrate import apply_migrations
    from aida.persistence.store import ConversationStore

    path = tmp_path / "aida.db"
    raw = sqlite3.connect(path)
    apply_migrations(raw, _MIGRATIONS, 8, database_label="test database")
    raw.execute(
        "INSERT INTO conversations (id, title, created_at, updated_at) "
        "VALUES ('old1', 'Before pins', '2026-01-01', '2026-01-02')"
    )
    raw.commit()
    raw.close()

    store = ConversationStore(path)
    try:
        summary = store.get_conversation("old1")
        assert summary.title == "Before pins"
        assert summary.updated_at == "2026-01-02"
        assert summary.pinned_at is None and summary.archived_at is None
    finally:
        store.close()
    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    conn.close()
