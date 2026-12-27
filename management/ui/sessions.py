"""Job tracking, PTY terminal sessions, and CLI execution runner for NixBerry UI."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import pty
import queue
import re
import shlex
import signal
import struct
import subprocess
import sys
import termios
import threading

_DEPLOYMENT_DIR = Path(__file__).resolve().parents[1] / "deployment"
if _DEPLOYMENT_DIR.is_dir() and str(_DEPLOYMENT_DIR) not in sys.path:
    sys.path.insert(0, str(_DEPLOYMENT_DIR))

from cli_builders import (
    PLAN_ACTION_FOR_WRITE,
    STREAM_ONLY_ACTIONS,
    sanitize_lang,
    strict_json_loads,
)
from messages import _


class _SubscriberStream:
    """Shared lock-guarded pub/sub state for Job and TerminalSession."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: list[queue.Queue[tuple[str, dict] | None]] = []
        self.status = "running"

    def _history_snapshot(self) -> list[str]:
        raise NotImplementedError

    def subscribe(self) -> tuple[list[str], bool, queue.Queue[tuple[str, dict] | None]]:
        q: queue.Queue[tuple[str, dict] | None] = queue.Queue()
        with self._lock:
            history = self._history_snapshot()
            done = self.status != "running"
            if not done:
                self._subscribers.append(q)
        return history, done, q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict] | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event: tuple[str, dict]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            q.put(event)

    def _finish_subscribers(self, event: tuple[str, dict], subs: list[queue.Queue[tuple[str, dict] | None]]) -> None:
        for q in subs:
            q.put(event)
            q.put(None)


class Job(_SubscriberStream):
    def __init__(
        self,
        job_id: str,
        action: str,
        target: str | None,
        args: list[str],
        display_cmd: str,
        *,
        expect_json: bool = True,
        apply_cmd: str | None = None,
        output_path: str | None = None,
    ):
        super().__init__()
        self.id = job_id
        self.action = action
        self.target = target
        self.args = args
        self.cmd = display_cmd
        self.expect_json = expect_json
        self.apply_cmd = apply_cmd
        self.output_path = output_path
        self.consumed = False
        self.exit_code: int | None = None
        self.stderr_lines: list[str] = []
        self.stdout_text = ""
        self.result: object = None
        self.error: str | None = None
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: str | None = None

    def _history_snapshot(self) -> list[str]:
        return list(self.stderr_lines)

    def summary(self) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "action": self.action,
                "target": self.target,
                "cmd": self.cmd,
                "applyCmd": self.apply_cmd,
                "status": self.status,
                "exitCode": self.exit_code,
                "startedAt": self.started_at,
                "finishedAt": self.finished_at,
                "error": self.error,
            }

    def detail(self) -> dict:
        with self._lock:
            return {
                **self.summary(),
                "stderr": "\n".join(self.stderr_lines),
                "stdout": self.stdout_text,
                "result": self.result,
            }

    def append_stderr(self, line: str) -> None:
        with self._lock:
            self.stderr_lines.append(line)
            subs = list(self._subscribers)
        for q in subs:
            q.put(("stderr", {"line": line}))

    def finish(self, exit_code: int, stdout_text: str, error: str | None = None) -> None:
        parsed = None
        parse_error = error
        if self.expect_json:
            if stdout_text.strip():
                try:
                    parsed = strict_json_loads(stdout_text)
                except (json.JSONDecodeError, ValueError):
                    parsed = None
                    if exit_code == 0 and parse_error is None:
                        parse_error = "Invalid JSON output received from CLI."
            elif exit_code == 0 and parse_error is None:
                parse_error = "Empty JSON output received from CLI."
        elif exit_code == 0 and parse_error is None:
            parsed = {"completed": True, "action": self.action, "target": self.target}
        with self._lock:
            self.exit_code = exit_code
            self.stdout_text = stdout_text
            self.result = parsed
            self.error = parse_error
            self.status = "ok" if exit_code == 0 and parse_error is None else "error"
            self.finished_at = datetime.now(timezone.utc).isoformat()
            payload = self.detail()
            subs = list(self._subscribers)
            self._subscribers.clear()
        self._finish_subscribers(("done", payload), subs)


