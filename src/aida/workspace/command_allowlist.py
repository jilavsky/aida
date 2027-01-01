"""Command allowlist (PLAN.md §5, Phase 9): "a short, user-editable list of
safe shell/python invocations runnable inside allowed folders."

Deliberately simple matching, not a shell-parsing engine: a pattern is a
plain command line (``"git status"``, ``"git log *"``) tokenized the same
way the command being checked is (``split_command`` below), so quoting/whitespace
behave the way a user typing the command at a real shell would expect. A
trailing ``"*"`` token means "any further arguments accepted" — the common
case (PLAN.md's own examples: ``git status``, ``ls``, specific scripts) is
exact-match; ``*`` exists for the (also common) case of allowing a read-only
command family like ``git log`` regardless of which ref/path is passed.

This is intentionally *not* a glob/regex engine — no mid-command wildcards,
no shell metacharacter interpretation. A command that isn't a plain,
token-prefix match against some configured pattern is simply not allowed;
``SafetyGuard.authorize_execute`` (safety.py) is what decides what happens
next (always ask for confirmation), not this module.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field

_WILDCARD = "*"


def split_command(command: str) -> list[str]:
    """Split a command line into argv the way the host platform's shell would.

    ``shlex.split``'s default POSIX mode treats a backslash as an escape
    character, which silently destroys every Windows path it is handed:
    ``C:\\Python\\python.exe`` comes back as ``C:Pythonpython.exe``, and
    the subprocess then fails with "[WinError 2] The system cannot find the
    file specified". Non-POSIX mode keeps backslashes intact but leaves the
    quotes attached to quoted tokens (``'"print(1)"'``), so strip one
    matching pair per token to get back to real argv.

    Both the allowlist matcher and ``run_command``'s subprocess launch go
    through this one function, so a pattern and the command it is checked
    against can never be tokenized by different rules.
    """
    if os.name != "nt":
        return shlex.split(command)
    return [_strip_one_quote_pair(token) for token in shlex.split(command, posix=False)]


#: Words that only mean something to a shell; as a program name they either
#: do not exist or, like macOS ``/usr/bin/cd``, run and do nothing.
_SHELL_BUILTINS = frozenset(
    {"cd", "for", "while", "until", "if", "export", "source", ".", "set", "alias", "function"}
)
_SHELL_OPERATOR_CHARS = "|&;<>"


def shell_syntax_problem(command: str) -> str | None:
    """What in ``command`` needs a shell, or ``None`` if it is one plain
    program with arguments. ``run_command`` has no shell (``split_command``
    then ``create_subprocess_exec``): ``cd x && make`` would run ``cd`` with
    junk arguments, exit 0 and do nothing. Operators inside quotes are
    arguments, not operators, and are allowed."""
    if "$(" in command or "`" in command:
        return "command substitution ($(...) or backticks)"
    lexer = shlex.shlex(command, posix=os.name != "nt", punctuation_chars=_SHELL_OPERATOR_CHARS)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None  # unbalanced quotes: split_command reports it
    for token in tokens:
        if token and all(ch in _SHELL_OPERATOR_CHARS for ch in token):
            return f"the shell operator {token!r}"
    if tokens and tokens[0] in _SHELL_BUILTINS:
        return f"the shell keyword {tokens[0]!r}"
    return None


def _strip_one_quote_pair(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ('"', "'"):
        return token[1:-1]
    return token


@dataclass
class CommandAllowlist:
    """Wraps a flat list of pattern strings (already-merged global +
    per-workspace, same union ``SafetyGuard.for_workspace`` already does for
    allowed folders)."""

    patterns: list[str] = field(default_factory=list)

    @classmethod
    def empty(cls) -> CommandAllowlist:
        return cls(patterns=[])

    def is_allowed(self, command: str) -> bool:
        return self.match(command) is not None

    def match(self, command: str) -> list[str] | None:
        """The arguments of ``command`` that a trailing ``*`` accepted, or
        ``None`` when no pattern allows it. ``[]`` for an exact match.

        When several patterns allow the command, the one that names the
        most of it wins: every word a pattern spells out was allowed by the
        user, so only the rest needs a closer look
        (``SafetyGuard.authorize_execute`` checks those for paths outside
        the allowed folders).
        """
        try:
            tokens = split_command(command)
        except ValueError:
            # Unbalanced quotes etc. — not a parseable command, so it can't
            # match a pattern; SafetyGuard treats "not allowed" as "always
            # confirm", not as an error, so this is a safe default.
            return None
        if not tokens:
            return None
        best: list[str] | None = None
        for pattern in self.patterns:
            rest = self._pattern_rest(pattern, tokens)
            if rest is not None and (best is None or len(rest) < len(best)):
                best = rest
        return best

    @staticmethod
    def _pattern_rest(pattern: str, tokens: list[str]) -> list[str] | None:
        try:
            pattern_tokens = split_command(pattern)
        except ValueError:
            return None
        if not pattern_tokens:
            return None
        if pattern_tokens[-1] == _WILDCARD:
            prefix = pattern_tokens[:-1]
            return tokens[len(prefix) :] if tokens[: len(prefix)] == prefix else None
        return [] if tokens == pattern_tokens else None


_SUBCOMMAND_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-_")

#: Programs whose arguments decide everything they do: shells and
#: interpreters (``bash -c``, ``python x.py``, ``awk 'BEGIN{system(...)}'``),
#: programs that run another program (``sudo``, ``env``, ``xargs``,
#: ``make``), and programs that delete, write or overwrite any file their
#: arguments name (``rm``, ``find -delete``, ``sed -i``, ``curl -o``,
#: ``cp``, ``tar xf``). ``program *`` would allow almost anything, so for
#: these the exact command is suggested.
_ARGUMENTS_DECIDE_PROGRAMS = frozenset(
    {
        # shells
        "sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish",
        "cmd", "powershell", "pwsh",
        # interpreters
        "python", "pythonw", "py", "ipython", "perl", "ruby", "node", "deno",
        "rscript", "julia", "osascript", "php", "lua", "tclsh", "wish",
        "awk", "gawk", "mawk", "nawk", "sqlite",
        # programs that run other programs
        "sudo", "su", "doas", "env", "xargs", "nohup", "nice", "time", "timeout",
        "exec", "watch", "parallel", "ssh", "open", "start", "npx", "uvx", "pipx",
        "make", "gmake", "ninja",
        # programs that delete, move or overwrite
        "rm", "rmdir", "del", "erase", "rd", "mv", "move", "dd", "shred", "truncate",
        "chmod", "chown", "chgrp", "find", "kill", "killall", "pkill", "taskkill",
        "rsync", "mkfs", "format", "diskutil", "shutdown", "reboot",
        # programs that write or overwrite whatever file their arguments name
        "sed", "gsed", "curl", "wget", "ln", "cp", "copy", "xcopy", "robocopy",
        "scp", "install", "tee", "unzip", "tar", "7z", "patch",
    }
)  # fmt: skip

#: ``program subcommand`` pairs that run, delete or change what their
#: arguments name (``conda run python x.py``, ``git clean -fdx``,
#: ``docker run``, ``pip install``, ``git config``): exact command, as above.
_ARGUMENTS_DECIDE_SUBCOMMANDS = frozenset(
    {
        ("conda", "run"), ("mamba", "run"), ("micromamba", "run"), ("uv", "run"),
        ("pixi", "run"), ("poetry", "run"), ("pipenv", "run"), ("hatch", "run"),
        ("npm", "exec"), ("pnpm", "exec"), ("yarn", "exec"), ("conda", "remove"),
        ("git", "clean"), ("git", "reset"), ("git", "rm"), ("git", "restore"),
        ("git", "checkout"), ("git", "push"),
        # run another program
        ("npm", "run"), ("pnpm", "run"), ("yarn", "run"), ("docker", "run"),
        ("docker", "exec"), ("podman", "run"), ("podman", "exec"),
        # change an environment
        ("pip", "install"), ("pip", "uninstall"), ("conda", "install"),
        ("conda", "update"), ("conda", "create"), ("mamba", "install"),
        ("mamba", "update"), ("mamba", "remove"), ("micromamba", "install"),
        ("micromamba", "remove"), ("npm", "install"), ("uv", "pip"), ("uv", "add"),
        # change or delete in git
        ("git", "config"), ("git", "branch"), ("git", "stash"),
    }
)  # fmt: skip


def _program_name(token: str) -> str:
    """``/usr/bin/python3.11`` and ``C:\\Python\\python.exe`` -> ``python``:
    the program's base name, lower-case, without a Windows extension or a
    version suffix."""
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".exe", ".bat", ".cmd", ".com", ".ps1"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.rstrip("0123456789.-") or name


def _arguments_decide(tokens: list[str]) -> bool:
    if not tokens:
        return False
    program = _program_name(tokens[0])
    if program in _ARGUMENTS_DECIDE_PROGRAMS:
        return True
    return len(tokens) > 1 and (program, tokens[1].lower()) in _ARGUMENTS_DECIDE_SUBCOMMANDS


def suggest_pattern(command: str) -> str:
    """A starting allowlist pattern for ``command``, for the user to edit.

    Keeps the program and, when the second word looks like a subcommand
    (``git log``, ``conda list``), that word too; any further arguments
    become ``*``. ``git log --oneline -5`` gives ``git log *``,
    ``ls -la /data`` gives ``ls *`` and ``git status`` stays ``git status``.

    For programs whose arguments decide what they do (shells,
    interpreters, ``sudo``, ``rm``, ``conda run``; see
    ``wildcard_pattern_warning``) the exact command is suggested, since
    ``python *`` or ``rm *`` would allow anything. A command that cannot be
    split is returned unchanged.

    Args:
        command: The command line that asked for confirmation.

    Returns:
        The suggested pattern.
    """
    try:
        tokens = split_command(command)
    except ValueError:
        return command.strip()
    if not tokens:
        return ""
    if _arguments_decide(tokens):
        return " ".join(_quote(token) for token in tokens)
    second = tokens[1] if len(tokens) > 1 else ""
    is_subcommand = bool(second) and second[0].isalpha() and set(second) <= _SUBCOMMAND_CHARS
    kept = tokens[:2] if is_subcommand else tokens[:1]
    if len(tokens) > len(kept):
        kept = [*kept, _WILDCARD]
    return " ".join(_quote(token) for token in kept)


def wildcard_pattern_warning(pattern: str) -> str | None:
    """Why ``pattern`` would allow far more than it seems to, or ``None``.

    A pattern ending in ``*`` for a shell, an interpreter, a program that
    runs other programs or one that deletes or writes files (``python *``,
    ``bash *``, ``rm *``, ``curl *``, ``conda run *``) lets the agent run
    almost anything without asking; so does a bare ``*``. The GUI shows
    this before saving such a pattern, wherever it is typed.
    """
    try:
        tokens = split_command(pattern)
    except ValueError:
        return None
    if not tokens or tokens[-1] != _WILDCARD:
        return None
    prefix = tokens[:-1]
    if not prefix:
        return "A pattern of only * allows every command, with any arguments."
    shown = " ".join(_quote(token) for token in prefix)
    if _arguments_decide(prefix):
        return (
            f"{pattern!r} allows {shown} with any arguments. For this program the arguments "
            "decide what runs, or which files are written or deleted, so it lets the agent "
            "do almost anything without asking."
        )
    if len(prefix) == 1:
        program = _program_name(prefix[0])
        risky = sorted(sub for name, sub in _ARGUMENTS_DECIDE_SUBCOMMANDS if name == program)
        if risky:
            listed = ", ".join(f"{shown} {sub}" for sub in risky)
            return (
                f"{pattern!r} allows every {shown} subcommand, including {listed}, which "
                "run, change, delete or publish whatever their arguments name."
            )
    return None


#: Commands that only read, offered to pick from when editing the allowed
#: commands: ``(pattern, what it does)``. None of them writes, deletes or
#: runs another program whatever its arguments, and a path argument outside
#: the allowed folders still asks (``SafetyGuard.authorize_execute``), so
#: ``cat *`` cannot read ``~/.ssh`` unasked. Only real programs: ``run_command``
#: has no shell, so Windows' ``dir`` and ``type`` (cmd built-ins) are left
#: out.
_READ_ONLY_COMMON = (
    ("git status", "Show changed files in a git repository"),
    ("git log *", "Show git history"),
    ("git diff *", "Show changes in a git repository"),
    ("git show *", "Show one git commit or file version"),
    ("conda list *", "List the packages in a conda environment"),
    ("conda env list", "List conda environments"),
    ("pip list", "List installed Python packages"),
    ("pip show *", "Show one installed Python package"),
    ("python --version", "Show the Python version"),
    ("hostname", "Show the computer's name"),
    ("whoami", "Show the user name"),
    ("tree *", "Show a folder tree"),
)
_READ_ONLY_POSIX = (
    ("ls *", "List folders"),
    ("pwd", "Show the current folder"),
    ("cat *", "Show a file"),
    ("head *", "Show the start of a file"),
    ("tail *", "Show the end of a file"),
    ("wc *", "Count lines, words and bytes"),
    ("grep *", "Search inside files"),
    ("file *", "Tell a file's type"),
    ("stat *", "Show a file's size and dates"),
    ("du *", "Show folder sizes"),
    ("df *", "Show free disk space"),
    ("diff *", "Compare two files"),
    ("which *", "Find where a program is"),
    ("h5ls *", "List the contents of an HDF5 file"),
)
_READ_ONLY_WINDOWS = (
    ("where *", "Find where a program is"),
    ("findstr *", "Search inside files"),
)


def read_only_patterns() -> list[tuple[str, str]]:
    """Known read-only command patterns for this platform, with a short
    description of each, for the GUI to offer."""
    extra = _READ_ONLY_WINDOWS if os.name == "nt" else _READ_ONLY_POSIX
    return [*extra, *_READ_ONLY_COMMON]


def broad_pattern_warnings(patterns: list[str], already_allowed: list[str]) -> list[str]:
    """``wildcard_pattern_warning`` for each pattern in ``patterns`` that is
    not in ``already_allowed``: what a newly typed list of allowed commands
    would let run without asking, for the GUI to ask about before saving."""
    known = set(already_allowed)
    warnings = []
    for pattern in dict.fromkeys(patterns):
        if pattern in known:
            continue
        warning = wildcard_pattern_warning(pattern)
        if warning is not None:
            warnings.append(warning)
    return warnings


def _quote(token: str) -> str:
    """Quote a token that holds whitespace or quotes, so the pattern splits
    back to it (``split_command``)."""
    if token == _WILDCARD:
        return token
    if os.name != "nt" and any(char in "'\"\\" for char in token):
        return shlex.quote(token)
    if not any(char.isspace() for char in token):
        return token
    return f'"{token}"'


__all__ = [
    "CommandAllowlist",
    "broad_pattern_warnings",
    "read_only_patterns",
    "split_command",
    "suggest_pattern",
    "wildcard_pattern_warning",
]
