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


@pytest.mark.parametrize(
    "command",
    [
        "awk '{print $1}' data.txt",
        "docker run -it ubuntu",
        "npm run build",
        "curl -o out.txt https://example.org",
        "sed -i s/a/b/ notes.txt",
        "ln -s a b",
        "unzip data.zip",
        "sqlite3 runs.db",
        "cp a b",
        "tar xf data.tar",
        "pip install numpy",
        "conda install numpy",
        "git config user.name x",
        "git branch -D old",
        "git stash drop",
    ],
)
def test_commands_that_run_write_or_change_get_an_exact_suggestion(command: str):
    """``program *`` for these would run other programs, write any file or
    change an environment without asking."""
    from aida.workspace.command_allowlist import split_command

    suggested = suggest_pattern(command)
    assert split_command(suggested) == split_command(command)
    tokens = split_command(command)
    broad = " ".join([*tokens[:2], "*"]) if len(tokens) > 2 else f"{tokens[0]} *"
    assert wildcard_pattern_warning(broad) is not None


def test_read_only_families_still_get_a_wildcard_without_warning():
    assert suggest_pattern("git log --oneline -5") == "git log *"
    assert wildcard_pattern_warning("git log *") is None
    assert suggest_pattern("docker ps -a") == "docker ps *"
    assert wildcard_pattern_warning("docker ps *") is None


def test_broad_pattern_warnings_skips_patterns_already_allowed():
    from aida.workspace.command_allowlist import broad_pattern_warnings

    assert broad_pattern_warnings(["curl *", "ls *"], ["curl *"]) == []
    warnings = broad_pattern_warnings(["curl *", "ls *", "git *"], [])
    assert len(warnings) == 2


# --- match(): what the * accepted -------------------------------------------


def test_match_returns_the_arguments_the_wildcard_accepted():
    allowlist = CommandAllowlist(patterns=["cat *", "git log *"])
    assert allowlist.match("cat a.txt b.txt") == ["a.txt", "b.txt"]
    assert allowlist.match("git log --oneline -5") == ["--oneline", "-5"]
    assert allowlist.match("rm a.txt") is None


def test_match_is_empty_for_an_exact_pattern():
    assert CommandAllowlist(patterns=["cat /etc/hosts"]).match("cat /etc/hosts") == []


def test_match_prefers_the_pattern_that_names_the_most():
    """Every word a pattern spells out was allowed by the user; only the
    rest needs a closer look."""
    allowlist = CommandAllowlist(patterns=["cat *", "cat /etc/hosts"])
    assert allowlist.match("cat /etc/hosts") == []
    assert allowlist.match("cat /etc/passwd") == ["/etc/passwd"]


# --- the read-only patterns offered in the GUI ------------------------------


def test_read_only_patterns_are_none_of_the_broad_ones():
    from aida.workspace.command_allowlist import read_only_patterns

    patterns = [pattern for pattern, _description in read_only_patterns()]
    assert patterns and len(patterns) == len(set(patterns))
    assert [p for p in patterns if wildcard_pattern_warning(p) is not None] == []
    assert all(description for _pattern, description in read_only_patterns())


def test_read_only_patterns_offer_only_real_programs_on_windows(monkeypatch):
    """run_command has no shell, so cmd built-ins such as dir and type
    cannot run."""
    from aida.workspace import command_allowlist

    monkeypatch.setattr(command_allowlist.os, "name", "nt")
    windows = [p for p, _d in command_allowlist.read_only_patterns()]
    monkeypatch.setattr(command_allowlist.os, "name", "posix")
    posix = [p for p, _d in command_allowlist.read_only_patterns()]
    assert "where *" in windows and "ls *" not in windows
    assert not any(p.split()[0] in {"dir", "type"} for p in windows)
    assert "cat *" in posix and "where *" not in posix
