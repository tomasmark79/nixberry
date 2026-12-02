#!/usr/bin/env python3
"""Ochrany aktualizace, přenos přes Windows a potvrzení skutečné aktivace."""

import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import updater


OLD = "/nix/store/" + "a" * 32 + "-nixos-system-old-26.05"
NEW = "/nix/store/" + "b" * 32 + "-nixos-system-new-26.05"
TOOL = "/nix/store/" + "c" * 32 + "-nixberry-update-guard"
SNAPSHOT = {"state": "running", "addresses": ["172.21.222.76"]}
HYPERV = {"host": "windows", "backend": "hyperv", "guestHostName": "nixberry-vm", "spec": {
    "sshHost": "192.168.50.10", "sshUser": "operator", "ownerId": "test-owner"}}
RPI = {"host": "pi", "backend": "rpi", "spec": {"diskSerial": "ssd-serial"}}
LIBVIRT = {"host": "linux", "backend": "libvirt", "spec": {
    "uuid": "315b9a43-1653-4b2f-9cd9-790081000001"}}


class UpdateChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.recipe = directory.name
        for filename in ("flake.nix", "flake.lock"):
            Path(self.recipe, filename).touch()
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.messages = io.StringIO()
        redirect = contextlib.redirect_stderr(self.messages)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def dependencies(self):
        fixtures = {
            "freeze_recipe": Mock(return_value=self.recipe),
            "status": Mock(return_value=SNAPSHOT),
            "preflight": Mock(return_value=OLD),
            "build": Mock(return_value=NEW),
            "build_update_tool": Mock(return_value=TOOL),
            "prepare_recovery": Mock(return_value=None),
            "refresh_recovery": Mock(),
            "verify": Mock(return_value={"verified": True, "hostname": "nixberry-vm",
                                         "system": NEW, "root": "/dev/sda2",
                                         "addresses": SNAPSHOT["addresses"]}),
            "reboot_required": Mock(return_value=True),
        }
        for name, mock in fixtures.items():
            patcher = patch.object(updater, name, mock)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(updater.subprocess, "run", return_value=Mock(returncode=0))
        runner = patcher.start()
        self.addCleanup(patcher.stop)
        return fixtures, runner

    def test_default_and_explicit_plan_are_offline_for_every_backend(self):
        fixtures, runner = self.dependencies()
        for target in (RPI, HYPERV, *(dict(LIBVIRT, backend=backend) for backend in ('libvirt', 'proxmox', 'virtualbox', 'vmware'))):
            self.assertIsNone(updater.update(self.recipe, "test", target))
            self.assertIsNone(updater.update(self.recipe, "test", target, apply=False))
            plan = updater.update(self.recipe, "test", target, apply=False, json_output=True)
            self.assertEqual(plan["target"], "test")
            self.assertEqual(plan["backend"], target["backend"])
            self.assertEqual(plan["mode"], "plan")
            self.assertFalse(plan["apply"])
            self.assertEqual(plan["command"], "nixberry update test --apply")
        runner.assert_not_called()
        for mock in fixtures.values():
            mock.assert_not_called()
        self.assertIn("nixberry update test --apply", self.messages.getvalue())
        self.assertEqual(self.output.getvalue(), "")

    def test_apply_with_json_output_omits_plain_system_stdout(self):
        fixtures, runner = self.dependencies()
        result = updater.update(self.recipe, "test", LIBVIRT, apply=True, json_output=True)
        self.assertEqual(result["system"], NEW)
        self.assertEqual(result["previousSystem"], OLD)
        self.assertTrue(result["rebootRequired"])
        self.assertEqual(self.output.getvalue(), "")

    def test_invalid_recipe_backend_and_name_never_connect(self):
        fixtures, runner = self.dependencies()
        for recipe, name, target in (("/missing", "test", RPI), (self.recipe, "a;reboot", RPI),
                                     (self.recipe, "test", {**RPI, "backend": "unknown"})):
            with self.assertRaises(RuntimeError):
                updater.update(recipe, name, target, apply=True)
        fixtures["status"].assert_not_called()
        runner.assert_not_called()

    def test_hyperv_uses_exact_instance_system_and_jump_host(self):
        fixtures, runner = self.dependencies()
        with patch.dict(os.environ, {"NIX_SSHOPTS": "-o UnsafeAmbientOption=yes"}):
            result = updater.update(self.recipe, "musicbox-test", HYPERV, apply=True)
        fixtures["build"].assert_called_once()
        self.assertEqual(fixtures["build"].call_args.args[:2], (self.recipe, "musicbox-test"))
        copy, activate = runner.call_args_list
        self.assertEqual(copy.args[0], ["nix", "copy", "--to", "ssh://root@172.21.222.76", NEW, TOOL])
        options = shlex.split(copy.kwargs["env"]["NIX_SSHOPTS"])
        self.assertIn("StrictHostKeyChecking=yes", options)
        self.assertIn("BatchMode=yes", options)
        self.assertEqual(options[-2:], ["-J", "operator@192.168.50.10"])
        self.assertNotIn("UnsafeAmbientOption=yes", options)
        command = activate.args[0]
        self.assertIn("root@172.21.222.76", command)
        script = shlex.split(command[-1])
        self.assertEqual(script[:4], ["systemd-run", "--unit=nixberry-update", "--collect", "--wait"])
        self.assertIn("--property=Type=oneshot", script)
        self.assertIn("--setenv=PATH=/run/current-system/sw/bin:/run/wrappers/bin", script)
        self.assertEqual(script[-6:], [TOOL + '/bin/nixberry-update-guard',
                                      '--previous-system', OLD, '--system', NEW, '--apply'])
        self.assertNotIn("reboot", script)
        fixtures["verify"].assert_called_once_with(HYPERV, NEW)
        self.assertTrue(result["rebootRequired"])
        self.assertIn("nixberry ssh musicbox-test -- reboot", self.messages.getvalue())
        self.assertEqual(self.output.getvalue(), NEW + "\n")

    def test_rpi_and_libvirt_copy_directly_and_do_not_require_reboot(self):
        fixtures, runner = self.dependencies()
        fixtures["reboot_required"].return_value = False
        for name, target in (("nixberry", RPI), ("second", LIBVIRT)):
            runner.reset_mock()
            result = updater.update(self.recipe, name, target, apply=True)
            copy = runner.call_args_list[0]
            self.assertNotIn("-J", shlex.split(copy.kwargs["env"]["NIX_SSHOPTS"]))
            self.assertFalse(result["rebootRequired"])

    def test_direct_guest_override_preserves_port_for_copy_activation_and_hints(self):
        fixtures, runner = self.dependencies()
        target = {"host": "offline:test", "backend": "proxmox", "offline": True, "spec": {},
                  "_guestConnection": {"host": "203.0.113.19", "user": "root", "port": 2030}}
        updater.update(self.recipe, "test", target, apply=False)
        runner.assert_not_called()
        for mock in fixtures.values():
            mock.assert_not_called()
        self.assertIn("nixberry update test --ssh root@203.0.113.19:2030 --apply", self.messages.getvalue())
        updater.update(self.recipe, "test", target, apply=True)
        copy, activation = runner.call_args_list
        self.assertEqual(copy.args[0][3], "ssh://root@203.0.113.19")
        options = shlex.split(copy.kwargs["env"]["NIX_SSHOPTS"])
        self.assertEqual(options[options.index("-p") + 1], "2030")
        self.assertIn("StrictHostKeyChecking=yes", options)
        self.assertEqual(activation.args[0][activation.args[0].index("-p") + 1], "2030")
        self.assertIn("nixberry verify test --ssh root@203.0.113.19:2030", self.messages.getvalue())

    def test_unreachable_or_wrong_machine_stops_before_build(self):
        fixtures, runner = self.dependencies()
        fixtures["status"].side_effect = RuntimeError("Cizí VM")
        with self.assertRaisesRegex(RuntimeError, "Cizí VM"):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        fixtures["build"].assert_not_called()
        runner.assert_not_called()

    def test_recovery_environment_stops_before_build(self):
        fixtures, runner = self.dependencies()
        fixtures["preflight"].side_effect = RuntimeError("Obnovovací SD")
        with self.assertRaisesRegex(RuntimeError, "Obnovovací SD"):
            updater.update(self.recipe, "test", RPI, apply=True)
        fixtures["build"].assert_not_called()
        runner.assert_not_called()

    def test_build_failure_never_transfers_or_activates(self):
        fixtures, runner = self.dependencies()
        fixtures["build"].side_effect = subprocess.CalledProcessError(1, ["nix", "build"])
        with self.assertRaises(subprocess.CalledProcessError):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        runner.assert_not_called()

    def test_system_change_during_build_stops_before_transfer(self):
        fixtures, runner = self.dependencies()
        fixtures["preflight"].side_effect = [OLD, NEW]
        with self.assertRaisesRegex(RuntimeError, "during the build"):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        runner.assert_not_called()

    def test_copy_failure_never_activates(self):
        fixtures, runner = self.dependencies()
        runner.side_effect = subprocess.CalledProcessError(1, ["nix", "copy"])
        with self.assertRaises(subprocess.CalledProcessError):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        self.assertEqual(runner.call_count, 1)
        fixtures["verify"].assert_not_called()

    def test_ip_change_after_copy_prevents_activation(self):
        fixtures, runner = self.dependencies()
        fixtures["status"].side_effect = [SNAPSHOT, SNAPSHOT,
                                          {"state": "running", "addresses": ["10.0.0.3"]}]
        with self.assertRaisesRegex(RuntimeError, "during transfer"):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        self.assertEqual(runner.call_count, 1)

    def test_system_change_after_copy_prevents_activation(self):
        fixtures, runner = self.dependencies()
        fixtures["preflight"].side_effect = [OLD, OLD, NEW]
        with self.assertRaisesRegex(RuntimeError, "during transfer"):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        self.assertEqual(runner.call_count, 1)

    def test_activation_failure_reports_partial_state(self):
        fixtures, runner = self.dependencies()
        runner.side_effect = [Mock(returncode=0), Mock(returncode=1)]
        fixtures["preflight"].side_effect = [OLD, OLD, OLD, NEW]
        fixtures["prepare_recovery"].return_value = {"settings": {"restic": {"recoveryFile": "/var/lib/recovery.tar"}}}
        with patch.object(updater, "read", side_effect=[
                json.dumps({"systemPath": OLD}), "Failed to restart nginx.service", "active"]) as diagnostic:
            with self.assertRaisesRegex(RuntimeError, "Activation did not report success"):
                updater.update(self.recipe, "test", HYPERV, apply=True, json_output=True)
        activation = shlex.split(runner.call_args_list[1].args[0][-1])
        identifier = next(arg.split("SyslogIdentifier=")[1] for arg in activation if "SyslogIdentifier=" in arg)
        self.assertIn("SYSLOG_IDENTIFIER=" + identifier, diagnostic.call_args_list[1].args[0][-1])
        self.assertIn("requested generation is active: " + NEW, self.messages.getvalue())
        self.assertIn("Restic recovery: " + OLD, self.messages.getvalue())
        self.assertIn("nginx.service. Current state: active", self.messages.getvalue())
        self.assertIn("nixberry backup-stage test --apply", self.messages.getvalue())
        fixtures["verify"].assert_not_called()
        fixtures["refresh_recovery"].assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_old_generation_still_reported_when_journal_unavailable(self):
        fixtures, runner = self.dependencies()
        runner.side_effect = [Mock(returncode=0), Mock(returncode=1)]
        with patch.object(updater, "read", side_effect=RuntimeError("journal unavailable")):
            with self.assertRaisesRegex(RuntimeError, "Activation did not report success"):
                updater.update(self.recipe, "test", LIBVIRT, apply=True)
        self.assertIn(f"Running generation: {OLD}. Requested generation: {NEW}", self.messages.getvalue())
        self.assertIn("journal unavailable", self.messages.getvalue())
        self.assertNotIn("backup-stage", self.messages.getvalue())
        fixtures["verify"].assert_not_called()

    def test_activation_disconnect_reports_unknown_generation_without_more_probes(self):
        fixtures, runner = self.dependencies()
        runner.side_effect = [Mock(returncode=0), Mock(returncode=255)]
        fixtures["status"].side_effect = [SNAPSHOT, SNAPSHOT, SNAPSHOT, RuntimeError("offline")]
        with patch.object(updater, "read") as diagnostic, self.assertRaisesRegex(RuntimeError, "nixberry verify test"):
            updater.update(self.recipe, "test", RPI, apply=True)
        diagnostic.assert_not_called()
        self.assertIn("Could not read the running generation: offline", self.messages.getvalue())

    def test_failed_verification_does_not_claim_success(self):
        fixtures, runner = self.dependencies()
        fixtures["verify"].side_effect = RuntimeError("Neaktivní sshd")
        with self.assertRaisesRegex(RuntimeError, "Activation completed.*Neaktivní sshd"):
            updater.update(self.recipe, "test", HYPERV, apply=True)
        self.assertNotIn("Verified:", self.messages.getvalue())
        self.assertEqual(self.output.getvalue(), "")

    def test_protected_vm_address_is_rejected_before_ssh_or_build(self):
        with patch.object(updater, "freeze_recipe", return_value=self.recipe), \
                patch.object(updater, "status", return_value={
                "state": "running", "addresses": ["192.168.79.1"]}), \
                patch.object(updater, "read") as read, patch.object(updater, "build") as build:
            for backend in ("libvirt", "hyperv", "proxmox", "virtualbox", "vmware"):
                with self.subTest(backend=backend):
                    target = {**LIBVIRT, "backend": backend,
                              "spec": {**LIBVIRT["spec"], "mac": "02:00:00:00:00:01"}}
                    with self.assertRaises(RuntimeError):
                        updater.update(self.recipe, "test", target, apply=True)
            read.assert_not_called()
            build.assert_not_called()

    def test_stale_cli_stops_before_connecting_or_building(self):
        fixtures, runner = self.dependencies()
        fixtures["freeze_recipe"].side_effect = RuntimeError("The target declaration differs")
        with self.assertRaisesRegex(RuntimeError, "The target declaration differs"):
            updater.update(self.recipe, "test", RPI, apply=True)
        fixtures["status"].assert_not_called()
        fixtures["build"].assert_not_called()
        runner.assert_not_called()

    def test_build_uses_frozen_recipe(self):
        fixtures, _ = self.dependencies()
        fixtures["freeze_recipe"].return_value = "/nix/store/frozen-recipe"
        updater.update(self.recipe, "test", RPI, apply=True)
        self.assertEqual(fixtures["build"].call_args.args[0], "/nix/store/frozen-recipe")

    def test_recovery_is_prepared_before_transfer_and_staged_after_verification_from_same_frozen_source(self):
        fixtures, runner = self.dependencies()
        events = []
        frozen = '/nix/store/frozen-recipe'
        fixtures['freeze_recipe'].return_value = frozen
        bundle = {'settings': {'systemPath': NEW}, 'archive': b'sealed source'}
        fixtures['prepare_recovery'].side_effect = lambda *args: events.append(('prepare', args)) or bundle
        runner.side_effect = lambda *args, **kwargs: events.append(('remote', args[0])) or Mock(returncode=0)
        verified = fixtures['verify'].return_value
        fixtures['verify'].side_effect = lambda *args: events.append(('verify', args)) or verified
        fixtures['refresh_recovery'].side_effect = lambda *args: events.append(('stage', args))
        updater.update(self.recipe, 'test', RPI, apply=True)
        self.assertEqual([event[0] for event in events], ['prepare', 'remote', 'remote', 'verify', 'stage'])
        self.assertEqual(events[0][1][:3], (frozen, 'test', RPI))
        self.assertEqual(events[0][1][-1], NEW)
        self.assertEqual(events[-1][1], (RPI, 'test', bundle))
        fixtures['build_update_tool'].assert_called_once()
        self.assertEqual(fixtures['build_update_tool'].call_args.args[0], frozen)

    def test_unrecoverable_selected_recipe_prevents_copy_and_activation(self):
        fixtures, runner = self.dependencies()
        fixtures['prepare_recovery'].side_effect = RuntimeError('recipe does not reproduce generation')
        with self.assertRaisesRegex(RuntimeError, 'reproduce generation'):
            updater.update(self.recipe, 'test', RPI, apply=True)
        runner.assert_not_called()
        fixtures['refresh_recovery'].assert_not_called()

    def test_stage_failure_reports_verified_update_and_explicit_recovery_command(self):
        fixtures, _ = self.dependencies()
        fixtures['prepare_recovery'].return_value = {'archive': b'sealed'}
        fixtures['refresh_recovery'].side_effect = RuntimeError('connection lost')
        with self.assertRaisesRegex(RuntimeError, 'update was verified.*backup-stage test.*--apply'):
            updater.update(self.recipe, 'test', RPI, apply=True)
        fixtures['verify'].assert_called_once_with(RPI, NEW)

    def test_failed_activation_or_verification_never_stages_archive(self):
        for failed in ('activation', 'verification'):
            with self.subTest(failed=failed):
                fixtures, runner = self.dependencies()
                fixtures['prepare_recovery'].return_value = {'archive': b'sealed'}
                if failed == 'activation':
                    fixtures['status'].side_effect = [SNAPSHOT, SNAPSHOT, SNAPSHOT, RuntimeError('offline')]
                    runner.side_effect = [Mock(returncode=0), Mock(returncode=1)]
                else:
                    fixtures['verify'].side_effect = RuntimeError('not verified')
                with self.assertRaises(RuntimeError):
                    updater.update(self.recipe, 'test', RPI, apply=True)
                fixtures['refresh_recovery'].assert_not_called()

    def test_every_platform_and_vm_method_uses_the_guard_and_refreshes_restic_recipe(self):
        fixtures, runner = self.dependencies()
        fixtures['prepare_recovery'].return_value = {'archive': b'sealed'}
        for backend in ('rpi', 'libvirt', 'hyperv', 'proxmox', 'virtualbox', 'vmware'):
            for method in (('recovery-sd',) if backend == 'rpi' else ('image', 'iso')):
                target = {**(RPI if backend == 'rpi' else HYPERV if backend == 'hyperv' else LIBVIRT),
                          'backend': backend, 'deploymentMethod': method}
                with self.subTest(backend=backend, method=method):
                    runner.reset_mock()
                    fixtures['refresh_recovery'].reset_mock()
                    with patch.dict(os.environ, {'NIXBERRY_LANG': 'cs'}):
                        updater.update(self.recipe, 'test', target, apply=True)
                    activation = shlex.split(runner.call_args_list[-1].args[0][-1])
                    self.assertIn(TOOL + '/bin/nixberry-update-guard', activation)
                    self.assertIn('--setenv=NIXBERRY_LANG=cs', activation)
                    fixtures['refresh_recovery'].assert_called_once_with(target, 'test', {'archive': b'sealed'})

    def test_provider_retry_command_still_reaches_restic_update_staging(self):
        fixtures, _ = self.dependencies()
        fixtures['prepare_recovery'].return_value = {'archive': b'sealed'}
        fixtures['refresh_recovery'].side_effect = RuntimeError('lost SSH')
        target = {**RPI, 'backup': {'enable': True}}
        with self.assertRaisesRegex(RuntimeError, 'Run nixberry update test --apply'):
            updater.update(self.recipe, 'test', target, apply=True)

    @unittest.skipUnless(shutil.which("nix"), "Integrační zkouška potřebuje Nix")
    def test_real_snapshot_survives_recipe_changes_and_rejects_stale_identity(self):
        recipe = Path(self.recipe)
        (recipe / "flake.lock").write_text(json.dumps({
            "version": 7, "root": "root", "nodes": {"root": {}}}))
        (recipe / "flake.nix").write_text('''{
          outputs = { self }: {
            nixberryDeployment.targets.test = {
              host = "pi"; backend = "rpi"; spec.diskSerial = "ssd-serial";
            };
          };
        }''')
        with tempfile.TemporaryDirectory() as directory:
            target = {**RPI, "commands": {"probe": "/old-cli/probe"}, "operations": ["update"],
                      "capabilities": {"build": True, "export": True, "system": True, "hypervisor": False},
                      "_guestConnection": {"host": "example", "port": 2030, "user": "root"}}
            frozen = updater.freeze_recipe(self.recipe, "test", target, directory)
            self.assertEqual((Path(directory) / "recipe").resolve(), Path(frozen))
            (recipe / "flake.nix").write_text("{}")
            declared = json.loads(subprocess.check_output([
                "nix", "eval", "--json", "--no-write-lock-file",
                "path:" + frozen + "#nixberryDeployment.targets.test"], text=True))
            self.assertEqual(declared, RPI)
            with tempfile.TemporaryDirectory() as second, self.assertRaisesRegex(
                    RuntimeError, "The target declaration differs"):
                updater.freeze_recipe(frozen, "test", {**RPI, "host": "other"}, second)

    def test_preflight_checks_disk_and_architecture_without_new_hostname(self):
        rpi = {**RPI, "spec": {**RPI["spec"], "hostName": "new-pi",
                              "rootLabel": "pi-root", "bootLabel": "pi-boot"}}
        for target, disk, arch in ((rpi, "ssd-serial", "aarch64"),
                                   (LIBVIRT, "/dev/vda2", "x86_64"),
                                   (HYPERV, "/dev/sda2", "x86_64")):
            with patch.object(updater, "read", return_value=OLD) as read:
                self.assertEqual(updater.preflight(target, SNAPSHOT), OLD)
                script = read.call_args.args[0][-1]
                for value in (disk, arch, "FSTYPE /boot", "mountpoint -q /iso"):
                    self.assertIn(value, script)
                self.assertNotIn("hostname", script)
                self.assertNotIn("systemctl --failed", script)

    def test_store_path_must_be_one_system_generation(self):
        self.assertEqual(updater.system_path(NEW), NEW)
        for value in ("", NEW + "\n" + OLD, NEW + "; reboot", "/tmp/system", "/nix/store/a-system"):
            with self.assertRaises(RuntimeError):
                updater.system_path(value)

    def test_build_keeps_gc_root_and_lock_and_selects_exact_target(self):
        with patch.object(updater.subprocess, "run") as run, \
                patch.object(Path, "resolve", return_value=Path(NEW)) as resolve:
            self.assertEqual(updater.build(self.recipe, "second", "/tmp/build"), NEW)
        command = run.call_args.args[0]
        self.assertEqual(command[:5], ["nix", "build", "--no-write-lock-file", "--out-link", "/tmp/build/system"])
        self.assertEqual(command[-1], "path:" + self.recipe + "#nixberrySystems.second.config.system.build.toplevel")
        self.assertTrue(run.call_args.kwargs["check"])
        resolve.assert_called_once_with(strict=True)

    def test_update_helper_is_gc_rooted_and_uses_the_unchanged_selected_lock(self):
        with patch.object(updater.subprocess, 'run') as run, \
                patch.object(Path, 'resolve', return_value=Path(TOOL)):
            self.assertEqual(updater.build_update_tool('/tmp/recipe with spaces', 'test', '/tmp/build'), TOOL)
        self.assertEqual(run.call_args.args[0], ['nix', 'build', '--no-update-lock-file', '--out-link', '/tmp/build/update-tool',
            'path:/tmp/recipe%20with%20spaces#nixberrySystems.test.config.system.build.nixberryUpdateTool'])

    def test_reboot_check_compares_actual_boot_artifacts(self):
        for value, expected in (("yes", True), ("no", False)):
            with patch.object(updater, "read", return_value=value) as read:
                self.assertEqual(updater.reboot_required(["ssh", "host"]), expected)
                script = read.call_args.args[0][-1]
                self.assertIn("/run/booted-system/kernel", script)
                self.assertIn("/run/booted-system/initrd", script)
                self.assertIn("cmp -s /run/booted-system/kernel-params", script)
        with patch.object(updater, "read", return_value="unknown"), self.assertRaises(RuntimeError):
            updater.reboot_required(["ssh", "host"])