class TerminalSession(_SubscriberStream):
    """Interactive PTY session for nixberry ssh, unlock, or prepare-image."""

    def __init__(self, session_id: str, mode: str, target: str, display_cmd: str, master_fd: int, proc: subprocess.Popen):
        super().__init__()
        self.id = session_id
        self.mode = mode
        self.target = target
        self.cmd = display_cmd
        self._master_fd: int | None = master_fd
        self._proc = proc
        self.exit_code: int | None = None
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: str | None = None
        self._buffer: list[str] = []
        self._chunk_count = 0
        self._buffer_bytes = 0

    def _history_snapshot(self) -> list[str]:
        return list(self._buffer)

    def summary(self) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "mode": self.mode,
                "target": self.target,
                "cmd": self.cmd,
                "status": self.status,
                "exitCode": self.exit_code,
                "startedAt": self.started_at,
                "finishedAt": self.finished_at,
            }

    def push_chunk(self, raw: bytes) -> None:
        encoded = base64.b64encode(raw).decode("ascii")
        with self._lock:
            self._chunk_count += 1
            self._buffer.append(encoded)
            self._buffer_bytes += len(raw)
            while self._buffer_bytes > 131072 and len(self._buffer) > 1:
                dropped = self._buffer.pop(0)
                self._buffer_bytes -= (len(dropped) * 3) // 4
            subs = list(self._subscribers)
        for q in subs:
            q.put(("data", {"b64": encoded}))

    def output_since(self, cursor: int) -> dict | None:
        with self._lock:
            if cursor == self._chunk_count and self.status == "running":
                return None
            first = self._chunk_count - len(self._buffer)
            return {
                "cursor": self._chunk_count,
                "chunks": self._buffer[max(0, cursor - first):],
                "exit": self.summary() if self.status != "running" else None,
            }

    def write_input(self, text: str) -> None:
        data = text.encode("utf-8")
        with self._lock:
            fd = self._master_fd
            if fd is None or self.status != "running":
                raise ValueError(_("Terminal session is not running."))
        os.write(fd, data)

    def resize(self, cols: int, rows: int) -> None:
        c = max(20, min(400, cols))
        r = max(5, min(120, rows))
        with self._lock:
            fd = self._master_fd
            if fd is None or self.status != "running":
                return
            try:
                fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", r, c, 0, 0))
            except OSError:
                pass

    def finish(self, exit_code: int) -> None:
        with self._lock:
            if self._master_fd is not None:
                try:
                    os.close(self._master_fd)
                except OSError:
                    pass
                self._master_fd = None
            self.exit_code = exit_code
            self.status = "exited"
            self.finished_at = datetime.now(timezone.utc).isoformat()
            payload = self.summary()
            subs = list(self._subscribers)
            self._subscribers.clear()
        self._finish_subscribers(("exit", payload), subs)

    def close(self) -> None:
        with self._lock:
            running = self.status == "running"
            pid = self._proc.pid
            fd = self._master_fd
        if running:
            try:
                os.killpg(pid, signal.SIGHUP)
            except OSError:
                try:
                    self._proc.terminate()
                except OSError:
                    pass
        if fd is not None:
            with self._lock:
                if self._master_fd == fd:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    self._master_fd = None


