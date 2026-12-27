"""CLI argument builders, validation helpers, and local recipe inspection for NixBerry UI."""

from __future__ import annotations

import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

_DEPLOYMENT_DIR = Path(__file__).resolve().parents[1] / "deployment"
if _DEPLOYMENT_DIR.is_dir() and str(_DEPLOYMENT_DIR) not in sys.path:
    sys.path.insert(0, str(_DEPLOYMENT_DIR))

from messages import _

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
