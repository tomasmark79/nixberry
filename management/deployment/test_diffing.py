"""Comparison must not activate a server or import its unsigned store paths."""

import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import diffing


OLD = "/nix/store/" + "a" * 32 + "-nixos-system-old-26.05"
NEW = "/nix/store/" + "b" * 32 + "-nixos-system-new-26.05"
TARGET = {"backend": "hyperv", "host": "windows", "spec": {}}
SSH = ["ssh", "-o", "StrictHostKeyChecking=yes", "-J", "operator@windows", "--", "root@172.21.222.76"]


class DiffChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.recipe = directory.name
        for name in ("flake.nix", "flake.lock"):
            Path(self.recipe, name).touch()
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.messages = io.StringIO()
        redirect = contextlib.redirect_stderr(self.messages)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.dependencies = {}
        for name, value in (("freeze_recipe", "/nix/store/frozen-recipe"),
                            ("status", {"state": "running", "addresses": ["172.21.222.76"]}),
                            ("preflight", OLD), ("build", NEW), ("connection", SSH),
                            ("read_snapshot", {"metadata": True}),
                            ("comparison_command", ["nvd", "diff", OLD, NEW])):
            patcher = patch.object(diffing, name, return_value=value)
            self.dependencies[name] = patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(diffing.subprocess, "run", return_value=Mock(returncode=0))
        self.run = patcher.start()
        self.addCleanup(patcher.stop)

    def test_plans_do_not_connect_or_build(self):
        for generations in (False, True):
            self.assertEqual(diffing.compare(self.recipe, "test", TARGET,
                                            generations=generations, dry_run=True), 0)
        self.run.assert_not_called()
        for dependency in self.dependencies.values():
            dependency.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")
        self.assertIn("[nixberry] Plan:", self.messages.getvalue())

    def test_recipe_comparison_reads_metadata_and_keeps_jump_host(self):
        self.assertEqual(diffing.compare(self.recipe, "test", TARGET), 0)
        commands = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(commands, [["nvd", "diff", OLD, NEW]])
        self.assertEqual([call.args for call in self.dependencies["read_snapshot"].call_args_list],
                         [(OLD, SSH), (NEW,)])
        self.assertEqual(self.dependencies["build"].call_args.args[0], "/nix/store/frozen-recipe")

    def test_metadata_comparison_never_imports_store_paths_on_any_platform(self):
        for backend in ("libvirt", "hyperv", "proxmox", "virtualbox", "vmware", "rpi"):
            with self.subTest(backend=backend):
                self.run.reset_mock()
                self.assertEqual(diffing.compare(self.recipe, "test", {**TARGET, "backend": backend}), 0)
                commands = [call.args[0] for call in self.run.call_args_list]
                self.assertEqual(commands, [["nvd", "diff", OLD, NEW]])
                self.assertEqual(self.dependencies["read_snapshot"].call_args_list[-2].args, (OLD, SSH))

    def test_identity_failure_never_reads_remote_metadata(self):
        self.dependencies["preflight"].side_effect = [OLD, RuntimeError("Identity mismatch")]
        with self.assertRaisesRegex(RuntimeError, "Identity mismatch"):
            diffing.compare(self.recipe, "test", TARGET)
        self.run.assert_not_called()
        self.dependencies["read_snapshot"].assert_not_called()

    def test_stale_cli_stops_before_connecting(self):
        self.dependencies["freeze_recipe"].side_effect = RuntimeError("The target declaration differs")
        with self.assertRaisesRegex(RuntimeError, "The target declaration differs"):
            diffing.compare(self.recipe, "test", TARGET)
        self.dependencies["status"].assert_not_called()
        self.dependencies["build"].assert_not_called()
        self.run.assert_not_called()

    def test_generation_comparison_is_remote_without_build_or_copy(self):
        diffing.compare("", "test", TARGET, generations=True)
        self.run.assert_called_once_with(SSH + [diffing.generation_script("test")], check=False)
        self.dependencies["build"].assert_not_called()
        self.dependencies["freeze_recipe"].assert_not_called()

    def test_remote_colors_follow_local_terminal_and_no_color(self):
        for terminal, environment, colored in (
            (True, {"TERM": "xterm-256color"}, True),
            (False, {"TERM": "xterm-256color"}, False),
            (True, {"NO_COLOR": "", "TERM": "xterm"}, False),
            (True, {"TERM": "dumb"}, False),
        ):
            with self.subTest(terminal=terminal, environment=environment):
                with patch.object(diffing.sys.stdout, "isatty", return_value=terminal), \
                        patch.dict(os.environ, environment, clear=True):
                    diffing.compare("", "test", TARGET, generations=True)
                script = self.run.call_args.args[0][-1]
                self.assertEqual(script.startswith("NIXBERRY_DIFF_COLOR=always\n"), colored)

    def test_change_during_build_stops_before_copy(self):
        self.dependencies["preflight"].side_effect = [OLD, NEW]
        with self.assertRaisesRegex(RuntimeError, "during the build"):
            diffing.compare(self.recipe, "test", TARGET)
        self.run.assert_not_called()

    def test_change_during_metadata_read_stops_before_diff(self):
        self.dependencies["preflight"].side_effect = [OLD, OLD, NEW]
        with self.assertRaisesRegex(RuntimeError, "while reading metadata"):
            diffing.compare(self.recipe, "test", TARGET)
        self.run.assert_not_called()

    def test_invalid_recipe_and_name_do_not_connect(self):
        for recipe, name in (("", "test"), (self.recipe, "test;reboot")):
            with self.assertRaises(RuntimeError):
                diffing.compare(recipe, name, TARGET)
        self.dependencies["status"].assert_not_called()

    def test_metadata_failure_never_runs_diff(self):
        self.dependencies["read_snapshot"].side_effect = subprocess.CalledProcessError(1, "ssh")
        with self.assertRaises(subprocess.CalledProcessError):
            diffing.compare(self.recipe, "test", TARGET)
        self.run.assert_not_called()

    def test_dry_run_json_outputs_plan_without_connecting(self):
        for generations, mode in ((False, "recipe"), (True, "generations")):
            self.output.seek(0)
            self.output.truncate(0)
            self.assertEqual(diffing.compare(self.recipe, "test", TARGET,
                                            generations=generations, dry_run=True, json_output=True), 0)
            data = json.loads(self.output.getvalue())
            self.assertEqual(data["target"], "test")
            self.assertEqual(data["backend"], "hyperv")
            self.assertEqual(data["mode"], mode)
            self.assertTrue(data["dryRun"])
            self.assertTrue(data["steps"])
        self.run.assert_not_called()

    def test_recipe_json_outputs_structured_metadata_and_parsed_changes(self):
        self.dependencies["read_snapshot"].side_effect = [
            {"system": OLD, "closure": [OLD], "selected": [], "size": 1000},
            {"system": NEW, "closure": [NEW], "selected": [], "size": 1250},
        ]
        nvd_text = (
            "<<< /tmp/running\n>>> /tmp/recipe\nVersion changes:\n"
            "[U*] #1  openssl  3.0.1 -> 3.0.2\n"
            "[A.] #2  jq  1.7.1\n"
        )
        self.run.return_value = Mock(returncode=0, stdout=nvd_text)
        self.assertEqual(diffing.compare(self.recipe, "test", TARGET, json_output=True), 0)
        self.assertEqual(self.run.call_args.args[0], ["nvd", "--color", "never", "diff", OLD, NEW])
        data = json.loads(self.output.getvalue())
        self.assertEqual(data["mode"], "recipe")
        self.assertFalse(data["dryRun"])
        self.assertEqual(data["runningSystem"], OLD)
        self.assertEqual(data["recipeSystem"], NEW)
        self.assertTrue(data["changed"])
        self.assertEqual(data["closureSize"], {"running": 1000, "recipe": 1250, "delta": 250})
        self.assertEqual(data["output"], nvd_text)
        self.assertEqual(data["changes"], [
            {"status": "U*", "index": 1, "name": "openssl", "versions": "3.0.1 -> 3.0.2"},
            {"status": "A.", "index": 2, "name": "jq", "versions": "1.7.1"},
        ])

    def test_generations_json_outputs_paths_active_state_and_changes(self):
        nvd_text = "[D.] #1  curl  8.10 -> 8.9\n"
        stdout = "\n".join([
            "/nix/var/nix/profiles/system-9-link",
            OLD,
            "/nix/var/nix/profiles/system-10-link",
            NEW,
            NEW,
        ]) + "\0" + nvd_text
        self.run.return_value = Mock(returncode=0, stdout=stdout)
        self.assertEqual(diffing.compare("", "test", TARGET, generations=True, json_output=True), 0)
        data = json.loads(self.output.getvalue())
        self.assertEqual(data["mode"], "generations")
        self.assertEqual(data["previousGeneration"], "/nix/var/nix/profiles/system-9-link")
        self.assertEqual(data["previousSystem"], OLD)
        self.assertEqual(data["newerGeneration"], "/nix/var/nix/profiles/system-10-link")
        self.assertEqual(data["newerSystem"], NEW)
        self.assertEqual(data["activeSystem"], NEW)
        self.assertTrue(data["activeIsNewer"])
        self.assertEqual(data["changes"], [
            {"status": "D.", "index": 1, "name": "curl", "versions": "8.10 -> 8.9"},
        ])


