#!/usr/bin/env python3
"""Local on-demand Mission Control BFF for NixBerry (Phase 3: Topology & Terminal)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shlex
import shutil
import sys
import threading
from urllib.parse import parse_qs, quote, urlparse
import webbrowser

_UI_DIR = Path(__file__).resolve().parent
if str(_UI_DIR) not in sys.path:
    sys.path.insert(0, str(_UI_DIR))
_DEPLOYMENT_DIR = Path(__file__).resolve().parents[1] / "deployment"
if _DEPLOYMENT_DIR.is_dir() and str(_DEPLOYMENT_DIR) not in sys.path:
    sys.path.insert(0, str(_DEPLOYMENT_DIR))

from cli_builders import (
    ALLOWED_HOSTS,
    BACKUP_ACCESS_ACTIONS,
    MAX_BACKUP_AGE_SECONDS,
    OUTPUT_ACTIONS,
    PLAN_ACTION_FOR_WRITE,
    READ_ONLY_ACTIONS,
    SCAFFOLD_BACKENDS,
    STREAM_ONLY_ACTIONS,
    TARGET_NAME_RE,
    TERMINAL_MODES,
    WRITE_ACTION_FOR_PLAN,
    WRITE_ACTIONS,
    build_action_args,
    build_scaffold_args,
    build_terminal_args,
    discover_scaffold_options,
    evaluate_hosts,
    format_apply_command,
    sanitize_lang,
    strict_json_loads,
    topology_hosts,
    valid_path_arg,
    valid_target_name,
)
from messages import _, ArgumentParser, error as report_error, info
from sessions import Job, NixBerryRunner, TerminalSession


def nixberry_version(recipe: Path) -> str:
    env_version = os.environ.get("NIXBERRY_VERSION", "").strip()
    if env_version:
        return env_version
    for candidate in (recipe / "VERSION", Path(__file__).resolve().parents[2] / "VERSION"):
        if candidate.is_file():
            value = candidate.read_text(encoding="utf-8").strip()
            if value:
                return value
    return "development"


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
                self._send_json(200, {
                    "recipe": str(runner.recipe),
                    "version": nixberry_version(runner.recipe),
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
