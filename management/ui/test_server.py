"""Unit tests for the local NixBerry UI BFF server."""

import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as ui_server


FAKE_CLI = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
lang = os.environ.get("NIXBERRY_LANG", "en")
print(f"[fake] lang={lang} args={' '.join(args)}", file=sys.stderr, flush=True)
if args == ["list", "--json"]:
    print(json.dumps({"broucek": {"backend": "rpi", "configuration": "default", "capabilities": {"system": True, "hypervisor": False}}}))
elif args == ["status", "--json"]:
    print(json.dumps({"broucek": {"state": "running", "addresses": ["192.168.50.10"]}}))
elif args == ["show", "broucek", "--json"]:
    print(json.dumps({"backend": "rpi", "host": "broucek", "configuration": "default", "spec": {"hostName": "broucek"}}))
elif args == ["show", "vm-plain", "--json"]:
    print(json.dumps({"backend": "libvirt", "host": "local", "offline": False, "security": {"mode": "none"}, "spec": {"name": "vm-plain"}}))
elif args == ["show", "vm-luks", "--json"]:
    print(json.dumps({"backend": "libvirt", "host": "local", "offline": False, "security": {"mode": "luks"}, "spec": {"name": "vm-luks"}}))
elif args == ["doctor", "broucek", "--json"]:
    print("[fake] checking storage", file=sys.stderr, flush=True)
    print(json.dumps({"broucek": {"checks": [{"name": "identity", "level": "ok", "message": "ok"}]}}))
elif args == ["verify", "broucek", "--json"]:
    print("not valid json")
elif args == ["probe", "broucek", "--json"]:
    print('{"value": NaN}')
elif args[:1] == ["ssh"]:
    print("PTY_READY", flush=True)
    line = sys.stdin.readline().strip()
    print(f"ECHO:{line}", flush=True)
else:
    print(json.dumps({"args": args, "lang": lang}))