class ResticRecoveryUpdateChecks(unittest.TestCase):
    def test_disabled_restic_backup_does_not_prepare_or_transfer_an_archive(self):
        for settings in ({'enabled': False}, {'enabled': True, 'restic': None}):
            with self.subTest(settings=settings), patch('capture_controller.projection', return_value=settings), \
                    patch('capture_controller.prepare_archive') as archive:
                self.assertIsNone(updater.prepare_recovery('/frozen', 'test', RPI, '/tmp/stage', NEW))
                archive.assert_not_called()

    def test_restic_archive_is_prepared_for_exact_built_generation(self):
        settings = {'enabled': True, 'restic': {}, 'systemPath': NEW}
        with patch('capture_controller.projection', return_value=settings), \
                patch('capture_controller.prepare_archive', return_value=(b'sealed', {})) as archive:
            self.assertEqual(updater.prepare_recovery('/frozen', 'test', RPI, '/tmp/stage', NEW),
                             {'settings': settings, 'archive': b'sealed'})
            archive.assert_called_once_with('/frozen', 'test', RPI, settings, '/tmp/stage')
            with self.assertRaisesRegex(RuntimeError, 'does not match'):
                updater.prepare_recovery('/frozen', 'test', RPI, '/tmp/stage', OLD)
            self.assertEqual(archive.call_count, 1)

    def test_refresh_uses_prepared_bytes_and_policy_without_freezing_the_checkout_again(self):
        prepared = {'settings': {'systemPath': NEW}, 'archive': b'exact prepared bytes'}
        with patch('capture_controller.freeze_recipe', side_effect=AssertionError('must retain original frozen source')), \
                patch('capture_controller.execute', return_value={'applied': True}) as execute:
            self.assertEqual(updater.refresh_recovery(RPI, 'test', prepared), {'applied': True})
        execute.assert_called_once_with(RPI, 'test', 'backup-stage', prepared['settings'], apply=True, archive=prepared['archive'])



if __name__ == "__main__":
    unittest.main()
