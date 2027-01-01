"""The saved conversations, as the sidebar works on them (no Qt).

Every action of the conversations sidebar ends in one change to the
conversation database (``aida.persistence``): list, search, rename, pin,
archive, move to another user, delete, clean up. ``ConversationLibrary``
does each in one place, opening the database for the call, so the window
only asks its questions and redraws, and these can be tested without one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aida.persistence.cleanup import delete_conversation, list_conversations_older_than
from aida.persistence.store import TITLE_MANUAL, ConversationStore, ConversationSummary


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ConversationLibrary:
    """The sidebar's operations on saved conversations.

    Args:
        records_dir: Returns the folder conversation records are written to,
            called for each deletion (the setting can change while the
            window is open).
        db_path: The conversation database; ``~/.aida/aida.db`` when None.
    """

    def __init__(self, records_dir: Callable[[], Path], db_path: Path | None = None) -> None:
        self._records_dir = records_dir
        self._db_path = db_path

    def _store(self) -> ConversationStore:
        return ConversationStore(self._db_path)

    # --- reading -----------------------------------------------------------

    def listing(
        self, remembered_users: Iterable[str]
    ) -> tuple[list[ConversationSummary], list[str]]:
        """Every conversation, newest first, and the user names to offer.

        One database read for both, so the sidebar's list and the names in
        the toolbar and the "Move to User" menu always agree.
        """
        with self._store() as store:
            summaries = store.list_conversations()
            from_db = store.known_users()
        return summaries, _merged_names(remembered_users, from_db)

    def known_users(self, remembered_users: Iterable[str]) -> list[str]:
        """The names conversations carry, plus names declared but not yet
        used, case-insensitively merged and sorted.

        The union is the point: a conversation row is created empty and
        deleted again if nothing is ever sent, so a name that only had an
        unused conversation behind it would otherwise vanish the moment the
        user switched away.
        """
        with self._store() as store:
            from_db = store.known_users()
        return _merged_names(remembered_users, from_db)

    def search(self, term: str) -> set[str]:
        """Ids of conversations whose messages contain ``term``."""
        with self._store() as store:
            return store.search_conversations(term)

    # --- changing ----------------------------------------------------------

    def rename(self, conversation_id: str, title: str) -> None:
        """Give a conversation the title a person typed. ``TITLE_MANUAL``
        locks it against automatic re-titling for good
        (``aida.core.titling``)."""
        with self._store() as store:
            store.set_title(conversation_id, title, timestamp=_now(), source=TITLE_MANUAL)

    def set_pinned(self, conversation_ids: list[str], pinned: bool) -> None:
        """Pin to the top of the sidebar, or unpin. Not activity:
        ``updated_at`` stays."""
        with self._store() as store:
            store.set_pinned(conversation_ids, pinned, timestamp=_now())

    def set_archived(self, conversation_ids: list[str], archived: bool) -> None:
        """Archive (hide from the main list, keep everything) or bring back."""
        with self._store() as store:
            store.set_archived(conversation_ids, archived, timestamp=_now())

    def move_to_user(self, conversation_ids: list[str], user: str) -> int:
        """Relabel these conversations (``""``: no user); how many moved."""
        with self._store() as store:
            return store.set_conversation_user(conversation_ids, user, timestamp=_now())

    def delete(self, conversation_ids: Iterable[str]) -> None:
        """Delete conversations with their records, figures and attachments."""
        with self._store() as store:
            records_dir = self._records_dir()
            for conversation_id in conversation_ids:
                delete_conversation(store, conversation_id, records_dir=records_dir)

    def delete_if_empty(self, conversation_id: str | None) -> bool:
        """Delete a conversation that never got a message (the row a session
        creates up front); True if it was deleted."""
        if conversation_id is None:
            return False
        with self._store() as store:
            summary = store.get_conversation(conversation_id)
            if summary is None or summary.message_count:
                return False
            delete_conversation(store, conversation_id, records_dir=self._records_dir())
            return True

    def clean_up_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """Delete conversations not used for ``days`` days; pinned and
        archived ones are kept (``list_conversations_older_than``). Returns
        how many were deleted."""
        cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).isoformat()
        with self._store() as store:
            stale = list_conversations_older_than(store, cutoff)
            records_dir = self._records_dir()
            for summary in stale:
                delete_conversation(store, summary.id, records_dir=records_dir)
        return len(stale)


def _merged_names(remembered: Iterable[str], from_db: Iterable[str]) -> list[str]:
    merged = {name.casefold(): name for name in remembered}
    merged.update({name.casefold(): name for name in from_db})
    return sorted(merged.values(), key=str.casefold)


__all__ = ["ConversationLibrary"]
