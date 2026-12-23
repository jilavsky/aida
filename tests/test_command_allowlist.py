from __future__ import annotations

import pytest

from aida.workspace.command_allowlist import (
    CommandAllowlist,
    split_command,
    suggest_pattern,
    wildcard_pattern_warning,
)


def test_empty_allowlist_allows_nothing():
    allowlist = CommandAllowlist.empty()
    assert not allowlist.is_allowed("git status")


def test_exact_match_is_allowed():
    allowlist = CommandAllowlist(patterns=["git status", "ls"])
    assert allowlist.is_allowed("git status")
    assert allowlist.is_allowed("ls")


def test_exact_match_with_extra_args_is_not_allowed():
    allowlist = CommandAllowlist(patterns=["git status"])
    assert not allowlist.is_allowed("git status --short")


def test_trailing_wildcard_matches_any_further_arguments():
    allowlist = CommandAllowlist(patterns=["git log *"])
    assert allowlist.is_allowed("git log")
    assert allowlist.is_allowed("git log --oneline -5")
    assert allowlist.is_allowed("git log HEAD~3..HEAD")


def test_trailing_wildcard_does_not_match_a_different_leading_command():
    allowlist = CommandAllowlist(patterns=["git log *"])
    assert not allowlist.is_allowed("git status")
    assert not allowlist.is_allowed("git")


def test_unmatched_command_is_not_allowed():
    allowlist = CommandAllowlist(patterns=["git status", "ls"])
    assert not allowlist.is_allowed("rm -rf /")


def test_quoted_arguments_tokenize_like_a_real_shell():
    allowlist = CommandAllowlist(patterns=["echo *"])
    assert allowlist.is_allowed('echo "hello world"')


def test_unbalanced_quotes_are_not_allowed_not_an_error():
    allowlist = CommandAllowlist(patterns=["git status"])
    assert not allowlist.is_allowed('git "status')


def test_blank_command_is_not_allowed():
    allowlist = CommandAllowlist(patterns=["git status"])
    assert not allowlist.is_allowed("")
    assert not allowlist.is_allowed("   ")


def test_blank_pattern_in_the_list_is_ignored():
    allowlist = CommandAllowlist(patterns=["", "git status"])
    assert allowlist.is_allowed("git status")
    assert not allowlist.is_allowed("")


# --- suggest_pattern: the "Always allow…" starting point --------------------


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git log --oneline -5", "git log *"),
        ("git status", "git status"),
        ("ls -la /data", "ls *"),
        ("ls", "ls"),
        ("conda list numpy", "conda list *"),
        ("/usr/bin/du -sh .", "/usr/bin/du *"),
        ("", ""),
    ],
)
def test_suggest_pattern(command: str, expected: str) -> None:
    assert suggest_pattern(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        "python3 script.py --fast",
        "/usr/bin/python3.11 x.py",
        'bash -c "echo hi"',
        "rm -rf /tmp/x",
        "sudo ls",
        "find . -name '*.tmp' -delete",
        "conda run -n env python a.py",
        "uv run pytest",
        "git clean -fdx",
    ],
)
def test_suggest_pattern_is_the_exact_command_when_arguments_decide_everything(
    command: str,
) -> None:
    """``python *``, ``bash *`` or ``rm *`` would allow anything at all."""
    pattern = suggest_pattern(command)
    assert split_command(pattern) == split_command(command)
    assert CommandAllowlist(patterns=[pattern]).is_allowed(command)


@pytest.mark.parametrize(
    "pattern",
    ["*", "python *", "bash *", "rm *", "conda run *", "sudo *", "git *", "uv *"],
)
def test_wildcard_pattern_warning_flags_patterns_that_allow_anything(pattern: str) -> None:
    assert wildcard_pattern_warning(pattern)


@pytest.mark.parametrize(
    "pattern", ["git log *", "ls *", "conda list *", "python x.py", "git status", ""]
)
def test_wildcard_pattern_warning_leaves_narrow_patterns_alone(pattern: str) -> None:
    assert wildcard_pattern_warning(pattern) is None


def test_suggested_pattern_allows_the_command_it_came_from() -> None:
    for command in ("git log --oneline -5", "ls -la /data", "git status", "conda list numpy"):
        assert CommandAllowlist(patterns=[suggest_pattern(command)]).is_allowed(command)


def test_suggest_pattern_quotes_a_program_path_with_spaces() -> None:
    pattern = suggest_pattern('"/Applications/My Tool/run" --x')
    assert pattern == '"/Applications/My Tool/run" *'
    assert CommandAllowlist(patterns=[pattern]).is_allowed('"/Applications/My Tool/run" --x')
