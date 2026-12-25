#!/usr/bin/env python3
"""Local on-demand Mission Control BFF for NixBerry (Phase 3: Topology & Terminal)."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import pty
import queue
import re
import secrets
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
from urllib.parse import parse_qs, quote, urlparse
import webbrowser

_DEPLOYMENT_DIR = Path(__file__).resolve().parents[1] / "deployment"
if _DEPLOYMENT_DIR.is_dir() and str(_DEPLOYMENT_DIR) not in sys.path:
    sys.path.insert(0, str(_DEPLOYMENT_DIR))

from messages import _, ArgumentParser, error as report_error, info

TARGET_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")

# Read-only and dry-run/plan CLI commands (never mutate targets).
READ_ONLY_ACTIONS: dict[str, list[str]] = {
    "status": ["status", "{target}", "--json"],
    "show": ["show", "{target}", "--json"],
    "probe": ["probe", "{target}", "--json"],
    "doctor": ["doctor", "{target}", "--json"],
    "verify": ["verify", "{target}", "--json"],
    "cleanup": ["cleanup", "{target}", "--json"],
    "diff": ["diff", "{target}", "--json"],
    "diff-plan": ["diff", "{target}", "--dry-run", "--json"],
    "diffg": ["diffg", "{target}", "--json"],
    "update-plan": ["update", "{target}", "--json"],
    "plan": ["plan", "{target}", "--json"],
    "reset-plan": ["reset", "{target}", "--json"],
    "backup-plan": ["backup", "{target}", "--json"],
    "snapshot-plan": ["snapshot", "{target}", "--json"],
    "export-plan": ["export", "{target}", "--dry-run", "--json"],
    "prepare-image-plan": ["prepare-image", "{target}", "--dry-run", "--json"],
    "backups": ["backups", "{target}", "--json"],
    "snapshots": ["snapshots", "{target}", "--json"],
    "backup-check": ["backup-check", "{target}", "--json"],
}

# Mutating CLI commands require explicit confirmation (and confirmTarget for reset-apply).
WRITE_ACTIONS: dict[str, list[str]] = {
    "update-apply": ["update", "{target}", "--apply", "--json"],
    "backup-apply": ["backup", "{target}", "--apply", "--json"],
    "snapshot-apply": ["snapshot", "{target}", "--apply", "--json"],
    "reset-apply": ["reset", "{target}", "--apply", "--json"],
    "export-apply": ["export", "{target}", "--json"],
    "reproduce-apply": ["reproduce", "{target}", "--apply"],
}

# Actions whose CLI output is a live progress stream rather than a JSON payload.
STREAM_ONLY_ACTIONS = {"reproduce-apply"}

PLAN_ACTION_FOR_WRITE: dict[str, str] = {
    "update-apply": "update-plan",
    "backup-apply": "backup-plan",
    "snapshot-apply": "snapshot-plan",
    "reset-apply": "reset-plan",
    "export-apply": "export-plan",
    "reproduce-apply": "plan",
}

WRITE_ACTION_FOR_PLAN: dict[str, str] = {v: k for k, v in PLAN_ACTION_FOR_WRITE.items()}
TERMINAL_MODES = ("ssh", "unlock", "prepare-image", "reproduce", "install")

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
BACKUP_ACCESS_ACTIONS = {"backups", "backup-check"}
OUTPUT_ACTIONS = {"export-plan", "export-apply"}
SCAFFOLD_BACKENDS = ("libvirt", "hyperv", "proxmox", "virtualbox", "vmware")
MAX_BACKUP_AGE_SECONDS = 31536000


def valid_target_name(name: str) -> bool:
    return bool(TARGET_NAME_RE.fullmatch(name))


def sanitize_lang(value: str | None) -> str:
    return value if value in ("en", "cs") else "en"


def strict_json_loads(text: str) -> object:
    def reject_constant(token: str) -> None:
        raise ValueError(f"Non-standard JSON constant: {token}")

    return json.loads(text, parse_constant=reject_constant)


def valid_path_arg(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value == value.strip()
        and not any(ch in value for ch in ("\x00", "\n", "\r"))
        and not value.startswith("-")
    )


def evaluate_hosts(recipe: Path) -> dict[str, dict]:
    hosts_nix = recipe / "hosts.nix"
    if not hosts_nix.is_file():
        return {}
    try:
        evaluated = subprocess.run(
            [
                "nix", "eval", "--offline", "--impure", "--json",
                "--option", "allow-import-from-derivation", "false",
                "--file", str(hosts_nix),
            ],
            cwd=str(recipe),
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        if evaluated.returncode == 0 and evaluated.stdout.strip():
            hosts_data = strict_json_loads(evaluated.stdout)
            if isinstance(hosts_data, dict):
                return {k: v for k, v in hosts_data.items() if isinstance(v, dict)}
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        pass
    return {}


def topology_hosts(recipe: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for host_name, cfg in sorted(evaluate_hosts(recipe).items()):
        conn = cfg.get("connection") or {}
        if not isinstance(conn, dict):
            conn = {}
        transport = conn.get("transport") or ("local" if conn.get("uri") == "qemu:///system" else "ssh")
        result[host_name] = {
            "backend": cfg.get("backend", "unknown"),
            "transport": transport,
            "endpoint": conn.get("sshHost") or conn.get("uri") or conn.get("hostName") or "local",
            "hostName": conn.get("hostName") or conn.get("windowsComputerName") or host_name,
            "platform": conn.get("hostPlatform") or ("windows" if cfg.get("backend") == "hyperv" else "linux"),
            "network": conn.get("network") or conn.get("bridge") or conn.get("switchName") or "",
        }
    return result


def discover_scaffold_options(recipe: Path) -> dict:
    """List local configurations and declared hypervisor hosts without network access."""
    configurations: list[str] = []
    config_dir = recipe / "configurations"
    if config_dir.is_dir():
        for entry in sorted(config_dir.iterdir()):
            if entry.is_symlink() and not entry.is_dir():
                continue
            if entry.is_file() and entry.suffix == ".nix":
                candidate = entry.stem
            elif entry.is_dir() and (entry / "default.nix").is_file() and not (entry / "default.nix").is_symlink():
                candidate = entry.name
            else:
                continue
            if re.fullmatch(r"[a-z][a-z0-9-]*", candidate) and candidate not in configurations:
                configurations.append(candidate)

    hosts_by_backend: dict[str, list[str]] = {backend: [] for backend in SCAFFOLD_BACKENDS}
    for host_name, host_cfg in sorted(evaluate_hosts(recipe).items()):
        backend = host_cfg.get("backend")
        if backend not in hosts_by_backend:
            continue
        if backend == "libvirt" and (host_cfg.get("connection") or {}).get("uri") != "qemu:///system":
            continue
        hosts_by_backend[backend].append(host_name)

    return {
        "backends": list(SCAFFOLD_BACKENDS),
        "configurations": configurations or ["default"],
        "hostsByBackend": hosts_by_backend,
    }


def _parse_recovery_args(
    payload: dict,
    *,
    allow_address: bool,
    allow_disk: bool,
    address_err: str,
    disk_err: str,
    erase_err: str,
) -> list[str]:
    extra: list[str] = []
    address = payload.get("address")
    if address is not None and address != "":
        if not allow_address:
            raise ValueError(address_err)
        if not isinstance(address, str):
            raise ValueError(_("Invalid unlock address."))
        try:
            parsed_ip = str(ipaddress.ip_address(address.strip()))
        except ValueError:
            raise ValueError(_("Invalid unlock address.")) from None
        extra.extend(["--address", parsed_ip])
    local_disk = payload.get("localDisk")
    if local_disk is not None and local_disk != "":
        if not allow_disk:
            raise ValueError(disk_err)
        if not valid_path_arg(local_disk) or not local_disk.startswith("/dev/"):
            raise ValueError(_("Invalid local disk path."))
        extra.extend(["--local-disk", local_disk])
    erase_existing = payload.get("eraseExisting")
    if erase_existing is not None:
        if not allow_disk:
            raise ValueError(erase_err)
        if not isinstance(erase_existing, bool):
            raise ValueError(_("eraseExisting must be a boolean."))
        if erase_existing:
            extra.append("--erase-existing")
    return extra


def build_terminal_args(mode: str, target: str, body: dict | None = None) -> list[str]:
    payload = body or {}
    unknown = set(payload) - {"mode", "address", "localDisk", "eraseExisting", "cols", "rows"}
    if unknown:
        raise ValueError(_("Unsupported parameters: {params}.").format(params=", ".join(sorted(unknown))))
    if mode not in TERMINAL_MODES:
        raise ValueError(_("Unsupported terminal mode."))
    cli_args = [mode, target]
    if mode in ("reproduce", "install"):
        cli_args.append("--apply")
    cli_args.extend(
        _parse_recovery_args(
            payload,
            allow_address=mode in ("unlock", "reproduce"),
            allow_disk=mode == "reproduce",
            address_err=_("Address is only supported for unlock and reproduce terminal sessions."),
            disk_err=_("Local disk is only supported for reproduce terminal sessions."),
            erase_err=_("eraseExisting is only supported for reproduce terminal sessions."),
        )
    )
    return cli_args


def build_scaffold_args(body: dict | None) -> tuple[list[str], bool]:
    payload = body or {}
    allowed = {"name", "backend", "host", "offline", "configuration", "method", "filesystem", "security", "dryRun", "confirm"}
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(_("Unsupported parameters: {params}.").format(params=", ".join(sorted(unknown))))
    name = payload.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z](?:[a-z0-9-]{0,38}[a-z0-9])?", name):
        raise ValueError(_("Choose a new target name: 1–40 lowercase letters, digits and hyphens, starting with a letter."))
    backend = payload.get("backend")
    if backend not in SCAFFOLD_BACKENDS:
        raise ValueError(_("Unsupported backend for a new declaration."))
    offline = bool(payload.get("offline", False))
    host = payload.get("host")
    if offline and host:
        raise ValueError(_("Offline preparation cannot be combined with --host."))
    if host is not None and host != "":
        if not isinstance(host, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", host):
            raise ValueError(_("Invalid host name."))
    configuration = payload.get("configuration") or "default"
    if not isinstance(configuration, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", configuration):
        raise ValueError(_("Invalid configuration name."))
    method = payload.get("method") or "image"
    if method not in ("image", "iso"):
        raise ValueError(_("Deployment method must be iso or image."))
    filesystem = payload.get("filesystem") or "ext4"
    if filesystem not in ("ext4", "btrfs"):
        raise ValueError(_("Root filesystem must be ext4 or btrfs."))
    security = payload.get("security") or "none"
    if security not in ("none", "luks"):
        raise ValueError(_("Security mode must be none or luks."))
    dry_run = bool(payload.get("dryRun", True))
    if not dry_run and payload.get("confirm") is not True:
        raise ValueError(_("Creating a declaration requires explicit confirmation."))

    cli_args = [f"new-{backend}-vm", name]
    if offline:
        cli_args.append("--offline")
    elif host:
        cli_args.extend(["--host", host])
    cli_args.extend(["--configuration", configuration, "--method", method, "--filesystem", filesystem, "--security", security])
    if dry_run:
        cli_args.append("--dry-run")
    cli_args.append("--json")
    return cli_args, dry_run


def build_action_args(action: str, target: str, body: dict | None = None) -> list[str]:
    payload = body or {}
    unknown = set(payload) - {
        "backupAccess",
        "maxAgeSeconds",
        "output",
        "address",
        "localDisk",
        "eraseExisting",
        "confirm",
        "confirmTarget",
        "planJobId",
    }
    if unknown:
        raise ValueError(_("Unsupported parameters: {params}.").format(params=", ".join(sorted(unknown))))
    is_write = action in WRITE_ACTIONS
    if is_write:
        if payload.get("confirm") is not True:
            raise ValueError(_("Write operations require explicit confirmation."))
        if not isinstance(payload.get("planJobId"), str) or not payload["planJobId"]:
            raise ValueError(_("Write operations require a verified planJobId."))
        if action == "reset-apply" and payload.get("confirmTarget") != target:
            raise ValueError(_("Reset requires confirming the exact target name."))
        template = WRITE_ACTIONS[action]
    else:
        template = READ_ONLY_ACTIONS[action]

    cli_args = [part.format(target=target) for part in template]
    backup_access = payload.get("backupAccess")
    max_age = payload.get("maxAgeSeconds")
    output = payload.get("output")
    extra_args: list[str] = []

    if action in OUTPUT_ACTIONS:
        if not valid_path_arg(output):
            raise ValueError(_("Export requires a valid output directory path."))
        extra_args.extend(["--output", output])
    elif output is not None:
        raise ValueError(_("This action does not accept an output path."))

    if backup_access is not None and backup_access != "":
        if action not in BACKUP_ACCESS_ACTIONS:
            raise ValueError(_("This action does not accept backupAccess."))
        if not valid_path_arg(backup_access):
            raise ValueError(_("Invalid backupAccess path."))
        extra_args.extend(["--backup-access", backup_access])
        if action == "backup-check":
            if max_age is None:
                raise ValueError(_("Independent backup-check with backupAccess requires maxAgeSeconds."))
            if type(max_age) is not int or not 1 <= max_age <= MAX_BACKUP_AGE_SECONDS:
                raise ValueError(_("maxAgeSeconds must be an integer between 1 and 31536000."))
            extra_args.extend(["--max-age-seconds", str(max_age)])
        elif max_age is not None:
            raise ValueError(_("This action does not accept maxAgeSeconds."))
    elif max_age is not None:
        raise ValueError(_("maxAgeSeconds requires backupAccess for backup-check."))

    extra_args.extend(
        _parse_recovery_args(
            payload,
            allow_address=action == "plan",
            allow_disk=action == "plan",
            address_err=_("Address is only supported for plan actions."),
            disk_err=_("Local disk is only supported for plan actions."),
            erase_err=_("eraseExisting is only supported for plan actions."),
        )
    )

    if extra_args:
        if cli_args and cli_args[-1] == "--json":
            cli_args = [*cli_args[:-1], *extra_args, "--json"]
        else:
            cli_args.extend(extra_args)
    return cli_args


def format_apply_command(plan_action: str, target: str, body: dict | None = None) -> str | None:
    write_action = WRITE_ACTION_FOR_PLAN.get(plan_action)
    if not write_action:
        return None
    cli_args = [part.format(target=target) for part in WRITE_ACTIONS[write_action]]
    if write_action in OUTPUT_ACTIONS and body and valid_path_arg(body.get("output")):
        if cli_args and cli_args[-1] == "--json":
            cli_args = [*cli_args[:-1], "--output", body["output"], "--json"]
        else:
            cli_args.extend(["--output", body["output"]])
    return "nixberry " + " ".join(shlex.quote(a) for a in cli_args)


class Job:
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
        self.id = job_id
        self.action = action
        self.target = target
        self.args = args
        self.cmd = display_cmd
        self.expect_json = expect_json
        self.apply_cmd = apply_cmd
        self.output_path = output_path
        self.consumed = False
        self.status = "running"
        self.exit_code: int | None = None
        self.stderr_lines: list[str] = []
        self.stdout_text = ""
        self.result: object = None
        self.error: str | None = None
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: str | None = None
        self._lock = threading.RLock()
        self._subscribers: list[queue.Queue[tuple[str, dict] | None]] = []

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

    def subscribe(self) -> tuple[list[str], bool, queue.Queue[tuple[str, dict] | None]]:
        q: queue.Queue[tuple[str, dict] | None] = queue.Queue()
        with self._lock:
            history = list(self.stderr_lines)
            done = self.status != "running"
            if not done:
                self._subscribers.append(q)
        return history, done, q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict] | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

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
        for q in subs:
            q.put(("done", payload))
            q.put(None)


class TerminalSession:
    """Interactive PTY session for nixberry ssh, unlock, or prepare-image."""

    def __init__(self, session_id: str, mode: str, target: str, display_cmd: str, master_fd: int, proc: subprocess.Popen):
        self.id = session_id
        self.mode = mode
        self.target = target
        self.cmd = display_cmd
        self._master_fd: int | None = master_fd
        self._proc = proc
        self.status = "running"
        self.exit_code: int | None = None
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: str | None = None
        self._lock = threading.RLock()
        self._buffer: list[str] = []
        self._chunk_count = 0
        self._buffer_bytes = 0
        self._subscribers: list[queue.Queue[tuple[str, dict] | None]] = []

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

    def subscribe(self) -> tuple[list[str], bool, queue.Queue[tuple[str, dict] | None]]:
        q: queue.Queue[tuple[str, dict] | None] = queue.Queue()
        with self._lock:
            history = list(self._buffer)
            done = self.status != "running"
            if not done:
                self._subscribers.append(q)
        return history, done, q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict] | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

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
        for q in subs:
            q.put(("exit", payload))
            q.put(None)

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


def make_handler(runner: NixBerryRunner):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            if os.environ.get("NIXBERRY_UI_DEBUG"):
                super().log_message(format, *args)

        def _valid_host(self) -> bool:
            host = (self.headers.get("Host") or "").split(":", 1)[0].strip().lower()
            return host in ALLOWED_HOSTS

        def _extract_token(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:].strip()
            return None

        def _authorized(self) -> bool:
            provided = self._extract_token()
            return bool(provided and secrets.compare_digest(provided, runner.token))

        def _safe_write(self, body: bytes) -> None:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def _send_json(self, status: int, payload: object) -> None:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self._safe_write(body)

        def _send_text(self, status: int, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            candidate = (runner.dist_dir / clean).resolve()
            if not candidate.is_relative_to(runner.dist_dir) or not candidate.is_file():
                candidate = (runner.dist_dir / "index.html").resolve()
            if not candidate.is_relative_to(runner.dist_dir) or not candidate.is_file():
                self._send_text(503, "NixBerry UI static bundle not built yet (missing dist/index.html).")
                return
            mime, _ = mimetypes.guess_type(str(candidate))
            body = candidate.read_bytes()
            self.send_response(200)
            self.send_header(
                "Content-Type",
                (mime or "application/octet-stream")
                + ("; charset=utf-8" if (mime or "").startswith("text/") or mime == "application/javascript" else ""),
            )
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache" if candidate.name == "index.html" else "public, max-age=3600")
            self.end_headers()
            self._safe_write(body)

        def _lang(self, parsed_url) -> str:
            qs = parse_qs(parsed_url.query)
            header_lang = self.headers.get("X-NixBerry-Lang")
            return sanitize_lang((qs.get("lang") or [header_lang])[0])

        def do_GET(self) -> None:
            if not self._valid_host():
                self._send_text(403, "Forbidden host.")
                return
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            # Static SPA assets contain no inventory data; the browser reads the
            # origin-scoped token from ?token= into sessionStorage and sends it
            # via Authorization: Bearer on /api/* requests.
            if not parsed.path.startswith("/api/"):
                self._serve_static(parsed.path)
                return

            m_events = re.fullmatch(r"/api/jobs/(job-\d+)/events", parsed.path)
            if not self._authorized():
                self._send_text(401, "Unauthorized. Open the tokenized URL printed by nixberry-ui.")
                return

            lang = self._lang(parsed)

            if parsed.path == "/api/meta":
                version_file = runner.recipe / "VERSION"
                version = version_file.read_text().strip() if version_file.is_file() else "development"
                self._send_json(200, {
                    "recipe": str(runner.recipe),
                    "version": version,
                    "phase": 3,
                    "readOnly": False,
                    "actions": sorted(READ_ONLY_ACTIONS.keys()),
                    "writeActions": sorted(WRITE_ACTIONS.keys()),
                    "terminalModes": list(TERMINAL_MODES),
                })
                return

            if parsed.path == "/api/topology":
                self._send_json(200, {
                    "recipe": str(runner.recipe),
                    "hosts": topology_hosts(runner.recipe),
                })
                return

            if parsed.path == "/api/terminals":
                self._send_json(200, {"terminals": runner.list_terminals()})
                return

            m_term_events = re.fullmatch(r"/api/terminals/(term-\d+)/events", parsed.path)
            if m_term_events:
                session = runner.get_terminal(m_term_events.group(1))
                if session is None:
                    self._send_json(404, {"error": "Terminal session not found."})
                    return
                self._stream_terminal_sse(session)
                return

            if parsed.path == "/api/scaffold/options":
                self._send_json(200, discover_scaffold_options(runner.recipe))
                return

            if parsed.path == "/api/targets":
                code, stdout, stderr, data = runner.run_sync(["list", "--json"], lang=lang)
                if code != 0 or data is None:
                    self._send_json(500, {"error": stderr.strip() or "Failed to load targets.", "exitCode": code, "cliCommand": "nixberry list --json"})
                    return
                self._send_json(200, {"targets": data, "cliCommand": "nixberry list --json", "stderr": stderr})
                return

            if parsed.path == "/api/status":
                target = (qs.get("target") or [None])[0]
                args = ["status", "--json"]
                if target:
                    if not valid_target_name(target):
                        self._send_json(400, {"error": "Invalid target name."})
                        return
                    args = ["status", target, "--json"]
                code, stdout, stderr, data = runner.run_sync(args, lang=lang)
                if data is None:
                    self._send_json(500, {"error": stderr.strip() or "Status failed.", "exitCode": code, "cliCommand": "nixberry " + " ".join(args)})
                    return
                self._send_json(200, {"status": data, "exitCode": code, "cliCommand": "nixberry " + " ".join(args), "stderr": stderr})
                return

            if parsed.path == "/api/jobs":
                self._send_json(200, {"jobs": runner.list_jobs()})
                return

            if m_events:
                job = runner.get_job(m_events.group(1))
                if job is None:
                    self._send_json(404, {"error": "Job not found."})
                    return
                self._stream_job_sse(job)
                return

            m_job = re.fullmatch(r"/api/jobs/(job-\d+)", parsed.path)
            if m_job:
                job = runner.get_job(m_job.group(1))
                if job is None:
                    self._send_json(404, {"error": "Job not found."})
                    return
                self._send_json(200, job.detail())
                return

            m_target = re.fullmatch(r"/api/targets/([^/]+)", parsed.path)
            if m_target:
                name = m_target.group(1)
                if not valid_target_name(name):
                    self._send_json(400, {"error": "Invalid target name."})
                    return
                code, stdout, stderr, data = runner.run_sync(["show", name, "--json"], lang=lang)
                if code != 0 or data is None:
                    self._send_json(404 if code != 0 else 500, {"error": stderr.strip() or "Failed to load target.", "cliCommand": f"nixberry show {name} --json"})
                    return
                self._send_json(200, {"target": data, "cliCommand": f"nixberry show {name} --json", "stderr": stderr})
                return

            self._send_json(404, {"error": "Not found."})

        def _read_json_body(self, limit: int = 8192) -> dict:
            raw_len = self.headers.get("Content-Length")
            if not raw_len:
                return {}
            try:
                length = int(raw_len)
            except ValueError:
                raise ValueError("Invalid Content-Length.") from None
            if length < 0 or length > limit:
                raise ValueError("Request body is too large.")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = strict_json_loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                raise ValueError("Request body must be valid JSON.") from None
            if not isinstance(data, dict):
                raise ValueError("Request body must be a JSON object.")
            return data

        def do_POST(self) -> None:
            if not self._valid_host():
                self._send_text(403, "Forbidden host.")
                return
            parsed = urlparse(self.path)
            if not self._authorized():
                self._send_text(401, "Unauthorized.")
                return
            lang = self._lang(parsed)

            if parsed.path == "/api/terminals/output":
                try:
                    updates = runner.terminal_output(self._read_json_body())
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, updates)
                return

            if parsed.path == "/api/fleet/status":
                job = runner.start_job("status", None, ["status", "--json"], lang=lang)
                self._send_json(202, job.summary())
                return

            if parsed.path == "/api/scaffold/vm":
                try:
                    body = self._read_json_body()
                    cli_args, dry_run = build_scaffold_args(body)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                cli_cmd = "nixberry " + " ".join(shlex.quote(a) for a in cli_args)
                code, stdout, stderr, data = runner.run_sync(cli_args, lang=lang)
                if code != 0 or data is None:
                    self._send_json(400 if code != 0 else 500, {
                        "error": stderr.strip() or "Failed to generate VM declaration.",
                        "exitCode": code,
                        "cliCommand": cli_cmd,
                    })
                    return
                self._send_json(200 if dry_run else 201, {
                    "result": data,
                    "cliCommand": cli_cmd,
                    "stderr": stderr,
                })
                return

            m_run = re.fullmatch(r"/api/targets/([^/]+)/run/([a-z-]+)", parsed.path)
            if m_run:
                name, action = m_run.group(1), m_run.group(2)
                if not valid_target_name(name):
                    self._send_json(400, {"error": "Invalid target name."})
                    return
                if action not in READ_ONLY_ACTIONS and action not in WRITE_ACTIONS:
                    self._send_json(403, {"error": f"Action '{action}' is not allowed."})
                    return
                try:
                    body = self._read_json_body()
                    cli_args = build_action_args(action, name, body)
                    if action == "reproduce-apply":
                        code, _stdout, stderr, target_info = runner.run_sync(["show", name, "--json"], lang=lang)
                        if code != 0 or not isinstance(target_info, dict):
                            raise ValueError(stderr.strip() or _("Could not verify target before deployment."))
                        if target_info.get("backend") == "rpi" or target_info.get("offline"):
                            raise ValueError(_("Web deployment only supports managed VM targets."))
                        if (target_info.get("security") or {}).get("mode", "none") != "none":
                            raise ValueError(_("Encrypted targets require interactive terminal deployment."))
                    if action in WRITE_ACTIONS:
                        runner.consume_plan_job(
                            body["planJobId"],
                            write_action=action,
                            target=name,
                            output_path=body.get("output"),
                        )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                apply_cmd = format_apply_command(action, name, body)
                job = runner.start_job(
                    action,
                    name,
                    cli_args,
                    lang=lang,
                    apply_cmd=apply_cmd,
                    output_path=body.get("output") if action in OUTPUT_ACTIONS else None,
                )
                self._send_json(202, job.summary())
                return

            m_term_start = re.fullmatch(r"/api/targets/([^/]+)/terminal", parsed.path)
            if m_term_start:
                name = m_term_start.group(1)
                if not valid_target_name(name):
                    self._send_json(400, {"error": "Invalid target name."})
                    return
                try:
                    body = self._read_json_body()
                    mode = body.get("mode", "ssh")
                    cli_args = build_terminal_args(mode, name, body)
                    cols = int(body.get("cols", 100))
                    rows = int(body.get("rows", 28))
                except (ValueError, TypeError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                try:
                    session = runner.start_terminal(mode, name, cli_args, lang=lang, cols=cols, rows=rows)
                except OSError as exc:
                    self._send_json(500, {"error": str(exc)})
                    return
                self._send_json(201, session.summary())
                return

            m_term_in = re.fullmatch(r"/api/terminals/(term-\d+)/input", parsed.path)
            if m_term_in:
                session = runner.get_terminal(m_term_in.group(1))
                if session is None:
                    self._send_json(404, {"error": "Terminal session not found."})
                    return
                try:
                    body = self._read_json_body(limit=65536)
                    data = body.get("data")
                    if not isinstance(data, str):
                        raise ValueError("Input data must be a string.")
                    session.write_input(data)
                except (ValueError, OSError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            m_term_resize = re.fullmatch(r"/api/terminals/(term-\d+)/resize", parsed.path)
            if m_term_resize:
                session = runner.get_terminal(m_term_resize.group(1))
                if session is None:
                    self._send_json(404, {"error": "Terminal session not found."})
                    return
                try:
                    body = self._read_json_body()
                    session.resize(int(body.get("cols", 100)), int(body.get("rows", 28)))
                except (ValueError, TypeError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            self._send_json(404, {"error": "Not found."})

        def do_DELETE(self) -> None:
            if not self._valid_host():
                self._send_text(403, "Forbidden host.")
                return
            if not self._authorized():
                self._send_text(401, "Unauthorized.")
                return
            parsed = urlparse(self.path)
            m_term = re.fullmatch(r"/api/terminals/(term-\d+)", parsed.path)
            if m_term:
                session = runner.get_terminal(m_term.group(1))
                if session is None:
                    self._send_json(404, {"error": "Terminal session not found."})
                    return
                session.close()
                self._send_json(200, {"closed": True, "id": session.id})
                return
            self._send_json(404, {"error": "Not found."})

        def _stream_terminal_sse(self, session: TerminalSession) -> None:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            def write_event(event_type: str, payload: dict) -> bool:
                chunk = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False, allow_nan=False)}\n\n".encode("utf-8")
                try:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    return True
                except OSError:
                    return False

            history, done, q = session.subscribe()
            try:
                for b64_chunk in history:
                    if not write_event("data", {"b64": b64_chunk}):
                        return
                if done:
                    write_event("exit", session.summary())
                    return
                while True:
                    try:
                        item = q.get(timeout=15)
                    except queue.Empty:
                        try:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                        except OSError:
                            return
                        continue
                    if item is None:
                        return
                    ev_type, ev_payload = item
                    if not write_event(ev_type, ev_payload):
                        return
            finally:
                session.unsubscribe(q)

        def _stream_job_sse(self, job: Job) -> None:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            def write_event(event_type: str, payload: dict) -> bool:
                chunk = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False, allow_nan=False)}\n\n".encode("utf-8")
                try:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    return True
                except OSError:
                    return False

            history, done, q = job.subscribe()
            try:
                for line in history:
                    if not write_event("stderr", {"line": line}):
                        return
                if done:
                    write_event("done", job.detail())
                    return
                while True:
                    try:
                        item = q.get(timeout=15)
                    except queue.Empty:
                        try:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                        except OSError:
                            return
                        continue
                    if item is None:
                        return
                    ev_type, ev_payload = item
                    if not write_event(ev_type, ev_payload):
                        return
            finally:
                job.unsubscribe(q)

    return Handler


def resolve_cli(recipe: Path, explicit: str | None) -> list[str]:
    if explicit:
        return shlex.split(explicit)
    launcher = recipe / "nixberry"
    if launcher.is_file() and os.access(launcher, os.X_OK):
        return [str(launcher)]
    if (recipe / "flake.nix").is_file() and shutil.which("nix"):
        return [
            "nix",
            "run",
            "--no-write-lock-file",
            "path:" + quote(os.fspath(recipe), safe="/") + "#nixberry",
            "--",
        ]
    return ["nixberry"]


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def load_or_create_token_file(path: Path) -> str:
    if path.is_symlink():
        raise ValueError("Token file must not be a symlink.")
    if path.exists():
        if not path.is_file():
            raise ValueError("Token path must be a regular file.")
        token = path.read_text(encoding="utf-8").strip()
        if len(token) < 16 or any(ch.isspace() for ch in token):
            raise ValueError("Token file must contain a single token of at least 16 non-whitespace characters.")
        return token
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = secrets.token_urlsafe(24)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write((token + "\n").encode("utf-8"))
    return token


def create_server(
    recipe: Path,
    *,
    cli_bin: list[str],
    dist_dir: Path,
    port: int = 0,
    token: str | None = None,
) -> tuple[ThreadingHTTPServer, NixBerryRunner]:
    runner = NixBerryRunner(recipe, cli_bin, dist_dir=dist_dir, token=token or secrets.token_urlsafe(24))
    server = QuietThreadingHTTPServer(("127.0.0.1", port), make_handler(runner))
    return server, runner


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description=_("Start the local NixBerry Mission Control web UI."))
    parser.add_argument(
        "--version",
        action="version",
        version="nixberry " + os.environ.get("NIXBERRY_VERSION", "development"),
    )
    parser.add_argument(
        "--recipe",
        default=os.environ.get("NIXBERRY_RECIPE") or os.getcwd(),
        help=_("Path to the NixBerry recipe directory (defaults to NIXBERRY_RECIPE or cwd)"),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help=_("Loopback TCP port on 127.0.0.1 (0 picks a free port)"),
    )
    parser.add_argument(
        "--dist",
        default=os.environ.get("NIXBERRY_UI_DIST") or str(Path(__file__).resolve().parent / "web" / "dist"),
        help=_("Directory containing the built static SPA bundle"),
    )
    parser.add_argument(
        "--cli",
        default=os.environ.get("NIXBERRY_UI_CLI"),
        help=_("Override nixberry CLI command"),
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help=_("Do not open the browser automatically"),
    )
    parser.add_argument(
        "--token-file",
        default=os.environ.get("NIXBERRY_UI_TOKEN_FILE"),
        help=_("Read or create a persistent bearer token file (0600) instead of a per-session token"),
    )
    args = parser.parse_args(argv)

    recipe = Path(args.recipe).resolve()
    if not (recipe / "flake.nix").is_file():
        report_error(_("Not a NixBerry recipe directory (missing flake.nix): {recipe}"), recipe=recipe)
        return 1

    token: str | None = None
    if args.token_file:
        token_path = Path(args.token_file)
        try:
            token = load_or_create_token_file(token_path)
        except (OSError, ValueError) as exc:
            report_error(_("Failed to load token file {path}: {error}"), path=token_path, error=exc)
            return 1

    server, runner = create_server(
        recipe,
        cli_bin=resolve_cli(recipe, args.cli),
        dist_dir=Path(args.dist),
        port=args.port,
        token=token,
    )
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?token={runner.token}"
    info(_("Recipe: {recipe}"), recipe=recipe)
    info(_("Listening on 127.0.0.1:{port}"), port=actual_port)
    info(_("Open: {url}"), url=url)
    if not args.no_open:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        info(_("Shutting down."))
    finally:
        runner.close_all_terminals()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
