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
elif args == ["doctor", "broucek", "--json"]:
    print("[fake] checking storage", file=sys.stderr, flush=True)
    print(json.dumps({"broucek": {"checks": [{"name": "identity", "level": "ok", "message": "ok"}]}}))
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
        self.token = "test-secret-token"
        self.httpd, self.runner = ui_server.create_server(
            root, cli_bin=[sys.executable, str(cli)], dist_dir=dist, port=0, token=self.token
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)

    def _req(self, path, *, method="GET", token=None, host=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if host is not None:
            headers["Host"] = host
        req = Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers)
        return urlopen(req, timeout=5)

    def test_requires_valid_token_and_loopback_host(self):
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets")
        self.assertEqual(ctx.exception.code, 401)
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets", token=self.token, host="evil.example")
        self.assertEqual(ctx.exception.code, 403)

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

    def test_rejects_write_actions_and_invalid_target_names(self):
        for path in ("/api/targets/broucek/run/update-apply", "/api/targets/broucek/run/reset"):
            with self.assertRaises(HTTPError) as ctx:
                self._req(path, method="POST", token=self.token)
            self.assertEqual(ctx.exception.code, 403)
        with self.assertRaises(HTTPError) as ctx:
            self._req("/api/targets/bad;name/run/doctor", method="POST", token=self.token)
        self.assertEqual(ctx.exception.code, 400)

    def test_job_streams_stderr_and_done_json_over_sse(self):
        with self._req("/api/targets/broucek/run/doctor?lang=cs", method="POST", token=self.token) as resp:
            self.assertEqual(resp.status, 202)
            job = json.loads(resp.read())
        with self._req(f"/api/jobs/{job['id']}/events", token=self.token) as resp:
            stream = resp.read().decode("utf-8")
        self.assertIn("event: stderr", stream)
        self.assertIn("lang=cs", stream)
        self.assertIn("event: done", stream)
        self.assertIn('"identity"', stream)


if __name__ == "__main__":
    unittest.main()