class GenerationScriptChecks(unittest.TestCase):
    def setUp(self):
        # Generovaný příkaz v těchto zkouškách představuje přesměrovaný stderr.
        redirect = contextlib.redirect_stderr(io.StringIO())
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def test_translated_headers_preserve_percent_backslash_and_shell_characters(self):
        def translate(message):
            return "Info 50% \\n '{path}' $(exit 99)" if "{path}" in message else message

        with tempfile.TemporaryDirectory() as directory:
            for number in (1, 2):
                (Path(directory) / f"system-{number}-link").symlink_to("/missing-system")
            with patch.object(diffing, "_", side_effect=translate):
                script = diffing.generation_script("test")
            script = script.replace("/nix/var/nix/profiles", shlex.quote(directory))
            script = script.replace("/run/current-system/sw/bin/nvd", "true")
            result = subprocess.run(["sh", "-c", script], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("50% \\n '", result.stderr)
        self.assertIn("$(exit 99)", result.stderr)

    def test_numeric_order_missing_generations_and_remote_exit_status(self):
        with tempfile.TemporaryDirectory(prefix="nixberry-generations-") as directory:
            root = Path(directory)
            script = diffing.generation_script("test").replace("/nix/var/nix/profiles", shlex.quote(directory))
            # Nahrazujeme pouze nvd, skutečné find/sort/readlink a shell zůstávají.
            script = script.replace("/run/current-system/sw/bin/nvd", 'sh -c \'printf "%s\\n" "$@"; exit 23\' nvd')
            for numbers in ((), (2,), (2, 9, 10)):
                for number in numbers:
                    link = root / f"system-{number}-link"
                    if not link.is_symlink():
                        link.symlink_to("/missing-system")
                result = subprocess.run(["sh", "-c", script], text=True, capture_output=True)
                if len(numbers) < 2:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("two retained", result.stderr)
                else:
                    self.assertEqual(result.returncode, 23)
                    self.assertIn("[nixberry] Previous generation:", result.stderr)
                    self.assertNotIn("[nixberry]", result.stdout)
                    self.assertEqual(result.stdout.splitlines()[-3:],
                                     ["diff", str(root / "system-9-link"), str(root / "system-10-link")])

    def test_common_base_includes_nvd_for_remote_generation_diff(self):
        recipe = Path(__file__).resolve().parents[2]
        names = json.loads(subprocess.check_output([
            "nix", "eval", "--json", "--no-write-lock-file",
            "path:" + str(recipe) + "#nixosConfigurations.nixberry-libvirt.config.environment.systemPackages",
            "--apply", "pkgs: map (p: p.pname or p.name or \"\") pkgs",
        ], text=True))
        self.assertIn("nvd", names)


if __name__ == "__main__":
    unittest.main()
