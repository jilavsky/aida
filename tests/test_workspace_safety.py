"""Tests for aida.workspace.safety.SafetyGuard — containment (incl. ``..``
and symlink escape), relaxed/confirm mode behavior, trash-move delete, and
the always-confirm-outside-allowed-folders rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from aida.workspace.command_allowlist import CommandAllowlist
from aida.workspace.safety import (
    ConfirmationDenied,
    ConfirmationRequest,
    SafetyGuard,
    deny_all,
    normalize_path,
    relaxed_mode_warning_if_newly_enabled,
    unique_destination,
)


def _approve_all():
    async def _confirm(_request: ConfirmationRequest) -> bool:
        return True

    return _confirm


def _deny_specific(*paths: str):
    denied = {str(Path(p).resolve(strict=False)) for p in paths}

    async def _confirm(request: ConfirmationRequest) -> bool:
        return request.path not in denied

    return _confirm


# --- containment -------------------------------------------------------


def test_is_allowed_true_for_path_inside_root(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path])
    assert guard.is_allowed(tmp_path / "sub" / "file.txt")


def test_is_allowed_true_for_root_itself(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path])
    assert guard.is_allowed(tmp_path)


def test_is_allowed_false_for_sibling_folder(tmp_path: Path):
    allowed = tmp_path / "allowed"
    sibling = tmp_path / "sibling"
    allowed.mkdir()
    sibling.mkdir()
    guard = SafetyGuard(allowed_roots=[allowed])
    assert not guard.is_allowed(sibling / "file.txt")


def test_dotdot_escape_is_normalized_and_blocked(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (tmp_path / "secret.txt").write_text("nope")
    guard = SafetyGuard(allowed_roots=[allowed])
    escaping = allowed / ".." / "secret.txt"
    assert not guard.is_allowed(escaping)


def test_symlink_escape_is_blocked(tmp_path: Path):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (outside / "real.txt").write_text("secret")
    link = allowed / "link_to_outside"
    link.symlink_to(outside)

    guard = SafetyGuard(allowed_roots=[allowed])
    # link_to_outside/real.txt *looks* like it's under `allowed`, but
    # resolving the symlink lands it under `outside`, which isn't allowed.
    assert not guard.is_allowed(link / "real.txt")


def test_symlink_inside_allowed_root_targeting_allowed_root_is_fine(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    real_target = allowed / "real_dir"
    real_target.mkdir()
    link = allowed / "link"
    link.symlink_to(real_target)
    guard = SafetyGuard(allowed_roots=[allowed])
    assert guard.is_allowed(link / "file.txt")


# --- mode behavior -------------------------------------------------------


@pytest.mark.asyncio
async def test_relaxed_mode_write_inside_allowed_needs_no_confirmation(tmp_path: Path):
    calls = []

    async def _confirm(request: ConfirmationRequest) -> bool:
        calls.append(request)
        return True

    guard = SafetyGuard(allowed_roots=[tmp_path], mode="relaxed", confirm_callback=_confirm)
    result = await guard.authorize_write(tmp_path / "out.txt")
    assert result == (tmp_path / "out.txt").resolve()
    assert calls == []  # never asked


@pytest.mark.asyncio
async def test_confirm_mode_write_inside_allowed_asks_and_honors_approval(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=_approve_all())
    result = await guard.authorize_write(tmp_path / "out.txt")
    assert result == (tmp_path / "out.txt").resolve()


@pytest.mark.asyncio
async def test_confirm_mode_write_inside_allowed_raises_when_declined(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=deny_all)
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_write(tmp_path / "out.txt")


@pytest.mark.asyncio
async def test_relaxed_mode_read_inside_allowed_needs_no_confirmation(tmp_path: Path):
    (tmp_path / "in.txt").write_text("hi")
    calls = []

    async def _confirm(request):
        calls.append(request)
        return True

    guard = SafetyGuard(allowed_roots=[tmp_path], mode="relaxed", confirm_callback=_confirm)
    await guard.authorize_read(tmp_path / "in.txt")
    assert calls == []


@pytest.mark.asyncio
async def test_confirm_mode_read_inside_allowed_ALSO_needs_no_confirmation(tmp_path: Path):
    """Per-mode confirmation is about mutating actions (write/delete); a
    read of a file the workspace was already configured to read isn't
    gated even in 'confirm' mode."""
    calls = []

    async def _confirm(request):
        calls.append(request)
        return True

    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=_confirm)
    await guard.authorize_read(tmp_path / "in.txt")
    assert calls == []


# --- always-confirm outside allowed folders, regardless of mode ---------


@pytest.mark.asyncio
async def test_relaxed_mode_still_confirms_outside_allowed_folders(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    calls = []

    async def _confirm(request):
        calls.append(request)
        return True

    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", confirm_callback=_confirm)
    await guard.authorize_write(outside)
    assert len(calls) == 1
    assert calls[0].action == "write"


@pytest.mark.asyncio
async def test_write_outside_allowed_folders_denied_by_default(tmp_path: Path):
    """No confirm_callback wired in at all -> deny_all -> safe by default."""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    guard = SafetyGuard(allowed_roots=[allowed])
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_write(tmp_path / "outside.txt")


@pytest.mark.asyncio
async def test_read_outside_allowed_folders_requires_confirmation(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    guard = SafetyGuard(allowed_roots=[allowed], confirm_callback=deny_all)
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_read(outside)


# --- for_workspace convenience constructor -------------------------------


def test_for_workspace_unions_source_target_and_global_folders(tmp_path: Path):
    src = tmp_path / "src"
    tgt = tmp_path / "tgt"
    glob = tmp_path / "shared"
    guard = SafetyGuard.for_workspace(
        source_folders=[str(src)], target_folder=str(tgt), global_allowed_folders=[str(glob)]
    )
    assert guard.is_allowed(src / "a.txt")
    assert guard.is_allowed(tgt / "b.txt")
    assert guard.is_allowed(glob / "c.txt")


def test_for_workspace_with_no_target_folder(tmp_path: Path):
    src = tmp_path / "src"
    guard = SafetyGuard.for_workspace(source_folders=[str(src)], target_folder=None)
    assert guard.is_allowed(src / "a.txt")
    assert not guard.is_allowed(tmp_path / "elsewhere.txt")


# --- delete = move to _trash ----------------------------------------------


@pytest.mark.asyncio
async def test_delete_moves_file_into_trash_under_allowed_root(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    victim = allowed / "sub" / "doomed.txt"
    victim.parent.mkdir()
    victim.write_text("bye")

    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed")
    destination = await guard.delete(victim)

    assert not victim.exists()
    assert destination.exists()
    assert destination.parent == allowed / "_trash"
    assert destination.read_text() == "bye"


@pytest.mark.asyncio
async def test_delete_collision_safe_naming_in_trash(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    trash = allowed / "_trash"
    trash.mkdir()
    (trash / "doomed.txt").write_text("already here")

    victim = allowed / "doomed.txt"
    victim.write_text("new one")

    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed")
    destination = await guard.delete(victim)

    assert destination.name == "doomed (1).txt"
    assert destination.read_text() == "new one"
    assert (trash / "doomed.txt").read_text() == "already here"  # untouched


@pytest.mark.asyncio
async def test_delete_with_trash_disabled_hard_deletes(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    victim = allowed / "doomed.txt"
    victim.write_text("bye")

    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", trash_enabled=False)
    await guard.delete(victim)

    assert not victim.exists()
    assert not (allowed / "_trash").exists()


@pytest.mark.asyncio
async def test_delete_of_missing_file_raises_file_not_found(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed")
    with pytest.raises(FileNotFoundError):
        await guard.delete(allowed / "does-not-exist.txt")


@pytest.mark.asyncio
async def test_delete_outside_allowed_folders_confirms_first(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("bye")
    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", confirm_callback=_approve_all())
    destination = await guard.delete(outside)
    assert destination.parent == tmp_path / "_trash"


@pytest.mark.asyncio
async def test_delete_declined_leaves_file_in_place(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    victim = allowed / "doomed.txt"
    victim.write_text("bye")
    guard = SafetyGuard(allowed_roots=[allowed], mode="confirm", confirm_callback=deny_all)
    with pytest.raises(ConfirmationDenied):
        await guard.delete(victim)
    assert victim.exists()


# --- unique_destination helper --------------------------------------------


def test_unique_destination_returns_same_path_if_free(tmp_path: Path):
    target = tmp_path / "file.txt"
    assert unique_destination(target) == target


def test_unique_destination_appends_counter_on_collision(tmp_path: Path):
    (tmp_path / "file.txt").write_text("x")
    (tmp_path / "file (1).txt").write_text("y")
    result = unique_destination(tmp_path / "file.txt")
    assert result == tmp_path / "file (2).txt"


# --- relaxed-mode one-time warning ----------------------------------------


def test_relaxed_mode_warning_on_transition_from_confirm():
    assert relaxed_mode_warning_if_newly_enabled("confirm", "relaxed") is not None


def test_relaxed_mode_warning_on_first_creation_as_relaxed():
    assert relaxed_mode_warning_if_newly_enabled(None, "relaxed") is not None


def test_no_warning_when_already_relaxed():
    assert relaxed_mode_warning_if_newly_enabled("relaxed", "relaxed") is None


def test_no_warning_when_switching_to_confirm():
    assert relaxed_mode_warning_if_newly_enabled("relaxed", "confirm") is None


# --- debug logging (bug report: "may be add more console debug errors
# which we can disable later? ... change the debug level so I can help
# with console report?") ----------------------------------------------


@pytest.mark.asyncio
async def test_authorize_outside_allowed_folders_logs_at_info(tmp_path: Path, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="aida.safety")
    guard = SafetyGuard(allowed_roots=[tmp_path / "allowed"], confirm_callback=_approve_all())
    outside = tmp_path / "elsewhere" / "note.txt"

    await guard.authorize_read(outside)

    messages = [r.message for r in caplog.records if r.name == "aida.safety"]
    assert any("outside allowed folders" in m for m in messages)
    assert any("approved" in m for m in messages)


@pytest.mark.asyncio
async def test_authorize_inside_allowed_folders_logs_at_debug(tmp_path: Path, caplog):
    import logging

    caplog.set_level(logging.DEBUG, logger="aida.safety")
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", confirm_callback=_approve_all())

    # authorize_read bypasses _authorize entirely for in-bounds paths (reads
    # inside allowed folders are never gated — see its docstring), so this
    # exercises authorize_write, which always goes through _authorize and
    # therefore always logs.
    await guard.authorize_write(allowed / "note.txt")

    messages = [r.message for r in caplog.records if r.name == "aida.safety"]
    assert any("inside_allowed_roots=True" in m for m in messages)


# --- authorize_run_script (Phase 9: mode-governed, no allowlist) -----------


@pytest.mark.asyncio
async def test_run_script_relaxed_mode_inside_allowed_needs_no_confirmation(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="relaxed", confirm_callback=deny_all)
    cwd = await guard.authorize_run_script(tmp_path / "script.py")
    assert cwd == (tmp_path / "script.py").resolve()


@pytest.mark.asyncio
async def test_run_script_confirm_mode_inside_allowed_asks_and_honors_approval(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=_approve_all())
    await guard.authorize_run_script(tmp_path / "script.py")


@pytest.mark.asyncio
async def test_run_script_confirm_mode_inside_allowed_raises_when_declined(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=deny_all)
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_run_script(tmp_path / "script.py")


@pytest.mark.asyncio
async def test_run_script_outside_allowed_folders_always_confirms(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "elsewhere" / "script.py"
    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", confirm_callback=deny_all)
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_run_script(outside)


# --- authorize_execute (Phase 9: command allowlist) -------------------------


@pytest.mark.asyncio
async def test_execute_relaxed_mode_inside_allowed_and_allowlisted_needs_no_confirmation(
    tmp_path: Path,
):
    guard = SafetyGuard(
        allowed_roots=[tmp_path],
        mode="relaxed",
        confirm_callback=deny_all,
        command_allowlist=CommandAllowlist(["git status"]),
    )
    cwd = await guard.authorize_execute("git status", tmp_path)
    assert cwd == tmp_path.resolve()


@pytest.mark.asyncio
async def test_execute_confirm_mode_inside_allowed_and_allowlisted_needs_no_confirmation(
    tmp_path: Path,
):
    """Listing a command is consent for it in confirm mode too (DESIGN.md
    §5, 2026-12-23); before, the allowlist did nothing in confirm mode."""
    guard = SafetyGuard(
        allowed_roots=[tmp_path],
        mode="confirm",
        confirm_callback=deny_all,
        command_allowlist=CommandAllowlist(["git status"]),
    )
    cwd = await guard.authorize_execute("git status", tmp_path)
    assert cwd == tmp_path.resolve()


@pytest.mark.asyncio
async def test_execute_confirm_mode_still_asks_for_an_unlisted_command(tmp_path: Path):
    confirm, seen = _record()
    guard = SafetyGuard(
        allowed_roots=[tmp_path],
        mode="confirm",
        confirm_callback=confirm,
        command_allowlist=CommandAllowlist(["git status"]),
    )
    await guard.authorize_execute("git push", tmp_path)
    assert len(seen) == 1
    assert seen[0].reason == "not_allowed"
    assert seen[0].cwd == str(tmp_path.resolve())
    assert seen[0].in_allowed_roots is False  # never approved by --yes-in-allowed


@pytest.mark.asyncio
async def test_execute_outside_the_folders_says_so(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    confirm, seen = _record()
    guard = SafetyGuard(
        allowed_roots=[allowed],
        mode="relaxed",
        confirm_callback=confirm,
        command_allowlist=CommandAllowlist(["git status"]),
    )
    await guard.authorize_execute("git status", tmp_path)
    assert seen[0].reason == "outside_folders"


@pytest.mark.asyncio
async def test_execute_outside_allowed_folders_always_confirms_even_in_relaxed_mode(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    guard = SafetyGuard(
        allowed_roots=[allowed],
        mode="relaxed",
        confirm_callback=deny_all,
        command_allowlist=CommandAllowlist(["git status"]),
    )
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_execute("git status", outside)


@pytest.mark.asyncio
async def test_execute_not_allowlisted_always_confirms_even_in_relaxed_mode(tmp_path: Path):
    guard = SafetyGuard(
        allowed_roots=[tmp_path], mode="relaxed", confirm_callback=deny_all
    )  # empty allowlist
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_execute("rm -rf /", tmp_path)


@pytest.mark.asyncio
async def test_execute_not_allowlisted_approved_still_runs(tmp_path: Path):
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="relaxed", confirm_callback=_approve_all())
    cwd = await guard.authorize_execute("some-unlisted-command", tmp_path)
    assert cwd == tmp_path.resolve()


@pytest.mark.asyncio
async def test_for_workspace_wires_command_allowlist():
    guard = SafetyGuard.for_workspace(command_allowlist=["git status"])
    assert guard.command_allowlist.is_allowed("git status")
    assert not guard.command_allowlist.is_allowed("ls")


# --- remember_scope (Phase 11: "Allow for this chat") -----------------------


def _record():
    seen: list[ConfirmationRequest] = []

    async def _confirm(request: ConfirmationRequest) -> bool:
        seen.append(request)
        return True

    return _confirm, seen


@pytest.mark.asyncio
async def test_authorize_write_remember_scope_is_containing_folder(tmp_path: Path):
    confirm, seen = _record()
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=confirm)
    await guard.authorize_write(tmp_path / "sub" / "out.txt")
    assert seen[0].remember_scope == str((tmp_path / "sub").resolve())


@pytest.mark.asyncio
async def test_authorize_delete_remember_scope_is_containing_folder(tmp_path: Path):
    target = tmp_path / "old.txt"
    target.write_text("x")
    confirm, seen = _record()
    guard = SafetyGuard(allowed_roots=[tmp_path], mode="confirm", confirm_callback=confirm)
    await guard.authorize_delete(target)
    assert seen[0].remember_scope == str(tmp_path.resolve())


@pytest.mark.asyncio
async def test_authorize_read_outside_roots_remember_scope_is_containing_folder(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside_dir = tmp_path / "elsewhere"
    outside_dir.mkdir()
    outside_file = outside_dir / "notes.txt"
    confirm, seen = _record()
    guard = SafetyGuard(allowed_roots=[allowed], mode="relaxed", confirm_callback=confirm)
    await guard.authorize_read(outside_file)
    assert seen[0].remember_scope == str(outside_dir.resolve())
    assert seen[0].in_allowed_roots is False


@pytest.mark.asyncio
async def test_authorize_execute_remember_scope_is_cwd(tmp_path: Path):
    confirm, seen = _record()
    guard = SafetyGuard(
        allowed_roots=[tmp_path],
        mode="confirm",
        confirm_callback=confirm,
    )
    await guard.authorize_execute("git status", tmp_path)
    assert seen[0].remember_scope == str(tmp_path.resolve())


@pytest.mark.asyncio
async def test_run_script_and_execute_use_distinct_actions_even_with_the_same_folder(
    tmp_path: Path,
):
    """Regression: authorize_run_script and authorize_execute used to both
    say action="execute". RememberingConfirm's cache key is
    (action, remember_scope), so if a script's folder and a command's cwd
    coincide (as they do here), sharing the action string would let
    approving one silently approve the other."""
    confirm, seen = _record()
    guard = SafetyGuard(
        allowed_roots=[tmp_path],
        mode="confirm",
        confirm_callback=confirm,
    )
    await guard.authorize_run_script(tmp_path / "script.py")
    await guard.authorize_execute("git status", tmp_path)

    actions = {r.action for r in seen}
    assert actions == {"run_script", "execute"}
    scopes = {r.remember_scope for r in seen}
    assert scopes == {str(tmp_path.resolve())}, (
        "both requests share the same folder scope, by design"
    )


# --- normalize_path fallback for mounts resolve() can't handle ---------


def test_normalize_path_falls_back_when_resolve_raises_oserror(tmp_path, monkeypatch):
    """Regression: on Windows, ``Path.resolve()`` can raise
    ``OSError: [WinError 1005]`` against an SSHFS/WinFsp network mount that
    doesn't support the volume-information query the call depends on — not
    an actually-corrupt volume, just an API the FUSE-backed driver doesn't
    implement. ``normalize_path`` must degrade to syntactic normalization
    rather than let that exception take down every read/write against the
    mount."""

    def _boom(self, strict=False):
        raise OSError("[WinError 1005] The volume does not contain a recognized file system")

    monkeypatch.setattr(Path, "resolve", _boom)
    messy = tmp_path / "sub" / ".." / "file.txt"
    # The fallback only promises syntactic normalization (os.path.normpath),
    # not symlink resolution -- verify it actually collapsed the ".." rather
    # than propagating the OSError or returning the path untouched.
    result = normalize_path(messy)
    assert ".." not in result.parts
    assert result == tmp_path / "file.txt"


# --- read-only roots (the skills folder) -------------------------------------


@pytest.mark.asyncio
async def test_read_only_root_reads_without_asking_but_writes_are_confirmed(tmp_path: Path):
    skills = tmp_path / "skills"
    (skills / "s").mkdir(parents=True)
    asked = []

    async def _confirm(request: ConfirmationRequest) -> bool:
        asked.append(request.action)
        return False

    guard = SafetyGuard(
        allowed_roots=[tmp_path / "target"],
        mode="relaxed",
        confirm_callback=_confirm,
        read_only_roots=[skills],
    )
    await guard.authorize_read(skills / "s" / "SKILL.md")
    assert asked == []
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_write(skills / "s" / "SKILL.md")
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_delete(skills / "s" / "SKILL.md")
    assert asked == ["write", "delete"]


def test_for_workspace_passes_read_only_folders(tmp_path: Path):
    guard = SafetyGuard.for_workspace(
        target_folder=str(tmp_path / "t"), read_only_folders=[str(tmp_path / "skills")]
    )
    assert guard.is_read_only(tmp_path / "skills" / "x" / "scripts" / "a.py")
    assert not guard.is_read_only(tmp_path / "t" / "a.py")


@pytest.mark.asyncio
async def test_a_readable_root_allows_reads_only(tmp_path: Path):
    """The conversation's attachments folder: read without asking, but a
    write, a delete or running an attached script is still confirmed."""
    attachments = tmp_path / "records" / "attachments" / "abcd1234"
    attachments.mkdir(parents=True)
    script = attachments / "run.py"
    script.write_text("print(1)")
    guard = SafetyGuard(allowed_roots=[tmp_path / "work"], mode="relaxed")
    guard.allow_reading(attachments)
    guard.allow_reading(attachments)
    assert len(guard.readable_roots) == 1
    assert await guard.authorize_read(script) == script.resolve()
    for check in (guard.authorize_write, guard.authorize_delete, guard.authorize_run_script):
        with pytest.raises(ConfirmationDenied):
            await check(script)


# --- allowed commands naming a path outside the folders (L5) -----------------


def _recorder():
    seen: list[ConfirmationRequest] = []

    async def _confirm(request: ConfirmationRequest) -> bool:
        seen.append(request)
        return True

    return seen, _confirm


def _cat_guard(root: Path, confirm, patterns=("cat *",)) -> SafetyGuard:
    return SafetyGuard(
        allowed_roots=[root],
        mode="relaxed",
        confirm_callback=confirm,
        command_allowlist=CommandAllowlist(patterns=list(patterns)),
    )


@pytest.mark.asyncio
async def test_an_allowed_command_inside_the_folders_still_runs_unasked(tmp_path: Path):
    seen, confirm = _recorder()
    guard = _cat_guard(tmp_path, confirm, patterns=("cat *", "ls *", "git log *"))
    for command in ("cat notes.txt", "ls -la", "git log --oneline HEAD~3", "cat sub/a.txt"):
        await guard.authorize_execute(command, tmp_path)
    assert seen == []


@pytest.mark.asyncio
async def test_an_allowed_command_naming_a_path_outside_asks(tmp_path: Path):
    """The cat * gap: an allowed pattern does not consent to reading
    anything outside the workspace's folders."""
    root = tmp_path / "ws"
    root.mkdir()
    secret = tmp_path / "secret.txt"
    seen, confirm = _recorder()
    guard = _cat_guard(root, confirm)
    commands = [
        f"cat {secret}",
        "cat ../secret.txt",
        "cat ~/.ssh/id_rsa",
    ]
    for command in commands:
        await guard.authorize_execute(command, root)
    assert [r.reason for r in seen] == ["path_outside"] * 3
    assert all(r.remember_scope is None and not r.in_allowed_roots for r in seen)
    assert seen[0].outside_paths == (str(secret.resolve()),)
    assert seen[1].outside_paths == (str(secret.resolve()),)


