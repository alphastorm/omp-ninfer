"""Stock OMP proof environments and the lifetime of their disposable homes."""
from __future__ import annotations

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

VERSION_RE = re.compile(r"(?:omp/|v)?([0-9]+)[.]([0-9]+)[.]([0-9]+)")
PER_MODEL_STATEFUL_VERSION = (18, 8, 0)


def _version_tuple(version):
    match = VERSION_RE.fullmatch(version) if isinstance(version, str) else None
    return tuple(map(int, match.groups())) if match else None


def uses_per_model_stateful(version):
    """The repository's 18.8.x client epoch and later use model compat, not an override."""
    parsed = _version_tuple(version)
    return parsed is not None and parsed >= PER_MODEL_STATEFUL_VERSION


def client_environment(version, home=None):
    """Isolate stock client state, retaining the historical stateful Responses contract."""
    parsed = _version_tuple(version)
    if parsed is None:
        raise ValueError("client version must be a semantic version")
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("PI_", "OMP_", "XDG_"))}
    if parsed < PER_MODEL_STATEFUL_VERSION:
        environment["PI_OPENAI_STATEFUL"] = "1"
    if home is not None:
        environment.update(HOME=str(home), USERPROFILE=str(home), NO_COLOR="1")
        if os.name == "nt":
            environment.update(LOCALAPPDATA=str(home / "AppData/Local"), APPDATA=str(home / "AppData/Roaming"))
    return environment


def stateful_environment(environment):
    """Content-safe receipt projection of the actual stateful launch environment."""
    return {key: environment[key] for key in ("PI_OPENAI_STATEFUL",) if key in environment}


def _wait_for_exit(pid, timeout):
    """Wait without signalling; a process that has already exited (even a zombie) is done."""
    if sys.platform == "win32":
        import _winapi
        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
        except OSError as error:
            if error.winerror == 87:  # ERROR_INVALID_PARAMETER: PID no longer exists.
                return True
            raise
        try:
            return _winapi.WaitForSingleObject(handle, int(timeout * 1000)) == _winapi.WAIT_OBJECT_0
        finally:
            _winapi.CloseHandle(handle)
    import select
    try:
        if sys.platform == "linux":
            fd = os.pidfd_open(pid)
            try:
                poll = select.poll()
                poll.register(fd, select.POLLIN)
                return bool(poll.poll(timeout * 1000))
            finally:
                os.close(fd)
        with closing(select.kqueue()) as queue:
            event = select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                  fflags=select.KQ_NOTE_EXIT)
            queue.control([event], 0)
            return bool(queue.control(None, 1, timeout))
    except ProcessLookupError:
        return True


def _windows_blockers(home):
    """Best effort only; never print a potentially sensitive command line."""
    if os.name != "nt":
        return ""
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and "
            "$_.CommandLine.IndexOf($env:PROOF_HOME, 'OrdinalIgnoreCase') -ge 0 } | "
            "ForEach-Object { '{0} (PID {1})' -f $_.Name,$_.ProcessId }"],
            env=dict(os.environ, PROOF_HOME=str(home)), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", timeout=3)
        return ", ".join(result.stdout.splitlines())
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _remove_client_home(home, omp, version, timeout=60):
    started = time.monotonic()
    deadline = started + timeout
    runtime = home / ".omp/run/daemon"
    if (runtime / "daemon.db").is_file():
        # The launch claim names the spawning client, not the daemon. Stock `ps --json`
        # does not start or upgrade anything: its daemon PID comes from an authenticated
        # welcome on this HOME's endpoint. Probe once; polling would reset the idle grace.
        result = subprocess.run([str(omp), "ps", "--json"], env=client_environment(version, home),
                                cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=timeout, check=True)
        daemon = json.loads(result.stdout).get("daemon")
        if daemon:
            pid = daemon["pid"]
            if type(pid) is not int or pid <= 0:
                raise ValueError("stock client returned an invalid daemon PID")
            print(f"Stock client daemon started: PID {pid}", file=sys.stderr, flush=True)
            if not _wait_for_exit(pid, max(0, deadline - time.monotonic())):
                raise TimeoutError(f"cleanup blocked: daemon PID {pid} still holds {runtime}; retained {home}")
        else:
            print("Stock client daemon started: database present, already offline", file=sys.stderr)
    while True:
        try:
            shutil.rmtree(home)
            break
        except OSError as error:
            # Sharing/lock violation or an open mapped section. Do not hide permission
            # errors, bad paths, or a broken filesystem behind a minute of retries.
            if getattr(error, "winerror", None) not in (32, 33, 1224):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                holders = _windows_blockers(home)
                raise TimeoutError(f"cleanup blocked: {error}; retained {home}"
                                   + (f"; matching processes: {holders}" if holders else "")) from error
            time.sleep(min(0.1, remaining))
    print(f"Proof HOME removed after {time.monotonic() - started:.3f}s", file=sys.stderr, flush=True)


@contextmanager
def temporary_client_home(prefix, omp, version):
    # TemporaryDirectory would run its own unbounded/unconditional cleanup on an
    # exception (or finalization), losing the tree we deliberately retain on timeout.
    home = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield home
    finally:
        try:
            _remove_client_home(home, omp, version)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Client HOME cleanup blocked at {home}: {error}", file=sys.stderr, flush=True)
            raise