"""


class ServerChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / "flake.nix").write_text("{}\n")
        (root / "VERSION").write_text("0.1.0-test\n")
        cli = root / "fake-cli"
        cli.write_text(FAKE_CLI)
        cli.chmod(0o755)
        dist = root / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<!doctype html><title>NixBerry UI</title>")
        sibling = root / "dist-secret"
        sibling.mkdir()
        (sibling / "leak.txt").write_text("SECRET")
        self.token = "test-secret-token"
        self.httpd, self.runner = ui_server.create_server(
            root, cli_bin=[sys.executable, str(cli)], dist_dir=dist, port=0, token=self.token
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)

    def _req(self, path, *, method="GET", token=None, host=None, body=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if host is not None:
            headers["Host"] = host
        data = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            else:
                data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=headers)
        return urlopen(req, timeout=5)

    def test_shared_terminal_output_with_eight_open_sessions(self):
        import base64

        self.addCleanup(self.runner.close_all_terminals)
        sessions = [self.runner.start_terminal("ssh", "demo", ["ssh", "demo"]) for _ in range(8)]
        cursors = {session.id: 0 for session in sessions}
        active = sessions[-1].id
        with self._req(f"/api/terminals/{active}/input", method="POST",
                       token=self.token, body={"data": "still-responsive\n"}) as response:
            self.assertEqual(response.status, 204)
        received = bytearray()
        while True:
            with self._req("/api/terminals/output", method="POST", token=self.token, body=cursors) as response:
                updates = json.load(response)
            self.assertTrue(updates)
            for key, update in updates.items():
                self.assertEqual(update["cursor"] - cursors[key], len(update["chunks"]))
                cursors[key] = update["cursor"]
                if key == active:
                    for chunk in update["chunks"]:
                        received.extend(base64.b64decode(chunk))
            if updates.get(active, {}).get("exit"):
                break
        self.assertIn(b"ECHO:still-responsive", received)
        self.assertTrue(all(session.status == "running" for session in sessions[:-1]))

    def test_requires_valid_token_and_loopback_host(self):
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        with self.assertRaises(HTTPError) as ctx:
            self._req(f"/api/targets?token={self.token}")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets", token=self.token, host="evil.example")
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

    def test_static_files_do_not_set_cookies_or_escape_dist_prefix(self):
        with self._req(f"/?token={self.token}") as resp:
            self.assertIsNone(resp.headers.get("Set-Cookie"))
            self.assertIn("NixBerry UI", resp.read().decode("utf-8"))
        with self._req("/../dist-secret/leak.txt") as resp:
            body = resp.read().decode("utf-8")
            self.assertNotIn("SECRET", body)
            self.assertIn("NixBerry UI", body)

    def test_targets_status_and_show_return_json(self):
        with self._req("/api/targets", token=self.token) as resp:
            data = json.loads(resp.read())
        self.assertIn("broucek", data["targets"])
        self.assertEqual(data["cliCommand"], "nixberry list --json")

        with self._req("/api/status", token=self.token) as resp:
            status = json.loads(resp.read())
        self.assertEqual(status["status"]["broucek"]["state"], "running")

        with self._req("/api/targets/broucek", token=self.token) as resp:
            detail = json.loads(resp.read())
        self.assertEqual(detail["target"]["backend"], "rpi")

    def test_rejects_unconfirmed_write_actions_and_invalid_target_names(self):
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets/broucek/run/reset", method="POST", token=self.token)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()
        for action in ("update-apply", "backup-apply", "snapshot-apply", "reset-apply", "export-apply"):
            with self.assertRaises(HTTPError) as ctx:
                self._req(f"/api/targets/broucek/run/{action}", method="POST", token=self.token, body={})
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()
        # reset-apply additionally requires exact confirmTarget
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets/broucek/run/reset-apply", method="POST", token=self.token, body={"confirm": True, "confirmTarget": "wrong"})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets/bad;name/run/doctor", method="POST", token=self.token)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

    def _run_plan(self, target, plan_action, body=None):
        with self._req(f"/api/targets/{target}/run/{plan_action}", method="POST", token=self.token, body=body or {}) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            resp.read()
        return job

    def test_confirmed_write_actions_and_export_forward_exact_cli_args(self):
        update_plan = self._run_plan("broucek", "update-plan")
        with self._req(
            "/api/targets/broucek/run/update-apply",
            method="POST",
            token=self.token,
            body={"confirm": True, "planJobId": update_plan["id"]},
        ) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        self.assertEqual(job["cmd"], "nixberry update broucek --apply --json")

        # Reusing an already consumed planJobId must be rejected.
        with self.assertRaises(HTTPError) as ctx:
            self._req(
                "/api/targets/broucek/run/update-apply",
                method="POST",
                token=self.token,
                body={"confirm": True, "planJobId": update_plan["id"]},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        reset_plan = self._run_plan("broucek", "reset-plan")
        with self._req(
            "/api/targets/broucek/run/reset-apply",
            method="POST",
            token=self.token,
            body={"confirm": True, "confirmTarget": "broucek", "planJobId": reset_plan["id"]},
        ) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        self.assertEqual(job["cmd"], "nixberry reset broucek --apply --json")

        export_plan = self._run_plan("broucek", "export-plan", {"output": "/tmp/out bundle"})
        self.assertEqual(export_plan["cmd"], "nixberry export broucek --dry-run --output '/tmp/out bundle' --json")
        self.assertEqual(export_plan["applyCmd"], "nixberry export broucek --output '/tmp/out bundle' --json")

        # reproduce-apply rejects RPi and LUKS targets on the server, allows managed unencrypted VM.
        for rejected in ("broucek", "vm-luks"):
            plan_job = self._run_plan(rejected, "plan")
            with self.assertRaises(HTTPError) as ctx:
                self._req(
                    f"/api/targets/{rejected}/run/reproduce-apply",
                    method="POST",
                    token=self.token,
                    body={"confirm": True, "planJobId": plan_job["id"]},
                )
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()

        vm_plan = self._run_plan("vm-plain", "plan")
        with self._req(
            "/api/targets/vm-plain/run/reproduce-apply",
            method="POST",
            token=self.token,
            body={"confirm": True, "planJobId": vm_plan["id"]},
        ) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        self.assertEqual(job["cmd"], "nixberry reproduce vm-plain --apply")
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        self.assertIn('"status": "ok"', stream)

    def test_scaffold_options_and_vm_preview_and_write_require_confirmation(self):
        root = Path(self.temp.name)
        (root / "configurations").mkdir()
        (root / "configurations" / "default.nix").write_text("{}\n")
        (root / "configurations" / "router.nix").write_text("{}\n")
        (root / "hosts.nix").write_text(
            '{\n'
            '  pve-home = { backend = "proxmox"; connection = {}; };\n'
            '  local-lv = { backend = "libvirt"; connection = { uri = "qemu:///system"; }; };\n'
            '  remote-lv = { backend = "libvirt"; connection = { uri = "qemu+ssh://remote/system"; }; };\n'
            '}\n'
        )
        with self._req("/api/scaffold/options", token=self.token) as resp:
            opts = json.loads(resp.read())
        self.assertEqual(opts["configurations"], ["default", "router"])
        self.assertEqual(opts["hostsByBackend"]["proxmox"], ["pve-home"])
        self.assertEqual(opts["hostsByBackend"]["libvirt"], ["local-lv"])

        with self._req(
            "/api/scaffold/vm",
            method="POST",
            token=self.token,
            body={"name": "vm-demo-web", "backend": "proxmox", "host": "pve-home", "configuration": "router", "filesystem": "btrfs", "dryRun": True},
        ) as resp:
            self.assertEqual(resp.status, 200)
            preview = json.loads(resp.read())
        self.assertIn("new-proxmox-vm vm-demo-web", preview["cliCommand"])
        self.assertIn("--dry-run --json", preview["cliCommand"])

        with self.assertRaises(HTTPError) as ctx:
            self._req(
                "/api/scaffold/vm",
                method="POST",
                token=self.token,
                body={"name": "vm-demo-web", "backend": "proxmox", "offline": True, "dryRun": False},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        with self._req(
            "/api/scaffold/vm",
            method="POST",
            token=self.token,
            body={"name": "vm-demo-web", "backend": "proxmox", "offline": True, "dryRun": False, "confirm": True},
        ) as resp:
            self.assertEqual(resp.status, 201)
            created = json.loads(resp.read())
        self.assertNotIn("--dry-run", created["cliCommand"])

    def test_job_streams_stderr_and_done_json_over_sse(self):
        with self._req("/api/targets/broucek/run/doctor?lang=cs", method="POST", token=self.token) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        with self.assertRaises(HTTPError) as ctx:
            self._req(f"/api/jobs/{job['id']}/events?token={self.token}")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        self.assertIn("event: stderr", stream)
        self.assertIn("lang=cs", stream)
        self.assertIn("event: done", stream)
        self.assertIn('"identity"', stream)

    def test_invalid_or_nan_json_with_zero_exit_marks_job_as_error(self):
        for action in ("verify", "probe"):
            with self._req(f"/api/targets/broucek/run/{action}", method="POST", token=self.token) as resp:
                job = json.loads(resp.read())
            with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
                stream = resp.read().decode("utf-8")
            self.assertIn('"status": "error"', stream)
            self.assertIn("Invalid JSON output", stream)

    def test_symlinked_index_outside_dist_is_rejected(self):
        outside = Path(self.temp.name) / "outside.html"
        outside.write_text("SECRET_INDEX")
        index = Path(self.temp.name) / "dist" / "index.html"
        index.unlink()
        index.symlink_to(outside)
        with self.assertRaises(HTTPError) as ctx:
            self._req("/")
        self.assertEqual(ctx.exception.code, 503)
        ctx.exception.close()

    def test_backup_actions_forward_backup_access_and_max_age(self):
        with self._req(
            "/api/targets/broucek/run/backups",
            method="POST",
            token=self.token,
            body={"backupAccess": "/private/access.json"},
        ) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        self.assertEqual(job["cmd"], "nixberry backups broucek --backup-access /private/access.json --json")
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        self.assertIn('"args": ["backups", "broucek", "--backup-access", "/private/access.json", "--json"]', stream)

        with self._req(
            "/api/targets/broucek/run/backup-check",
            method="POST",
            token=self.token,
            body={"backupAccess": "/private/access.json", "maxAgeSeconds": 129600},
        ) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        self.assertEqual(
            job["cmd"],
            "nixberry backup-check broucek --backup-access /private/access.json --max-age-seconds 129600 --json",
        )
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        self.assertIn(
            '"args": ["backup-check", "broucek", "--backup-access", "/private/access.json", "--max-age-seconds", "129600", "--json"]',
            stream,
        )

    def test_rejects_invalid_backup_access_parameters(self):
        invalid_cases = [
            ("/api/targets/broucek/run/backup-check", {"backupAccess": "/private/access.json"}),
            ("/api/targets/broucek/run/backup-check", {"maxAgeSeconds": 3600}),
            ("/api/targets/broucek/run/backup-check", {"backupAccess": "/private/access.json", "maxAgeSeconds": 0}),
            ("/api/targets/broucek/run/backups", {"backupAccess": "-flag"}),
            ("/api/targets/broucek/run/backups", {"backupAccess": "/private/access.json", "maxAgeSeconds": 3600}),
            ("/api/targets/broucek/run/doctor", {"backupAccess": "/private/access.json"}),
            ("/api/targets/broucek/run/backups", {"unknown": "x"}),
            ("/api/targets/broucek/run/backups", b"{bad json"),
        ]
        for path, payload in invalid_cases:
            with self.assertRaises(HTTPError) as ctx:
                self._req(path, method="POST", token=self.token, body=payload)
            self.assertEqual(ctx.exception.code, 400, f"Expected 400 for {path} with {payload!r}")
            ctx.exception.close()

    def test_topology_and_pty_terminal_session_roundtrip(self):
        root = Path(self.temp.name)
        (root / "hosts.nix").write_text(
            '{\n  musicbox-hyperv = { backend = "hyperv"; connection = { sshHost = "192.168.79.126"; windowsComputerName = "MUSICBOX"; switchName = "Default Switch"; }; };\n}\n'
        )
        with self._req("/api/topology", token=self.token) as resp:
            topo = json.loads(resp.read())
        self.assertEqual(topo["hosts"]["musicbox-hyperv"]["backend"], "hyperv")
        self.assertEqual(topo["hosts"]["musicbox-hyperv"]["endpoint"], "192.168.79.126")

        with self._req(
            "/api/targets/broucek/terminal",
            method="POST",
            token=self.token,
            body={"mode": "ssh", "cols": 90, "rows": 24},
        ) as resp:
            self.assertEqual(resp.status, 201)
            session = json.loads(resp.read())
        self.assertEqual(session["cmd"], "nixberry ssh broucek")

        with self._req(
            f"/api/terminals/{session['id']}/resize",
            method="POST",
            token=self.token,
            body={"cols": 110, "rows": 30},
        ) as resp:
            self.assertEqual(resp.status, 204)

        with self._req(
            f"/api/terminals/{session['id']}/input",
            method="POST",
            token=self.token,
            body={"data": "hello-pty\n"},
        ) as resp:
            self.assertEqual(resp.status, 204)

        with self._req(f"/api/terminals/{session['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        import base64
        decoded = ""
        for line in stream.splitlines():
            if line.startswith("data: ") and '"b64"' in line:
                decoded += base64.b64decode(json.loads(line[6:])["b64"]).decode("utf-8", errors="replace")
        self.assertIn("PTY_READY", decoded)
        self.assertIn("ECHO:hello-pty", decoded)
        self.assertIn("event: exit", stream)

        self.assertEqual(ui_server.build_terminal_args("reproduce", "vm-demo-new"), ["reproduce", "vm-demo-new", "--apply"])
        self.assertEqual(
            ui_server.build_terminal_args(
                "reproduce",
                "broucek",
                {"address": "192.168.78.20", "eraseExisting": True},
            ),
            ["reproduce", "broucek", "--apply", "--address", "192.168.78.20", "--erase-existing"],
        )
        self.assertEqual(
            ui_server.build_terminal_args(
                "reproduce",
                "broucek",
                {"localDisk": "/dev/disk/by-id/usb-test-0:0"},
            ),
            ["reproduce", "broucek", "--apply", "--local-disk", "/dev/disk/by-id/usb-test-0:0"],
        )
        with self.assertRaises(ValueError):
            ui_server.build_terminal_args("reproduce", "broucek", {"localDisk": "/tmp/not-a-dev"})
        with self.assertRaises(ValueError):
            ui_server.build_terminal_args("ssh", "broucek", {"eraseExisting": True})
        self.assertEqual(
            ui_server.build_action_args(
                "plan",
                "broucek",
                {"address": "192.168.78.20", "localDisk": "/dev/disk/by-id/usb-test-0:0", "eraseExisting": True},
            ),
            ["plan", "broucek", "--address", "192.168.78.20", "--local-disk", "/dev/disk/by-id/usb-test-0:0", "--erase-existing", "--json"],
        )
        with self.assertRaises(ValueError):
            ui_server.build_action_args("verify", "broucek", {"eraseExisting": True})
        self.assertEqual(ui_server.build_terminal_args("install", "vm-demo-new"), ["install", "vm-demo-new", "--apply"])
        self.assertEqual(
            ui_server.build_terminal_args("unlock", "vm-demo-new", {"address": "192.168.1.50"}),
            ["unlock", "vm-demo-new", "--address", "192.168.1.50"],
        )

    def test_persistent_token_file(self):
        token_path = Path(self.temp.name) / "state" / "token"
        first = ui_server.load_or_create_token_file(token_path)
        self.assertGreaterEqual(len(first), 16)
        self.assertEqual(token_path.stat().st_mode & 0o777, 0o600)
        second = ui_server.load_or_create_token_file(token_path)
        self.assertEqual(first, second)

        bad_path = Path(self.temp.name) / "state" / "empty"
        bad_path.write_text("\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            ui_server.load_or_create_token_file(bad_path)

        link_path = Path(self.temp.name) / "state" / "link"
        link_path.symlink_to(token_path)
        with self.assertRaises(ValueError):
            ui_server.load_or_create_token_file(link_path)

    def test_resolve_cli_external_flake_without_launcher(self):
        ext = Path(self.temp.name) / "external recipe"
        ext.mkdir()
        (ext / "flake.nix").write_text("{}\n", encoding="utf-8")
        cmd = ui_server.resolve_cli(ext, None)
        self.assertEqual(cmd[:3], ["nix", "run", "--no-write-lock-file"])
        self.assertEqual(cmd[3], f"path:{ext.as_posix().replace(' ', '%20')}#nixberry")
        self.assertEqual(cmd[4], "--")
        self.assertEqual(ui_server.resolve_cli(ext, "custom-cli --flag"), ["custom-cli", "--flag"])

    def test_meta_version_prefers_env_and_falls_back_to_repo_version(self):
        import os
        from unittest.mock import patch

        empty_recipe = Path(self.temp.name) / "private-recipe"
        empty_recipe.mkdir()
        expected_repo_version = (Path(ui_server.__file__).resolve().parents[2] / "VERSION").read_text(encoding="utf-8").strip()

        with patch.dict(os.environ, {"NIXBERRY_VERSION": "9.8.7"}):
            self.assertEqual(ui_server.nixberry_version(empty_recipe), "9.8.7")
            with self._req("/api/meta", token=self.token) as resp:
                self.assertEqual(resp.status, 200)
                meta = json.loads(resp.read())
            self.assertEqual(meta["version"], "9.8.7")

        env_without_version = {k: v for k, v in os.environ.items() if k != "NIXBERRY_VERSION"}
        with patch.dict(os.environ, env_without_version, clear=True):
            resolved = ui_server.nixberry_version(empty_recipe)
            self.assertEqual(resolved, expected_repo_version)
            self.assertNotEqual(resolved, "development")


if __name__ == "__main__":
    unittest.main()
