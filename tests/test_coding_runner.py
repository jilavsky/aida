from __future__ import annotations

import sys
from pathlib import Path

import pytest

from aida.coding.runner import run_python_script, run_subprocess


@pytest.mark.asyncio
async def test_run_subprocess_captures_stdout_and_returncode(tmp_path: Path):
    result = await run_subprocess([sys.executable, "-c", "print('hi')"], cwd=tmp_path, timeout=10.0)
    assert result.returncode == 0
    assert "hi" in result.stdout
    assert not result.timed_out


@pytest.mark.asyncio
async def test_run_subprocess_captures_stderr(tmp_path: Path):
    result = await run_subprocess(
        [sys.executable, "-c", "import sys; sys.stderr.write('oops')"], cwd=tmp_path, timeout=10.0
    )
    assert "oops" in result.stderr


@pytest.mark.asyncio
async def test_run_subprocess_surfaces_nonzero_returncode(tmp_path: Path):
    result = await run_subprocess(
        [sys.executable, "-c", "import sys; sys.exit(3)"], cwd=tmp_path, timeout=10.0
    )
    assert result.returncode == 3
    assert not result.timed_out


@pytest.mark.asyncio
async def test_run_subprocess_kills_a_runaway_process_on_timeout(tmp_path: Path):
    result = await run_subprocess(
        [sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path, timeout=0.2
    )
    assert result.timed_out is True
    assert result.returncode != 0


@pytest.mark.asyncio
async def test_run_subprocess_on_started_receives_the_live_process(tmp_path: Path):
    """Phase 9 GUI Kill button: ChatBridge needs a live Process handle to
    cancel a run before its timeout — on_started is how it gets one."""
    seen = []
    result = await run_subprocess(
        [sys.executable, "-c", "print('hi')"], cwd=tmp_path, timeout=10.0, on_started=seen.append
    )
    assert len(seen) == 1
    assert seen[0].pid is not None
    assert not result.timed_out


@pytest.mark.asyncio
async def test_run_subprocess_reports_duration(tmp_path: Path):
    result = await run_subprocess([sys.executable, "-c", "pass"], cwd=tmp_path, timeout=10.0)
    assert result.duration_seconds >= 0.0


@pytest.mark.asyncio
async def test_run_subprocess_uses_given_cwd(tmp_path: Path):
    (tmp_path / "marker.txt").write_text("hello", encoding="utf-8")
    result = await run_subprocess(
        [sys.executable, "-c", "import pathlib; print(pathlib.Path('marker.txt').read_text())"],
        cwd=tmp_path,
        timeout=10.0,
    )
    assert "hello" in result.stdout


@pytest.mark.asyncio
async def test_run_python_script_runs_the_given_script_with_args(tmp_path: Path):
    script = tmp_path / "echo_args.py"
    script.write_text("import sys; print(' '.join(sys.argv[1:]))", encoding="utf-8")
    result = await run_python_script(script, ["a", "b"], cwd=tmp_path, timeout=10.0)
    assert result.returncode == 0
    assert "a b" in result.stdout


@pytest.mark.asyncio
async def test_run_python_script_defaults_to_sys_executable(tmp_path: Path):
    script = tmp_path / "print_version.py"
    script.write_text("import sys; print(sys.version_info[0])", encoding="utf-8")
    result = await run_python_script(script, cwd=tmp_path, timeout=10.0)
    assert result.stdout.strip() == str(sys.version_info[0])


@pytest.mark.asyncio
async def test_run_python_script_expands_a_tilde_interpreter(tmp_path: Path, monkeypatch):
    """A workspace interpreter typed as ``~/...`` runs, as it would in a shell."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "py").symlink_to(sys.executable)
    script = tmp_path / "hello.py"
    script.write_text("print('hi')")
    result = await run_python_script(script, interpreter="~/py", cwd=tmp_path, timeout=30)
    assert result.returncode == 0
    assert "hi" in result.stdout


def _pid_alive(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == "win32", reason="checks POSIX process ids")
async def test_cancelling_a_run_ends_the_script_and_what_it_started(tmp_path: Path):
    """Quitting AIDA cancels the task running a script; the script and its
    own child must not be left running."""
    import asyncio
    import time

    pid_file = tmp_path / "pids.txt"
    script = (
        "import os, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pid_file)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
        "time.sleep(60)\n"
    )
    task = asyncio.ensure_future(
        run_subprocess([sys.executable, "-c", script], cwd=tmp_path, timeout=60.0)
    )
    deadline = time.monotonic() + 15
    while not (pid_file.exists() and pid_file.read_text().strip()):
        assert time.monotonic() < deadline, "the script never started"
        await asyncio.sleep(0.05)
    pids = [int(pid) for pid in pid_file.read_text().split()]

    started = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < 1.0  # no grace period on cancellation

    deadline = time.monotonic() + 5
    while any(_pid_alive(pid) for pid in pids) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    assert not any(_pid_alive(pid) for pid in pids)