class NixBerryRunner:
    """Executes local nixberry CLI commands and tracks jobs and PTY sessions."""

    def __init__(self, recipe: Path, cli_bin: list[str], *, dist_dir: Path, token: str):
        self.recipe = recipe.resolve()
        self.cli_bin = cli_bin
        self.dist_dir = dist_dir.resolve()
        self.token = token
        self._jobs: dict[str, Job] = {}
        self._job_order: list[str] = []
        self._counter = 0
        self._terminals: dict[str, TerminalSession] = {}
        self._terminal_order: list[str] = []
        self._terminal_output = threading.Condition()
        self._terminal_counter = 0
        self._lock = threading.RLock()

    def env(self, lang: str) -> dict[str, str]:
        env = dict(os.environ)
        env["NIXBERRY_RECIPE"] = str(self.recipe)
        env["NIXBERRY_LANG"] = sanitize_lang(lang)
        env["NO_COLOR"] = "1"
        return env

    def run_sync(self, cli_args: list[str], *, lang: str = "en", timeout: int = 120) -> tuple[int, str, str, object]:
        proc = subprocess.run(
            [*self.cli_bin, *cli_args],
            cwd=str(self.recipe),
            env=self.env(lang),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        parsed = None
        if proc.stdout.strip():
            try:
                parsed = strict_json_loads(proc.stdout)
            except (json.JSONDecodeError, ValueError):
                parsed = None
        return proc.returncode, proc.stdout, proc.stderr, parsed

    def start_job(
        self,
        action: str,
        target: str | None,
        cli_args: list[str],
        *,
        lang: str = "en",
        apply_cmd: str | None = None,
        output_path: str | None = None,
    ) -> Job:
        display_cmd = "nixberry " + " ".join(shlex.quote(a) for a in cli_args)
        with self._lock:
            self._counter += 1
            job_id = f"job-{self._counter}"
            job = Job(
                job_id,
                action,
                target,
                cli_args,
                display_cmd,
                expect_json=action not in STREAM_ONLY_ACTIONS,
                apply_cmd=apply_cmd,
                output_path=output_path,
            )
            self._jobs[job_id] = job
            self._job_order.insert(0, job_id)
            if len(self._job_order) > 100:
                stale = self._job_order.pop()
                self._jobs.pop(stale, None)

        def worker() -> None:
            try:
                with subprocess.Popen(
                    [*self.cli_bin, *cli_args],
                    cwd=str(self.recipe),
                    env=self.env(lang),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                ) as proc:
                    stdout_chunks: list[str] = []

                    def read_stdout() -> None:
                        assert proc.stdout is not None
                        stdout_chunks.append(proc.stdout.read())

                    out_thread = threading.Thread(target=read_stdout, daemon=True)
                    out_thread.start()

                    assert proc.stderr is not None
                    for raw_line in proc.stderr:
                        job.append_stderr(raw_line.rstrip("\r\n"))

                    proc.wait()
                    out_thread.join()
                    job.finish(proc.returncode, "".join(stdout_chunks))
            except OSError as exc:
                job.append_stderr(f"[nixberry-ui] Failed to start CLI: {exc}")
                job.finish(1, "", str(exc))
                return

        threading.Thread(target=worker, daemon=True).start()
        return job

    def consume_plan_job(self, plan_job_id: str, *, write_action: str, target: str, output_path: str | None = None) -> None:
        expected_plan = PLAN_ACTION_FOR_WRITE[write_action]
        with self._lock:
            job = self._jobs.get(plan_job_id)
            if job is None:
                raise ValueError(_("Referenced plan job was not found."))
            with job._lock:
                if job.action != expected_plan or job.target != target:
                    raise ValueError(_("Plan job does not match the requested target or operation."))
                if job.status != "ok":
                    raise ValueError(_("Plan job did not complete successfully."))
                if job.consumed:
                    raise ValueError(_("Plan job has already been consumed; run a fresh plan."))
                if write_action == "export-apply" and job.output_path != output_path:
                    raise ValueError(_("Export output path differs from the verified plan."))
                job.consumed = True

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[dict]:
        with self._lock:
            return [self._jobs[jid].summary() for jid in self._job_order if jid in self._jobs]

    def start_terminal(
        self,
        mode: str,
        target: str,
        cli_args: list[str],
        *,
        lang: str = "en",
        cols: int = 100,
        rows: int = 28,
    ) -> TerminalSession:
        display_cmd = "nixberry " + " ".join(shlex.quote(a) for a in cli_args)
        master_fd, slave_fd = pty.openpty()
        try:
            fcntl.ioctl(
                slave_fd,
                termios.TIOCSWINSZ,
                struct.pack("HHHH", max(5, min(120, rows)), max(20, min(400, cols)), 0, 0),
            )
        except OSError:
            pass
        env = self.env(lang)
        env.pop("NO_COLOR", None)
        env["TERM"] = "xterm-256color"
        try:
            proc = subprocess.Popen(
                [*self.cli_bin, *cli_args],
                cwd=str(self.recipe),
                env=env,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            os.close(master_fd)
            os.close(slave_fd)
            raise
        os.close(slave_fd)

        with self._lock:
            self._terminal_counter += 1
            session_id = f"term-{self._terminal_counter}"
            session = TerminalSession(session_id, mode, target, display_cmd, master_fd, proc)
            self._terminals[session_id] = session
            self._terminal_order.insert(0, session_id)
            if len(self._terminal_order) > 20:
                stale_id = self._terminal_order.pop()
                stale = self._terminals.pop(stale_id, None)
                if stale:
                    stale.close()

        def reader() -> None:
            try:
                while True:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    session.push_chunk(chunk)
                    with self._terminal_output:
                        self._terminal_output.notify_all()
            finally:
                exit_code = proc.wait()
                session.finish(exit_code)
                with self._terminal_output:
                    self._terminal_output.notify_all()

        threading.Thread(target=reader, daemon=True).start()
        return session

    def get_terminal(self, session_id: str) -> TerminalSession | None:
        with self._lock:
            return self._terminals.get(session_id)

    def terminal_output(self, cursors: dict) -> dict:
        if len(cursors) > 20 or any(
            not re.fullmatch(r"term-\d+", key) or type(value) is not int or value < 0
            for key, value in cursors.items()
        ):
            raise ValueError("Invalid terminal cursors.")

        def ready():
            updates = {}
            for key, cursor in cursors.items():
                session = self.get_terminal(key)
                if session is None:
                    updates[key] = {"missing": True}
                elif (update := session.output_since(cursor)) is not None:
                    updates[key] = update
            return updates

        if not cursors:
            return {}
        with self._terminal_output:
            return self._terminal_output.wait_for(ready, timeout=10) or {}

    def list_terminals(self) -> list[dict]:
        with self._lock:
            return [self._terminals[tid].summary() for tid in self._terminal_order if tid in self._terminals]

    def close_all_terminals(self) -> None:
        with self._lock:
            sessions = list(self._terminals.values())
        for session in sessions:
            session.close()
