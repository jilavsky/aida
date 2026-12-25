from __future__ import annotations

from pathlib import Path

from aida.artifacts.base import ImageArtifact, TextArtifact
from aida.persistence.store import (
    TITLE_DERIVED,
    TITLE_GENERATED,
    TITLE_MANUAL,
    ConversationStore,
    ScheduleRunStore,
)
from aida.providers.base import Message, ToolCall

T0 = "2026-08-19T00:00:00"
T1 = "2026-08-19T00:00:01"


def _store(tmp_path: Path) -> ConversationStore:
    return ConversationStore(tmp_path / "aida.db")


def test_create_conversation_returns_id_and_is_retrievable(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(
        timestamp=T0, workspace_name="use-pyirena", profile_name="argo-claude"
    )

    summary = store.get_conversation(conv_id)
    assert summary is not None
    assert summary.id == conv_id
    assert summary.workspace_name == "use-pyirena"
    assert summary.profile_name == "argo-claude"
    assert summary.message_count == 0


def test_create_conversation_defaults_origin_to_none(tmp_path: Path):
    """Every existing interactive-chat caller omits ``origin`` — must keep
    behaving exactly as before migration 3 added the column."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    assert store.get_conversation(conv_id).origin is None


def test_create_conversation_records_origin(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0, origin="workflow")
    summary = store.get_conversation(conv_id)
    assert summary.origin == "workflow"
    # list_conversations goes through a different query (a join for
    # message_count) — must not silently drop the column either.
    assert store.list_conversations()[0].origin == "workflow"


def test_get_conversation_missing_returns_none(tmp_path: Path):
    store = _store(tmp_path)
    assert store.get_conversation("does-not-exist") is None


def test_append_message_assigns_increasing_seq(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)

    seq0 = store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    seq1 = store.append_message(conv_id, Message(role="assistant", content="hello"), timestamp=T1)

    assert seq0 == 0
    assert seq1 == 1


def test_append_message_updates_conversation_updated_at(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T1)
    summary = store.get_conversation(conv_id)
    assert summary.updated_at == T1


def test_load_messages_round_trips_plain_messages(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    store.append_message(conv_id, Message(role="assistant", content="hello there"), timestamp=T1)

    loaded = store.load_messages(conv_id)

    assert [m.role for m in loaded] == ["user", "assistant"]
    assert [m.content for m in loaded] == ["hi", "hello there"]


def test_load_messages_round_trips_tool_calls(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    original = Message(
        role="assistant",
        content="checking",
        tool_calls=[ToolCall(id="call_1", name="get_current_time", arguments={"tz": "utc"})],
    )
    store.append_message(conv_id, original, timestamp=T0)

    loaded = store.load_messages(conv_id)

    assert len(loaded) == 1
    assert len(loaded[0].tool_calls) == 1
    tc = loaded[0].tool_calls[0]
    assert tc.id == "call_1"
    assert tc.name == "get_current_time"
    assert tc.arguments == {"tz": "utc"}


def test_load_messages_round_trips_tool_result_message(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    original = Message(
        role="tool", content="the time is now", tool_call_id="call_1", name="get_current_time"
    )
    store.append_message(conv_id, original, timestamp=T0)

    loaded = store.load_messages(conv_id)

    assert loaded[0].role == "tool"
    assert loaded[0].tool_call_id == "call_1"
    assert loaded[0].name == "get_current_time"


def test_load_messages_preserves_order(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    for i in range(5):
        store.append_message(conv_id, Message(role="user", content=f"msg-{i}"), timestamp=T0)

    loaded = store.load_messages(conv_id)
    assert [m.content for m in loaded] == [f"msg-{i}" for i in range(5)]


def test_list_conversations_orders_by_updated_at_desc(tmp_path: Path):
    store = _store(tmp_path)
    older = store.create_conversation(timestamp="2026-08-01T00:00:00")
    newer = store.create_conversation(timestamp="2026-08-15T00:00:00")

    summaries = store.list_conversations()
    assert [s.id for s in summaries] == [newer, older]


# --- search_conversations (planning/completed/improvement_plan_2026-09.md §2:
# sidebar search only ever matched title/workspace_name/user) ---------------


def test_search_conversations_matches_message_content(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(
        conv_id, Message(role="user", content="analyze sample X01 today"), timestamp=T0
    )

    assert store.search_conversations("sample X01") == {conv_id}


def test_search_conversations_is_case_insensitive(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="Sample X01"), timestamp=T0)

    assert store.search_conversations("sample x01") == {conv_id}


def test_search_conversations_matches_across_multiple_conversations(tmp_path: Path):
    store = _store(tmp_path)
    conv_a = store.create_conversation(timestamp=T0)
    conv_b = store.create_conversation(timestamp=T1)
    store.append_message(conv_a, Message(role="user", content="plot sample X01"), timestamp=T0)
    store.append_message(conv_b, Message(role="assistant", content="X01 looks good"), timestamp=T1)

    assert store.search_conversations("X01") == {conv_a, conv_b}


def test_search_conversations_no_match_returns_empty_set(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hello"), timestamp=T0)

    assert store.search_conversations("nonexistent term") == set()


def test_search_conversations_blank_term_matches_nothing(tmp_path: Path):
    """A bare LIKE '%%' would match every row — an empty/whitespace-only
    search must not silently become "show all"."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hello"), timestamp=T0)

    assert store.search_conversations("") == set()
    assert store.search_conversations("   ") == set()


