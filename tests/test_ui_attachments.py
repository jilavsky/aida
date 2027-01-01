"""``aida.ui.attachments``: attached files prepared for the model (no Qt)."""

from __future__ import annotations

from pathlib import Path

from aida.ui.attachments import (
    SCANNED_ATTACHMENT_MARKER,
    prepare_message,
    read_attachment_for_model,
    scanned_attachment_hint,
)
from tests.mock_mcp_server import TINY_PNG_BYTES


def test_nothing_attached_sends_the_text_unchanged():
    """The common case, and the one that once shipped broken: the send path
    unpacks four values, so the empty case must return four too."""
    prepared = prepare_message("hello", [])
    assert prepared == ("hello", [], [], {})
    text, failed, images, texts = prepared
    assert text == "hello"


def test_an_attachment_adds_a_block_and_keeps_its_text(tmp_path: Path):
    note = tmp_path / "notes.txt"
    note.write_text("file body", encoding="utf-8")
    text, failed, images, texts = prepare_message("hello", [str(note)])
    assert text.startswith("hello\n\n--- Attached file: notes.txt ---")
    assert "file body" in text
    assert failed == [] and images == []
    assert "file body" in texts[str(note)]


def test_an_image_is_attached_as_pixels_too(tmp_path: Path):
    image = tmp_path / "plot.png"
    image.write_bytes(TINY_PNG_BYTES)
    prepared = prepare_message("", [str(image)])
    assert [ref.path for ref in prepared.images] == [str(image)]
    assert prepared.text.startswith("--- Attached file: plot.png ---")


def test_an_unreadable_attachment_says_so_and_never_raises(tmp_path: Path):
    missing = tmp_path / "gone.txt"
    block, ok = read_attachment_for_model(str(missing))
    assert not ok and "could not read" in block
    prepared = prepare_message("hi", [str(missing)])
    assert prepared.failed == [str(missing)]
    assert str(missing) not in prepared.texts


def test_the_scanned_pages_hint_names_who_converts_them():
    assert "cannot be read" in scanned_attachment_hint(["a.pdf"], "unavailable: no model")
    assert "converts them with the chat model" in scanned_attachment_hint(
        ["a.pdf"], "the chat model"
    )
    assert SCANNED_ATTACHMENT_MARKER.startswith("[Some pages")