@pytest.mark.asyncio
async def test_option_values_are_checked_too(tmp_path: Path):
    seen, confirm = _recorder()
    guard = _cat_guard(tmp_path, confirm, patterns=("grep *", "cc *"))
    await guard.authorize_execute("grep --file=/etc/passwd x notes.txt", tmp_path)
    await guard.authorize_execute("cc -I/usr/include main.c", tmp_path)
    await guard.authorize_execute("grep -rn needle .", tmp_path)
    assert [r.reason for r in seen] == ["path_outside", "path_outside"]


@pytest.mark.asyncio
async def test_an_exact_pattern_consents_to_the_paths_it_names(tmp_path: Path):
    seen, confirm = _recorder()
    guard = _cat_guard(tmp_path, confirm, patterns=("cat /etc/hosts",))
    await guard.authorize_execute("cat /etc/hosts", tmp_path)
    assert seen == []


@pytest.mark.asyncio
async def test_a_path_in_another_allowed_folder_is_inside(tmp_path: Path):
    ws, data = tmp_path / "ws", tmp_path / "data"
    ws.mkdir()
    data.mkdir()
    seen, confirm = _recorder()
    guard = SafetyGuard(
        allowed_roots=[ws, data],
        mode="relaxed",
        confirm_callback=confirm,
        command_allowlist=CommandAllowlist(patterns=["cat *"]),
    )
    await guard.authorize_execute(f"cat {data / 'run1.dat'}", ws)
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.skipif(__import__("sys").platform == "win32", reason="symlinks need privileges")
async def test_a_symlink_inside_pointing_outside_asks(tmp_path: Path):
    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "outside.txt").write_text("x")
    (root / "link.txt").symlink_to(tmp_path / "outside.txt")
    seen, confirm = _recorder()
    await _cat_guard(root, confirm).authorize_execute("cat link.txt", root)
    assert [r.reason for r in seen] == ["path_outside"]


@pytest.mark.asyncio
async def test_declining_a_path_outside_refuses_the_command(tmp_path: Path):
    guard = _cat_guard(tmp_path / "ws", deny_all)
    (tmp_path / "ws").mkdir()
    with pytest.raises(ConfirmationDenied):
        await guard.authorize_execute("cat /etc/passwd", tmp_path / "ws")