def test_search_conversations_does_not_duplicate_ids_for_multiple_matching_messages(
    tmp_path: Path,
):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="sample X01"), timestamp=T0)
    store.append_message(conv_id, Message(role="assistant", content="X01 done"), timestamp=T1)

    result = store.search_conversations("X01")
    assert result == {conv_id}  # a set — duplicates are structurally impossible either way


def test_set_title_and_record_path(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.set_title(conv_id, "My analysis", timestamp=T1)
    store.set_record_path(conv_id, "/tmp/transcript.md", timestamp=T1)

    summary = store.get_conversation(conv_id)
    assert summary.title == "My analysis"
    assert summary.record_path == "/tmp/transcript.md"


# --- title_source (migration 8): where a conversation's name came from,
# which is what decides whether automatic titling may touch it and how
# (aida.core.titling) --------------------------------------------------


def test_a_new_conversation_counts_as_derived(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    summary = store.get_conversation(conv_id)
    assert summary.title_source == TITLE_DERIVED
    assert summary.title_locked is False


def test_the_first_message_placeholder_is_derived_and_unlocked(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.set_title(conv_id, "can you look at the file I", timestamp=T1, source=TITLE_DERIVED)

    summary = store.get_conversation(conv_id)
    assert summary.title_source == TITLE_DERIVED
    assert summary.title_locked is False


def test_a_generated_title_is_recorded_as_such_and_stays_renameable(tmp_path: Path):
    """'generated' is not a lock — it only means a later re-check may
    offer to keep this name rather than always replacing it."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.set_title(conv_id, "Unified fit of S12_0042.h5", timestamp=T1, source=TITLE_GENERATED)

    summary = store.get_conversation(conv_id)
    assert summary.title_source == TITLE_GENERATED
    assert summary.title_locked is False


def test_a_manual_rename_locks_the_title(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.set_title(conv_id, "USAXS beamtime notes", timestamp=T1, source=TITLE_MANUAL)

    summary = store.get_conversation(conv_id)
    assert summary.title == "USAXS beamtime notes"
    assert summary.title_locked is True


def test_an_unknown_title_source_is_refused_rather_than_stored(tmp_path: Path):
    """Failing closed: a typo'd source silently stored would read as
    neither locked nor generated, quietly changing how the conversation
    is treated."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    try:
        store.set_title(conv_id, "x", timestamp=T1, source="hand-written")
        raised = False
    except ValueError:
        raised = True
    assert raised
    assert store.get_conversation(conv_id).title is None


def test_title_source_is_reported_by_the_list_query_too(tmp_path: Path):
    """The sidebar's listing and the single-row read must agree — they are
    two different SELECTs."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    store.set_title(conv_id, "USAXS beamtime notes", timestamp=T1, source=TITLE_MANUAL)

    listed = {summary.id: summary for summary in store.list_conversations()}
    assert listed[conv_id].title_source == TITLE_MANUAL
    assert listed[conv_id].title_locked is True


def test_append_and_load_artifacts(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    art = ImageArtifact(data=b"pngbytes", mime_type="image/png", path="/tmp/x.png")
    store.append_artifact_from_object(conv_id, art, call_id="call_1", timestamp=T0)

    loaded = store.load_artifacts(conv_id)
    assert len(loaded) == 1
    assert loaded[0].id == art.id
    assert loaded[0].kind == "ImageArtifact"
    assert loaded[0].path == "/tmp/x.png"
    assert loaded[0].mime_type == "image/png"
    assert loaded[0].call_id == "call_1"


def test_text_artifact_has_no_path(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    art = TextArtifact(text="hello")
    store.append_artifact_from_object(conv_id, art, call_id="call_1", timestamp=T0)

    loaded = store.load_artifacts(conv_id)
    assert loaded[0].path is None
    assert loaded[0].kind == "TextArtifact"


def test_delete_conversation_removes_messages_and_artifacts(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    store.append_artifact_from_object(
        conv_id, ImageArtifact(data=b"x", mime_type="image/png"), call_id="c1", timestamp=T0
    )

    msg_count, artifact_count = store.delete_conversation(conv_id)

    assert msg_count == 1
    assert artifact_count == 1
    assert store.get_conversation(conv_id) is None
    assert store.load_messages(conv_id) == []
    assert store.load_artifacts(conv_id) == []


def test_next_seq_reflects_already_persisted_messages(tmp_path: Path):
    """U6(b): ConversationStore.next_seq is the public wrapper an artifact
    event handler uses to learn a not-yet-persisted message's future seq —
    same value append_message would assign next."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    assert store.next_seq(conv_id) == 0

    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    assert store.next_seq(conv_id) == 1

    store.append_message(conv_id, Message(role="assistant", content="hello"), timestamp=T1)
    assert store.next_seq(conv_id) == 2


def test_load_messages_with_seq_pairs_each_message_with_its_seq(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(conv_id, Message(role="user", content="hi"), timestamp=T0)
    store.append_message(conv_id, Message(role="assistant", content="hello"), timestamp=T1)

    rows = store.load_messages_with_seq(conv_id)

    assert [seq for seq, _ in rows] == [0, 1]
    assert [m.content for _, m in rows] == ["hi", "hello"]


def test_append_artifact_seq_round_trips(tmp_path: Path):
    """U6(b): the seq an artifact is recorded with (the tool-result message
    it belongs to) survives the round trip so the GUI resume path can
    interleave it back at that position."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    art = ImageArtifact(data=b"pngbytes", mime_type="image/png", path="/tmp/x.png")
    store.append_artifact_from_object(conv_id, art, call_id="call_1", timestamp=T0, seq=3)

    loaded = store.load_artifacts(conv_id)
    assert loaded[0].seq == 3


def test_append_artifact_seq_defaults_to_none(tmp_path: Path):
    """A caller that doesn't know the owning message's seq yet (or an old
    pre-U6(b) row) must not crash and must round-trip as None rather than
    some sentinel — the GUI resume path treats None as "append at the end",
    same as v1's behavior."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    art = ImageArtifact(data=b"pngbytes", mime_type="image/png", path="/tmp/x.png")
    store.append_artifact_from_object(conv_id, art, call_id="call_1", timestamp=T0)

    loaded = store.load_artifacts(conv_id)
    assert loaded[0].seq is None


def test_delete_conversation_does_not_touch_other_conversations(tmp_path: Path):
    store = _store(tmp_path)
    conv_a = store.create_conversation(timestamp=T0)
    conv_b = store.create_conversation(timestamp=T0)
    store.append_message(conv_a, Message(role="user", content="a"), timestamp=T0)
    store.append_message(conv_b, Message(role="user", content="b"), timestamp=T0)

    store.delete_conversation(conv_a)

    assert store.get_conversation(conv_a) is None
    assert store.get_conversation(conv_b) is not None
    assert [m.content for m in store.load_messages(conv_b)] == ["b"]


def _schedule_store(tmp_path: Path) -> ScheduleRunStore:
    return ScheduleRunStore(tmp_path / "aida.db")


def test_schedule_run_store_last_run_reflects_most_recent(tmp_path: Path):
    store = _schedule_store(tmp_path)
    store.record_run(schedule_name="nightly", fired_at=T0, status="ok")
    store.record_run(schedule_name="nightly", fired_at=T1, status="failed", error="boom")

    last = store.last_run("nightly")
    assert last is not None
    assert last.fired_at == T1
    assert last.status == "failed"
    assert last.error == "boom"


def test_schedule_run_store_last_run_missing_schedule_returns_none(tmp_path: Path):
    store = _schedule_store(tmp_path)
    assert store.last_run("does-not-exist") is None


def test_schedule_run_store_recent_runs_only_this_schedule(tmp_path: Path):
    store = _schedule_store(tmp_path)
    store.record_run(schedule_name="nightly", fired_at=T0, status="ok")
    store.record_run(schedule_name="other", fired_at=T0, status="ok")

    runs = store.recent_runs("nightly")
    assert [r.schedule_name for r in runs] == ["nightly"]


def test_schedule_run_store_recent_failures_excludes_ok(tmp_path: Path):
    store = _schedule_store(tmp_path)
    store.record_run(schedule_name="nightly", fired_at=T0, status="ok")
    store.record_run(schedule_name="nightly", fired_at=T1, status="failed", error="boom")

    failures = store.recent_failures()
    assert [f.status for f in failures] == ["failed"]


def test_delete_conversation_referenced_by_a_schedule_run_succeeds(tmp_path: Path):
    """Regression: schedule_runs.conversation_id used to have no ``ON
    DELETE`` clause, so deleting a conversation a schedule had ever run
    against raised a bare ``sqlite3.IntegrityError`` from this exact call —
    found while testing the ``reuse_chat`` stale-pin fallback."""
    conv_store = _store(tmp_path)
    conv_id = conv_store.create_conversation(timestamp=T0, origin="schedule")

    run_store = ScheduleRunStore(tmp_path / "aida.db")
    run_store.record_run(schedule_name="nightly", fired_at=T0, status="ok", conversation_id=conv_id)
    run_store.close()

    conv_store.delete_conversation(conv_id)  # must not raise

    assert conv_store.get_conversation(conv_id) is None


def test_schedule_run_store_conversation_id_round_trips(tmp_path: Path):
    """``schedule_runs.conversation_id`` has a real foreign key into
    ``conversations`` (both tables live in the same DB file), so the
    referenced conversation must actually exist first."""
    conv_store = _store(tmp_path)
    conv_id = conv_store.create_conversation(timestamp=T0, origin="schedule")

    store = _schedule_store(tmp_path)
    store.record_run(schedule_name="nightly", fired_at=T0, status="ok", conversation_id=conv_id)
    assert store.last_run("nightly").conversation_id == conv_id


# --- schedule_pins (reuse_chat) -------------------------------------------


def test_get_pin_missing_schedule_returns_none(tmp_path: Path):
    store = _schedule_store(tmp_path)
    assert store.get_pin("does-not-exist") is None


def test_set_pin_then_get_pin_round_trips(tmp_path: Path):
    conv_id = _store(tmp_path).create_conversation(timestamp=T0, origin="schedule")
    store = _schedule_store(tmp_path)

    store.set_pin("hourly-check", conv_id, T0)

    pin = store.get_pin("hourly-check")
    assert pin is not None
    assert pin.schedule_name == "hourly-check"
    assert pin.conversation_id == conv_id
    assert pin.pinned_at == T0


def test_set_pin_upserts_rather_than_accumulating(tmp_path: Path):
    """Unlike ``schedule_runs``, a schedule has at most one pin — a fresh
    pin (rollover, or a stale pin cleared and re-pinned) replaces the old
    one rather than adding a second row."""
    conv_store = _store(tmp_path)
    conv_1 = conv_store.create_conversation(timestamp=T0, origin="schedule")
    conv_2 = conv_store.create_conversation(timestamp=T1, origin="schedule")
    store = _schedule_store(tmp_path)

    store.set_pin("hourly-check", conv_1, T0)
    store.set_pin("hourly-check", conv_2, T1)

    pin = store.get_pin("hourly-check")
    assert pin.conversation_id == conv_2
    assert pin.pinned_at == T1


def test_clear_pin_removes_it(tmp_path: Path):
    conv_id = _store(tmp_path).create_conversation(timestamp=T0, origin="schedule")
    store = _schedule_store(tmp_path)
    store.set_pin("hourly-check", conv_id, T0)

    store.clear_pin("hourly-check")

    assert store.get_pin("hourly-check") is None


def test_clear_pin_on_unpinned_schedule_is_a_no_op(tmp_path: Path):
    store = _schedule_store(tmp_path)
    store.clear_pin("never-pinned")  # must not raise
    assert store.get_pin("never-pinned") is None


def test_pins_for_different_schedules_are_independent(tmp_path: Path):
    conv_store = _store(tmp_path)
    conv_a = conv_store.create_conversation(timestamp=T0, origin="schedule")
    conv_b = conv_store.create_conversation(timestamp=T1, origin="schedule")
    store = _schedule_store(tmp_path)

    store.set_pin("a", conv_a, T0)
    store.set_pin("b", conv_b, T1)

    assert store.get_pin("a").conversation_id == conv_a
    assert store.get_pin("b").conversation_id == conv_b


def test_search_conversations_ignores_tool_results(tmp_path: Path):
    """Tool results (whole data files, MCP JSON) are not what a person
    searches their chats for, and dominate the table by volume."""
    store = ConversationStore(tmp_path / "aida.db")
    conv_id = store.create_conversation(timestamp=T0)
    store.append_message(
        conv_id, Message(role="tool", content="Rg=42 sample X01", tool_call_id="c1"), timestamp=T0
    )
    assert store.search_conversations("X01") == set()


def test_store_closes_its_connection_as_a_context_manager(tmp_path: Path):
    import sqlite3

    import pytest

    with ConversationStore(tmp_path / "aida.db") as store:
        store.create_conversation(timestamp="2026-11-11T00:00:00+00:00", title="x")
    with pytest.raises(sqlite3.ProgrammingError):
        store._conn.execute("SELECT 1")


# --- pinning and archiving (migration 9) --------------------------------


def test_new_conversations_are_neither_pinned_nor_archived(tmp_path: Path):
    store = _store(tmp_path)
    summary = store.get_conversation(store.create_conversation(timestamp=T0))
    assert summary.pinned_at is None and summary.archived_at is None
    assert not summary.pinned and not summary.archived and not summary.kept


def test_pin_and_unpin_leave_updated_at_alone(tmp_path: Path):
    """Pinning is not activity: it must not reorder the list or change
    what an age-based cleanup would consider."""
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)

    assert store.set_pinned([conv_id], True, timestamp=T1) == 1
    pinned = store.get_conversation(conv_id)
    assert pinned.pinned_at == T1
    assert pinned.updated_at == T0

    store.set_pinned([conv_id], False, timestamp=T1)
    unpinned = store.get_conversation(conv_id)
    assert unpinned.pinned_at is None
    assert unpinned.updated_at == T0


def test_pinning_again_keeps_the_original_pin_time(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)
    store.set_pinned([conv_id], True, timestamp=T0)
    store.set_pinned([conv_id], True, timestamp=T1)
    assert store.get_conversation(conv_id).pinned_at == T0


def test_archive_and_unarchive_leave_updated_at_alone(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)

    assert store.set_archived([conv_id], True, timestamp=T1) == 1
    archived = store.get_conversation(conv_id)
    assert archived.archived_at == T1 and archived.archived
    assert archived.updated_at == T0

    store.set_archived([conv_id], False, timestamp=T1)
    assert store.get_conversation(conv_id).archived_at is None


def test_pinned_and_archived_are_exclusive(tmp_path: Path):
    store = _store(tmp_path)
    conv_id = store.create_conversation(timestamp=T0)

    store.set_pinned([conv_id], True, timestamp=T0)
    store.set_archived([conv_id], True, timestamp=T1)
    summary = store.get_conversation(conv_id)
    assert summary.archived and not summary.pinned

    store.set_pinned([conv_id], True, timestamp=T1)
    summary = store.get_conversation(conv_id)
    assert summary.pinned and not summary.archived


def test_pin_and_archive_act_on_several_ids_and_only_those(tmp_path: Path):
    store = _store(tmp_path)
    a = store.create_conversation(timestamp=T0)
    b = store.create_conversation(timestamp=T0)
    c = store.create_conversation(timestamp=T0)

    assert store.set_pinned([a, b], True, timestamp=T1) == 2
    assert store.set_archived([c], True, timestamp=T1) == 1
    by_id = {s.id: s for s in store.list_conversations()}
    assert by_id[a].pinned and by_id[b].pinned and not by_id[c].pinned
    assert by_id[c].archived and not by_id[a].archived


def test_pin_and_archive_with_no_ids_change_nothing(tmp_path: Path):
    store = _store(tmp_path)
    store.create_conversation(timestamp=T0)
    assert store.set_pinned([], True, timestamp=T1) == 0
    assert store.set_archived([], True, timestamp=T1) == 0
