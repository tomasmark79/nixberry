#!/usr/bin/env python3
"""Local on-demand Mission Control BFF for NixBerry (Phase 1: read-only)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

TARGET_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")

# Phase 1 strictly allows read-only and plan/dry-run CLI commands.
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
    "backups": ["backups", "{target}", "--json"],
    "snapshots": ["snapshots", "{target}", "--json"],
    "backup-check": ["backup-check", "{target}", "--json"],
}

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def valid_target_name(name: str) -> bool:
    return bool(TARGET_NAME_RE.fullmatch(name))


def sanitize_lang(value: str | None) -> str:
    return value if value in ("en", "cs") else "en"


class Job:
    def __init__(self, job_id: str, action: str, target: str | None, args: list[str], display_cmd: str):
        self.id = job_id
        self.action = action
        self.target = target
        self.args = args
        self.cmd = display_cmd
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
        if stdout_text.strip():
            try:
                parsed = json.loads(stdout_text)
            except json.JSONDecodeError:
                parsed = None
        with self._lock:
            self.exit_code = exit_code
            self.stdout_text = stdout_text
            self.result = parsed
            self.error = error
            self.status = "ok" if exit_code == 0 and error is None else "error"
            self.finished_at = datetime.now(timezone.utc).isoformat()
            payload = self.detail()
            subs = list(self._subscribers)
            self._subscribers.clear()
        for q in subs:
            q.put(("done", payload))
            q.put(None)


class NixBerryRunner:
    """Executes local nixberry CLI commands and tracks read-only jobs."""

    def __init__(self, recipe: Path, cli_bin: list[str], *, dist_dir: Path, token: str):
        self.recipe = recipe.resolve()
        self.cli_bin = cli_bin
        self.dist_dir = dist_dir.resolve()
        self.token = token
        self._jobs: dict[str, Job] = {}
        self._job_order: list[str] = []
        self._counter = 0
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
                parsed = json.loads(proc.stdout)
            except json.JSONDecodeError:
                parsed = None
        return proc.returncode, proc.stdout, proc.stderr, parsed

    def start_job(self, action: str, target: str | None, cli_args: list[str], *, lang: str = "en") -> Job:
        display_cmd = "nixberry " + " ".join(shlex.quote(a) for a in cli_args)
        with self._lock:
            self._counter += 1
            job_id = f"job-{self._counter}"
            job = Job(job_id, action, target, cli_args, display_cmd)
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

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[dict]:
        with self._lock:
            return [self._jobs[jid].summary() for jid in self._job_order if jid in self._jobs]


def make_handler(runner: NixBerryRunner):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            # Keep terminal output quiet unless debugging.
            if os.environ.get("NIXBERRY_UI_DEBUG"):
                super().log_message(format, *args)

        def _valid_host(self) -> bool:
            host = (self.headers.get("Host") or "").split(":", 1)[0].strip().lower()
            return host in ALLOWED_HOSTS

        def _extract_token(self, parsed_url) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:].strip()
            cookie_header = self.headers.get("Cookie", "")
            if cookie_header:
                jar = cookies.SimpleCookie()
                try:
                    jar.load(cookie_header)
                    if "nixberry_ui_token" in jar:
                        return jar["nixberry_ui_token"].value
                except cookies.CookieError:
                    pass
            qs = parse_qs(parsed_url.query)
            if "token" in qs and qs["token"]:
                return qs["token"][0]
            return None

        def _authorized(self, parsed_url) -> bool:
            provided = self._extract_token(parsed_url)
            return bool(provided and secrets.compare_digest(provided, runner.token))

        def _send_json(self, status: int, payload: object) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, status: int, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            candidate = (runner.dist_dir / clean).resolve()
            if not str(candidate).startswith(str(runner.dist_dir)) or not candidate.is_file():
                candidate = runner.dist_dir / "index.html"
            if not candidate.is_file():
                self._send_text(503, "NixBerry UI static bundle not built yet (missing dist/index.html).")
                return
            mime, _ = mimetypes.guess_type(str(candidate))
            body = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", (mime or "application/octet-stream") + ("; charset=utf-8" if (mime or "").startswith("text/") or mime == "application/javascript" else ""))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache" if candidate.name == "index.html" else "public, max-age=3600")
            self.end_headers()
            self.wfile.write(body)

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

            # First visit with ?token=... sets HttpOnly cookie and strips token from URL.
            if not parsed.path.startswith("/api/") and "token" in qs:
                provided = qs["token"][0]
                if secrets.compare_digest(provided, runner.token):
                    self.send_response(302)
                    self.send_header("Set-Cookie", f"nixberry_ui_token={runner.token}; HttpOnly; SameSite=Strict; Path=/")
                    self.send_header("Location", parsed.path or "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._send_text(401, "Invalid session token.")
                return

            if not self._authorized(parsed):
                self._send_text(401, "Unauthorized. Open the tokenized URL printed by nixberry-ui.")
                return

            if not parsed.path.startswith("/api/"):
                self._serve_static(parsed.path)
                return

            lang = self._lang(parsed)

            if parsed.path == "/api/meta":
                version_file = runner.recipe / "VERSION"
                version = version_file.read_text().strip() if version_file.is_file() else "development"
                self._send_json(200, {
                    "recipe": str(runner.recipe),
                    "version": version,
                    "phase": 1,
                    "readOnly": True,
                    "actions": sorted(READ_ONLY_ACTIONS.keys()),
                })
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

            m_events = re.fullmatch(r"/api/jobs/(job-\d+)/events", parsed.path)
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

        def do_POST(self) -> None:
            if not self._valid_host():
                self._send_text(403, "Forbidden host.")
                return
            parsed = urlparse(self.path)
            if not self._authorized(parsed):
                self._send_text(401, "Unauthorized.")
                return
            lang = self._lang(parsed)

            if parsed.path == "/api/fleet/status":
                job = runner.start_job("status", None, ["status", "--json"], lang=lang)
                self._send_json(202, job.summary())
                return

            m_run = re.fullmatch(r"/api/targets/([^/]+)/run/([a-z-]+)", parsed.path)
            if m_run:
                name, action = m_run.group(1), m_run.group(2)
                if not valid_target_name(name):
                    self._send_json(400, {"error": "Invalid target name."})
                    return
                template = READ_ONLY_ACTIONS.get(action)
                if template is None:
                    self._send_json(403, {"error": f"Action '{action}' is not allowed in read-only Phase 1."})
                    return
                cli_args = [part.format(target=name) for part in template]
                job = runner.start_job(action, name, cli_args, lang=lang)
                self._send_json(202, job.summary())
                return

            self._send_json(404, {"error": "Not found."})

        def _stream_job_sse(self, job: Job) -> None:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            def write_event(event_type: str, payload: dict) -> bool:
                chunk = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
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
    return ["nixberry"]


def create_server(
    recipe: Path,
    *,
    cli_bin: list[str],
    dist_dir: Path,
    port: int = 0,
    token: str | None = None,
) -> tuple[ThreadingHTTPServer, NixBerryRunner]:
    runner = NixBerryRunner(recipe, cli_bin, dist_dir=dist_dir, token=token or secrets.token_urlsafe(24))
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(runner))
    return server, runner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the local read-only NixBerry Mission Control UI.")
    parser.add_argument("--recipe", default=os.environ.get("NIXBERRY_RECIPE") or os.getcwd(),
                        help="Path to the NixBerry recipe directory (defaults to NIXBERRY_RECIPE or cwd)")
    parser.add_argument("--port", type=int, default=0,
                        help="Loopback TCP port on 127.0.0.1 (0 picks a free port)")
    parser.add_argument("--dist", default=os.environ.get("NIXBERRY_UI_DIST") or str(Path(__file__).resolve().parent / "web" / "dist"),
                        help="Directory containing the built static SPA bundle")
    parser.add_argument("--cli", default=os.environ.get("NIXBERRY_UI_CLI"),
                        help="Override nixberry CLI command")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    args = parser.parse_args(argv)

    recipe = Path(args.recipe).resolve()
    if not (recipe / "flake.nix").is_file():
        print(f"[nixberry-ui] Not a NixBerry recipe directory (missing flake.nix): {recipe}", file=sys.stderr)
        return 1

    server, runner = create_server(
        recipe,
        cli_bin=resolve_cli(recipe, args.cli),
        dist_dir=Path(args.dist),
        port=args.port,
    )
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?token={runner.token}"
    print(f"[nixberry-ui] Recipe: {recipe}", file=sys.stderr)
    print(f"[nixberry-ui] Listening on 127.0.0.1:{actual_port} (read-only Phase 1)", file=sys.stderr)
    print(f"[nixberry-ui] Open: {url}", file=sys.stderr, flush=True)
    if not args.no_open:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[nixberry-ui] Shutting down.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
