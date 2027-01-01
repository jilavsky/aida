"""Files a person attached to a chat message, prepared for the model (no Qt).

Attaching (Attach… or a drop on the chat) includes each file's content in
the next message, read with ``aida.documents.readers`` exactly as the
agent's own ``read_file`` reads it, so the model sees it without calling a
tool. Not run through ``SafetyGuard``: these are files the person picked on
their own machine, not paths the agent chose to open; the safety model
gates the agent's own file access.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import NamedTuple

from aida.providers.base import ImageRef

_logger = logging.getLogger(__name__)

#: Starts the note added to an attached PDF's text when some pages have no
#: text layer; also how the status-bar hint finds such attachments.
SCANNED_ATTACHMENT_MARKER = "[Some pages of this PDF have no text layer."


class PreparedMessage(NamedTuple):
    """The message to send, with what the attachments contributed."""

    #: The typed text followed by one block per attachment.
    text: str
    #: Attachments that could not be read; their block says so.
    failed: list[str]
    #: Attached images, for a profile with vision to see as pixels.
    images: list[ImageRef]
    #: Each readable attachment's block, kept beside its copy in the
    #: conversation's folder so it shows what the model received.
    texts: dict[str, str]


def pdf_has_scanned_pages(path: str) -> bool:
    """Whether a PDF has pages without a text layer; ``False`` if it cannot
    be checked."""
    from aida.documents.readers import INTERACTIVE_MAX_PDF_PAGES, pdf_needs_conversion

    try:
        return pdf_needs_conversion(Path(path), INTERACTIVE_MAX_PDF_PAGES)
    except Exception:  # noqa: BLE001 - a hint, never a reason to fail an attachment
        return False


def read_attachment_for_model(path: str) -> tuple[str, bool]:
    """``(block, ok)`` for one attachment; never raises.

    A failed read still yields a block ("could not read: …") so both the
    person and the model see it plainly, rather than the message going out
    without the file and the model then hunting for it with read_file. That
    is why every exception is caught, not only the expected ones: a PDF on
    a machine without the optional ``docs`` extra raises
    ``ModuleNotFoundError``, which once escaped the Send handler and lost
    the whole message.
    """
    from aida.documents.readers import (
        INTERACTIVE_MAX_CHARS,
        INTERACTIVE_MAX_PDF_PAGES,
        read_document,
    )

    name = Path(path).name
    try:
        from aida.artifacts.policy import describe_for_model

        artifacts = read_document(
            path, max_chars=INTERACTIVE_MAX_CHARS, max_pdf_pages=INTERACTIVE_MAX_PDF_PAGES
        )
        body = "\n\n".join(
            describe_for_model(a, max_chars=INTERACTIVE_MAX_CHARS) for a in artifacts
        )
    except Exception as exc:  # noqa: BLE001 - see docstring: must never propagate
        _logger.warning("could not read attachment %s: %s", path, exc, exc_info=True)
        detail = str(exc)
        if isinstance(exc, ImportError):
            detail += (
                " — the optional 'docs' extra may not be installed; run "
                'pip install -e ".[docs]" (or ".[dev,gui,docs]") in your AIDA environment'
            )
        return (
            f"--- Attached file: {name} ---\n[could not read: {detail}]\n--- End of {name} ---",
            False,
        )
    if name.lower().endswith(".pdf") and pdf_has_scanned_pages(path):
        # Converting needs the model, which the GUI thread does not have;
        # read_file does it. The session appends the path of the
        # conversation's copy to the message (append_attachment_locations).
        body += (
            f"\n\n{SCANNED_ATTACHMENT_MARKER} To read them, call read_file on "
            "the saved copy listed at the end of this message: AIDA converts those pages "
            "with a vision model when one is set up, and otherwise says why it cannot.]"
        )
    return f"--- Attached file: {name} ---\n{body}\n--- End of {name} ---", True


def prepare_message(text: str, attachments: list[str]) -> PreparedMessage:
    """The typed ``text`` with a block for each attached file.

    An attached image gets both a text block (so the message names it even
    when the profile has no vision) and an ``ImageRef``; whether its pixels
    are sent is decided later, from the profile's ``supports_vision``
    (``aida.providers.vision``).
    """
    if not attachments:
        return PreparedMessage(text, [], [], {})
    from aida.documents.readers import is_image_path

    sections = [text] if text else []
    failed: list[str] = []
    images: list[ImageRef] = []
    texts: dict[str, str] = {}
    for path in attachments:
        block, ok = read_attachment_for_model(path)
        sections.append(block)
        if not ok:
            failed.append(path)
            continue
        texts[path] = block
        if is_image_path(path):
            images.append(ImageRef(path=path))
    return PreparedMessage("\n\n".join(sections), failed, images, texts)


def scanned_attachment_hint(names: list[str], ocr_route: str) -> str:
    """Status-bar text for attached PDFs with scanned pages: what will
    convert them (``ocr_route``, as the session describes it), or why
    nothing can."""
    which = ", ".join(names)
    if ocr_route.startswith(("unavailable", "off")):
        return f". {which} has scanned pages that cannot be read: conversion is {ocr_route}"
    return f". {which} has scanned pages; the agent converts them with {ocr_route} when it reads it"


__all__ = [
    "SCANNED_ATTACHMENT_MARKER",
    "PreparedMessage",
    "pdf_has_scanned_pages",
    "prepare_message",
    "read_attachment_for_model",
    "scanned_attachment_hint",
]
