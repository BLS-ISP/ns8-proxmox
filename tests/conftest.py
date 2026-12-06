"""Zero-external-daemon pytest mock harness for NethServer 8 (ns8-proxmox).

Strictly mirrors real upstream `NethServer/ns8-core` (`core/imageroot/usr/local/agent/pypkg/agent`)
and `NethServer/ns8-traefik` contracts:
- `agent` exposes ONLY genuine `NethServer/ns8-core` attributes/functions (accessing
  non-existent attributes such as `agent.read_input` or `agent.unbind_user_domains`
  raises `AttributeError`, matching live NS8 nodes).
- Action inputs are delivered strictly via `sys.stdin` JSON.
- `agent.tasks.run` validates `set-route`, `delete-route`, `add-public-service`,
  and `remove-public-service` payloads against real upstream NS8 JSON Schemas.
- Deterministic subprocess mock router covering `podman`, `pvesh`, `pvecm`, `pvesm`,
  `nmcli`, `ip`, `mokutil`, `modprobe`, `modinfo`, `lsmod`, `zpool`, `zfs`, `lsblk`,
  `ping`, `systemd-run`, `systemctl`, `wg`, `dnf`, `apt-get`, and `firewall-cmd`.
- Virtual Linux root filesystem redirection (`/etc/os-release`, `/dev/kvm`,
  `/dev/zfs`, `/proc/modules`, `/sys/module/zfs`, `/sys/firmware/efi/efivars/SecureBoot-*`,
  `/var/lib/nethserver/...`).
"""

from __future__ import annotations

import builtins
import glob as glob_mod
import importlib
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import time
import types
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable

import jsonschema
import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
IMAGEROOOT_DIR = REPO_ROOT / "imageroot"
IMAGEROOOT_BIN = IMAGEROOOT_DIR / "bin"
IMAGEROOOT_ACTIONS = IMAGEROOOT_DIR / "actions"

_LINUX_VIRTUAL_RE = re.compile(
    r"^(?:[A-Za-z]:)?/(etc|dev|proc|sys|var/lib/nethserver|var/lib/pve-cluster|run|tmp/ns8)(?:/|$)"
)

# Exact upstream NethServer/ns8-core export allowlists
REAL_NS8_AGENT_EXPORTS = frozenset(
    {
        # Constants
        "SD_EMERG",
        "SD_ALERT",
        "SD_CRIT",
        "SD_ERR",
        "SD_WARNING",
        "SD_NOTICE",
        "SD_INFO",
        "SD_DEBUG",
        # Submodules
        "tasks",
        "ldapproxy",
        "ldapclient",
        "facts",
        "safeio",
        "volumes",
        # Functions in core/imageroot/usr/local/agent/pypkg/agent/__init__.py
        "redis_connect",
        "read_envfile",
        "write_envfile",
        "set_env",
        "mset_env",
        "unset_env",
        "munset_env",
        "get_progress_callback",
        "run_helper",
        "prepare_restic_command",
        "run_restic",
        "get_existing_volume_args",
        "get_state_volume_args",
        "dump_env",
        "set_status",
        "set_progress",
        "set_weight",
        "slurp_file",
        "resolve_agent_id",
        "assert_exp",
        "get_image_name_from_url",
        "add_public_service",
        "add_tun",
        "remove_tun",
        "add_custom_zone",
        "remove_public_service",
        "remove_custom_zone",
        "add_rich_rules",
        "remove_rich_rules",
        "list_rich_rules",
        "get_module_seq",
        "list_service_providers",
        "get_smarthost_settings",
        "http_route_in_use",
        "tcp_port_in_use",
        "get_hostname",
        "bind_user_domains",
        "get_bound_domain_list",
        "allocate_ports",
        "deallocate_ports",
        "certificate_event_matches",
        "get_certificate_and_key",
        "set_route",
        "set_certificate",
        "get_route",
        "get_certificate",
    }
)

REAL_NS8_AGENT_TASKS_EXPORTS = frozenset(
    {
        "run",
        "run_nowait",
        "runp",
        "runp_nowait",
        "runp_brief",
        "TaskError",
        "TaskValidationError",
    }
)

REAL_NS8_AGENT_LDAPPROXY_EXPORTS = frozenset({"Ldapproxy"})
REAL_NS8_AGENT_LDAPCLIENT_EXPORTS = frozenset(
    {"Ldapclient", "LdapclientAd", "LdapclientRfc2307", "LdapclientEntryNotFound", "LdapclientUnknownSchema"}
)

# Real upstream NethServer/ns8-traefik & NethServer/ns8-core task input schemas
UPSTREAM_TASK_SCHEMAS: dict[str, dict[str, Any]] = {
    "set-route": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["instance"],
        "additionalProperties": False,
        "properties": {
            "instance": {"type": "string", "pattern": r"^[a-zA-Z0-9_\.-]+$"},
            "url": {"type": "string", "format": "uri"},
            "host": {"type": ["string", "null"], "pattern": r"\."},
            "path": {"type": ["string", "null"], "pattern": r"^/.*$"},
            "priority": {"type": "integer", "minimum": 0},
            "lets_encrypt": {"type": "boolean"},
            "lets_encrypt_check": {"type": "boolean"},
            "lets_encrypt_cleanup": {"type": "boolean"},
            "http2https": {"type": "boolean"},
            "strip_prefix": {"type": "boolean"},
            "slash_redirect": {"type": "boolean"},
            "skip_cert_verify": {"type": "boolean"},
            "user_created": {"type": "boolean"},
            "ip_allowlist": {"type": "array", "items": {"type": "string"}},
            "headers": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "request": {"type": "object"},
                    "response": {"type": "object"},
                },
            },
            "forward_auth": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "address": {"type": "string"},
                    "skip_tls_verify": {"type": "boolean"},
                    "auth_response_headers": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
    "delete-route": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["instance"],
        "additionalProperties": False,
        "properties": {
            "instance": {"type": "string", "minLength": 1},
            "lets_encrypt_cleanup": {"type": "boolean"},
        },
    },
    "add-public-service": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["service", "ports"],
        "additionalProperties": False,
        "properties": {
            "service": {"type": "string", "minLength": 1},
            "replace_ports": {"type": "boolean"},
            "ports": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        },
    },
    "remove-public-service": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["service"],
        "additionalProperties": False,
        "properties": {
            "service": {"type": "string", "minLength": 1},
        },
    },
    "bind-user-domains": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["domains"],
        "additionalProperties": False,
        "properties": {
            "domains": {"type": "array", "items": {"type": "string"}},
        },
    },
    "add-rich-rules": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["rich_rules"],
        "additionalProperties": False,
        "properties": {
            "rich_rules": {"type": "array", "items": {"type": "string"}},
        },
    },
    "remove-rich-rules": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["rich_rules"],
        "additionalProperties": False,
        "properties": {
            "rich_rules": {"type": "array", "items": {"type": "string"}},
        },
    },
    "list-domain-users": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["domain"],
        "additionalProperties": False,
        "properties": {
            "domain": {"type": "string", "minLength": 1},
        },
    },
    "list-domain-groups": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["domain"],
        "additionalProperties": False,
        "properties": {
            "domain": {"type": "string", "minLength": 1},
        },
    },
}


class StrictNS8Module(types.ModuleType):
    """Module subclass that raises an explicit AttributeError for non-upstream attributes."""

    def __init__(self, name: str, allowed_exports: frozenset[str]) -> None:
        super().__init__(name)
        object.__setattr__(self, "_allowed_exports", allowed_exports)

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"module '{self.__name__}' has no attribute {name!r} "
            f"(does NOT exist in upstream NethServer/ns8-core)"
        )


def parse_env_text(text: str) -> dict[str, str]:
    """Parse an NS8 systemd environment file into a key-value dictionary."""
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        result[key] = val
    return result


def format_env_text(env_map: dict[str, str]) -> str:
    """Serialize an environment dictionary in deterministic NS8 envfile format."""
    lines = []
    for key in sorted(env_map):
        val = str(env_map[key])
        lines.append(f"{key}={val}")
    return ("\n".join(lines) + "\n") if lines else ""


@dataclass
class ActionRunResult:
    """Captured result of running an NS8 action or individual step script."""

    exit_code: int
    stdout: str
    stderr: str
    steps_run: list[str] = field(default_factory=list)

    @property
    def json_output(self) -> Any:
        text = self.stdout.strip()
        if not text:
            return None
        return json.loads(text)


class MockRedis:
    """Lightweight in-memory Redis mock for NS8 cluster discovery queries."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {
            "node/1/default_instance/traefik": "traefik1",
            "node/1/default_instance/ldapproxy": "ldapproxy1",
        }
        self.hashes: dict[str, dict[str, str]] = {
            "node/1/vpn": {
                "ip_address": "10.5.4.1",
                "public_key": "mock-pub-node1",
                "endpoint": "192.168.10.15:55820",
            },
            "cluster/network": {"wg_network": "10.5.4.0/24"},
            "cluster/module_domains": {},
        }
        self.sets: dict[str, set[str]] = {}

    def get(self, key: str) -> str | None:
        return self.kv.get(key)

    def set(self, key: str, value: Any) -> bool:
        self.kv[key] = str(value)
        return True

    def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    def hgetall(self, name: str) -> dict[str, str]:
        return dict(self.hashes.get(name, {}))

    def hset(self, name: str, key: str | None = None, value: Any = None, mapping: dict | None = None) -> int:
        bucket = self.hashes.setdefault(name, {})
        if key is not None:
            bucket[str(key)] = str(value)
        if mapping:
            for k, v in mapping.items():
                bucket[str(k)] = str(v)
        return 1

    def keys(self, pattern: str = "*") -> list[str]:
        regex = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
        all_keys = set(self.kv) | set(self.hashes) | set(self.sets)
        return sorted(k for k in all_keys if re.match(regex, k))

    def scan_iter(self, match: str = "*") -> list[str]:
        return self.keys(match)

    def smembers(self, name: str) -> set[str]:
        return set(self.sets.get(name, set()))

    def exists(self, name: str) -> int:
        return int(name in self.kv or name in self.hashes or name in self.sets)

    def close(self) -> None:
        pass

    def __enter__(self) -> "MockRedis":
        return self

    def __exit__(self, *exc: Any) -> None:
        pass

    def execute_command(self, *args: Any) -> Any:
        return None


class NS8MockHarness:
    """Full in-process NS8 agent + host CLI + virtual Linux FS test harness."""

    def __init__(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.state_dir = tmp_path / "state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.env_file = self.state_dir / "environment"
        self.rootfs = tmp_path / "rootfs"
        self.rootfs.mkdir(parents=True, exist_ok=True)

        # Chronological audit tracking
        self.events: list[tuple[str, Any]] = []
        self.set_env_calls: list[tuple[str, Any]] = []
        self.unset_env_calls: list[str] = []
        self.dump_env_calls: int = 0
        self.dirty_keys: set[str] = set()
        self.unflushed_before_service_start: list[tuple[list[str], set[str]]] = []
        self.unflushed_before_step_exit: list[tuple[str, set[str]]] = []

        # Environment state
        self.disk_env: dict[str, str] = {}
        self.staged_env: dict[str, str] = {}

        # Agent mock state
        self.status_history: list[str] = []
        self.progress_history: list[int] = []
        self.routes_in_use: set[str] = set()
        self.http_route_checks: list[tuple[str | None, str]] = []
        self.task_calls: list[dict[str, Any]] = []
        self.task_handlers: dict[tuple[str, str], Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self.traefik_agent_id: str = "module/traefik1"
        self.traefik_providers: list[dict[str, Any]] = [
            {"module_id": "traefik1", "node": "1", "module_seq": 1, "transport": "http", "ui_name": ""},
        ]
        self.traefik_routes: dict[str, dict[str, Any]] = {}
        self.traefik_routes_by_agent: dict[tuple[str, str], dict[str, Any]] = {}
        self.bound_user_domains: list[str] = []
        self.redis = MockRedis()

        # LDAP / AD mock domains matching real agent.ldapproxy.Ldapproxy.get_domain() output
        self.ldap_domains: dict[str, dict[str, Any]] = {
            "ad.example.org": {
                "name": "ad.example.org",
                "domain": "ad.example.org",
                "schema": "ad",
                "location": "internal",
                "host": "127.0.0.1",
                "port": "20100",
                "base_dn": "DC=ad,DC=example,DC=org",
                "bind_dn": "CN=ldapservice,CN=Users,DC=ad,DC=example,DC=org",
                "bind_password": "secret-bind-password",
                "tls": False,
                "tls_verify": False,
                "providers": [{"host": "127.0.0.1", "port": 20100, "id": "samba1"}],
            },
            "ldap.example.org": {
                "name": "ldap.example.org",
                "domain": "ldap.example.org",
                "schema": "rfc2307",
                "location": "internal",
                "host": "127.0.0.1",
                "port": "20101",
                "base_dn": "dc=ldap,dc=example,dc=org",
                "bind_dn": "cn=ldapservice,dc=ldap,dc=example,dc=org",
                "bind_password": "ldap-bind-password",
                "tls": False,
                "tls_verify": False,
                "providers": [{"host": "127.0.0.1", "port": 20101, "id": "openldap1"}],
            },
        }

        # Mock NS8 directory users & groups matching upstream cluster/actions/list-domain-{users,groups}
        self.domain_directory: dict[str, dict[str, list[dict[str, Any]]]] = {
            "ad.example.org": {
                "users": [
                    {
                        "user": "genera",
                        "display_name": "General Admin",
                        "locked": False,
                        "expired": False,
                        "mail": "genera@example.org",
                        "must_change": False,
                        "password_expiration": -1,
                    },
                    {
                        "user": "administrator",
                        "display_name": "Domain Administrator",
                        "locked": False,
                        "expired": False,
                        "mail": "admin@example.org",
                        "must_change": False,
                        "password_expiration": -1,
                    },
                    {
                        "user": "jdoe",
                        "display_name": "Jane Doe",
                        "locked": False,
                        "expired": False,
                        "mail": "jane.doe@sales.example.org",
                        "must_change": False,
                        "password_expiration": -1,
                    },
                    {
                        "user": "disabled_svc",
                        "display_name": "Disabled Service Account",
                        "locked": True,
                        "expired": False,
                        "mail": "",
                        "must_change": False,
                        "password_expiration": -1,
                    },
                ],
                "groups": [
                    {
                        "group": "Domain Admins",
                        "description": "Designated administrators of the domain",
                        "users": ["administrator", "genera"],
                    },
                    {
                        "group": "admins",
                        "description": "IT Infrastructure Admins",
                        "users": ["genera"],
                    },
                    {
                        "group": "VmOperators",
                        "description": "Proxmox VM Operators",
                        "users": ["jdoe"],
                    },
                ],
            },
            "ldap.example.org": {
                "users": [
                    {
                        "user": "ladmin",
                        "display_name": "LDAP Admin",
                        "locked": False,
                        "expired": False,
                        "mail": "ladmin@ldap.example.org",
                        "must_change": False,
                        "password_expiration": -1,
                    }
                ],
                "groups": [
                    {
                        "group": "admins",
                        "description": "LDAP Administrators",
                        "users": ["ladmin"],
                    }
                ],
            },
        }

        # Subprocess & Host state
        self.subprocess_calls: list[list[str]] = []
        self.sleep_calls: list[float] = []
        self.custom_cmd_handlers: dict[str, Callable[[list[str]], subprocess.CompletedProcess]] = {}

        # PVE virtual container state
        self.pve_container_running: bool = True
        self.pve_service_active: bool = True
        self.pve_https_reachable: bool = True
        self.podman_network_reloads: list[list[str]] = []
        self.pve_backup_jobs: list[dict[str, Any]] = []
        self.pve_domains: list[dict[str, Any]] = [
            {"realm": "pam", "type": "pam", "comment": "Linux PAM standard authentication"},
            {"realm": "pve", "type": "pve", "comment": "Proxmox VE authentication server"},
        ]
        self.pve_storages: list[dict[str, Any]] = [
            {"storage": "local-qcow2", "type": "dir", "content": "images,iso,vztmpl,backup", "path": "/var/lib/vz"}
        ]
        self.pve_users: list[dict[str, Any]] = [
            {"userid": "root@pam", "enable": 1},
            {"userid": "ns8-agent@pam", "enable": 1},
        ]
        self.pve_groups: list[dict[str, Any]] = []
        self.pve_acls: list[dict[str, Any]] = [
            {"path": "/", "ugid": "ns8-agent@pam", "type": "user", "roleid": "Administrator", "propagate": 1}
        ]
        self.pve_realm_syncs: list[dict[str, Any]] = []
        self.simulated_ldap_synced_groups: list[str] = ["admins"]
        self.simulated_ldap_synced_users: list[str] = []
        self.chpasswd_inputs: list[str] = []
        self.rich_rules: list[str] = []
        self.trusted_sources: set[str] = set()
        self.pvesh_calls: list[tuple[str, str, list[str]]] = []
        self.pvesh_custom: dict[tuple[str, str], Any] = {}
        self.pvecm_calls: list[list[str]] = []

        # Host Network / Bridge state
        self.host_interfaces: list[dict[str, Any]] = [
            {
                "ifindex": 1,
                "ifname": "lo",
                "flags": ["LOOPBACK", "UP", "LOWER_UP"],
                "operstate": "UNKNOWN",
                "link_type": "loopback",
                "address": "00:00:00:00:00:00",
                "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}],
            },
            {
                "ifindex": 2,
                "ifname": "eth0",
                "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
                "operstate": "UP",
                "link_type": "ether",
                "address": "52:54:00:12:34:56",
                "addr_info": [{"family": "inet", "local": "192.168.10.15", "prefixlen": 24}],
            },
            {
                "ifindex": 3,
                "ifname": "eth1",
                "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
                "operstate": "UP",
                "link_type": "ether",
                "address": "52:54:00:12:34:57",
                "addr_info": [{"family": "inet", "local": "192.168.20.15", "prefixlen": 24}],
            },
            {
                "ifindex": 4,
                "ifname": "wg0",
                "flags": ["POINTOPOINT", "NOARP", "UP", "LOWER_UP"],
                "operstate": "UNKNOWN",
                "link_type": "none",
                "address": "00:00:00:00:00:00",
                "addr_info": [{"family": "inet", "local": "10.5.4.1", "prefixlen": 24}],
            },
        ]
        self.default_gw_dev: str = "eth0"
        self.default_gw_ip: str = "192.168.10.1"
        self.nm_connections: list[dict[str, str]] = [
            {"name": "System eth0", "uuid": "11111111-2222-3333-4444-555555555555", "type": "802-3-ethernet", "device": "eth0"},
            {"name": "System eth1", "uuid": "11111111-2222-3333-4444-666666666666", "type": "802-3-ethernet", "device": "eth1"},
        ]
        self.nmcli_calls: list[list[str]] = []
        self.transient_timers: dict[str, dict[str, Any]] = {}
        self.cancelled_timers: list[str] = []
        self.systemctl_calls: list[list[str]] = []
        self.firewall_calls: list[list[str]] = []

        # Host OS / ZFS / Secure Boot state
        self.os_id: str = "rocky"
        self.os_version: str = "9.4"
        self.secure_boot_enabled: bool = False
        self.zfs_installed: bool = False
        self.zfs_module_signed: bool = False
        self.zfs_module_loaded: bool = False
        self.dev_zfs_present: bool = False
        self.zfs_pools: list[dict[str, str]] = []
        self.available_disks: list[dict[str, Any]] = [
            {"name": "sdb", "path": "/dev/sdb", "size": "500G", "model": "QEMU HARDDISK", "type": "disk", "fstype": None, "mountpoint": None}
        ]
        self.package_manager_calls: list[list[str]] = []

        # WireGuard Multi-Node Mesh state
        self.wg_peers: list[dict[str, Any]] = [
            {"node_id": 2, "wg_ip": "10.5.4.2", "public_key": "peer2-pubkey", "endpoint": "192.168.10.16:55820"},
        ]
        self.ping_rtt_ms: dict[str, float | None] = {
            "10.5.4.2": 1.4,
            "10.254.239.2": 1.4,
            "10.5.4.3": 42.5,
            "10.254.239.3": 42.5,
        }

        self.available_binaries: set[str] = {
            "podman",
            "pvesh",
            "nmcli",
            "ip",
            "mokutil",
            "modprobe",
            "modinfo",
            "lsmod",
            "lsblk",
            "ping",
            "systemd-run",
            "systemctl",
            "wg",
            "firewall-cmd",
            "sqlite3",
            "dnf",
            "yum",
            "rpm",
        }

        self._init_virtual_fs()
        self._init_base_env()
        self._install_patches()

    # ------------------------------------------------------------------
    # Virtual Linux Filesystem Setup & Redirection
    # ------------------------------------------------------------------

    def _translate_linux_path(self, path_obj: Any) -> Any:
        if isinstance(path_obj, int):
            return path_obj
        try:
            raw = os.fspath(path_obj)
        except TypeError:
            return path_obj
        is_bytes = isinstance(raw, bytes)
        raw_str = raw.decode("utf-8", errors="surrogateescape") if is_bytes else str(raw)

        norm = raw_str.replace("\\", "/")
        repo_norm = str(REPO_ROOT).replace("\\", "/")
        tmp_norm = str(self.tmp_path).replace("\\", "/")
        if norm.lower().startswith(repo_norm.lower()) or norm.lower().startswith(tmp_norm.lower()):
            return path_obj

        match = _LINUX_VIRTUAL_RE.match(norm)
        if not match:
            return path_obj

        rel = re.sub(r"^(?:[A-Za-z]:)?/+", "", norm)
        mapped = str(self.rootfs / rel)
        if is_bytes:
            return mapped.encode("utf-8")
        if isinstance(path_obj, pathlib.Path):
            return pathlib.Path(mapped)
        return mapped

    def _init_virtual_fs(self) -> None:
        for sub in (
            "etc/NetworkManager/system-connections",
            "dev/net",
            "proc/sys/net/ipv4",
            "sys/firmware/efi/efivars",
            "sys/class/net",
            "var/lib/nethserver",
            "var/lib/pve-cluster",
            "run",
        ):
            (self.rootfs / sub).mkdir(parents=True, exist_ok=True)
        (self.rootfs / "dev/fuse").write_text("", encoding="utf-8")
        (self.rootfs / "dev/net/tun").write_text("", encoding="utf-8")
        (self.rootfs / "dev/vhost-net").write_text("", encoding="utf-8")
        self.set_kvm_available(True)
        self.set_os_release("rocky", "9.4")
        self.set_secure_boot(False)
        self.set_zfs_state(installed=False, loaded=False, dev_zfs=False)
        self._sync_sys_class_net()

    def _sync_sys_class_net(self) -> None:
        net_dir = self.rootfs / "sys/class/net"
        net_dir.mkdir(parents=True, exist_ok=True)
        for iface in self.host_interfaces:
            ifdir = net_dir / iface["ifname"]
            ifdir.mkdir(parents=True, exist_ok=True)
            (ifdir / "address").write_text(iface.get("address", "00:00:00:00:00:00") + "\n", encoding="utf-8")
            (ifdir / "operstate").write_text(iface.get("operstate", "up").lower() + "\n", encoding="utf-8")

    def set_kvm_available(self, available: bool) -> None:
        kvm_path = self.rootfs / "dev/kvm"
        if available:
            kvm_path.parent.mkdir(parents=True, exist_ok=True)
            kvm_path.write_text("", encoding="utf-8")
        elif kvm_path.exists():
            kvm_path.unlink()

    def set_os_release(self, os_id: str, version_id: str = "9.4") -> None:
        self.os_id = os_id.lower()
        self.os_version = version_id
        os_rel = self.rootfs / "etc/os-release"
        os_rel.parent.mkdir(parents=True, exist_ok=True)
        if self.os_id in ("rocky", "almalinux", "rhel", "centos"):
            content = (
                f'NAME="Rocky Linux"\n'
                f'VERSION="{version_id} (Blue Onyx)"\n'
                f'ID="{self.os_id}"\n'
                f'ID_LIKE="rhel centos fedora"\n'
                f'VERSION_ID="{version_id}"\n'
                f'PLATFORM_ID="platform:el9"\n'
            )
            self.available_binaries.update({"dnf", "yum", "rpm"})
            self.available_binaries.difference_update({"apt-get", "apt", "dpkg"})
            (self.rootfs / "etc/redhat-release").write_text(f"Rocky Linux release {version_id}\n", encoding="utf-8")
            deb_ver = self.rootfs / "etc/debian_version"
            if deb_ver.exists():
                deb_ver.unlink()
        else:
            content = (
                f'PRETTY_NAME="Debian GNU/Linux {version_id} (bookworm)"\n'
                f'NAME="Debian GNU/Linux"\n'
                f'VERSION_ID="{version_id}"\n'
                f"ID={self.os_id}\n"
                f"VERSION_CODENAME=bookworm\n"
            )
            self.available_binaries.update({"apt-get", "apt", "dpkg"})
            self.available_binaries.difference_update({"dnf", "yum"})
            (self.rootfs / "etc/debian_version").write_text(f"{version_id}.5\n", encoding="utf-8")
            rh_rel = self.rootfs / "etc/redhat-release"
            if rh_rel.exists():
                rh_rel.unlink()
        os_rel.write_text(content, encoding="utf-8")

    def set_secure_boot(self, enabled: bool, zfs_signed: bool = False) -> None:
        self.secure_boot_enabled = enabled
        self.zfs_module_signed = zfs_signed
        efivar = self.rootfs / "sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
        efivar.parent.mkdir(parents=True, exist_ok=True)
        efivar.write_bytes(b"\x07\x00\x00\x00" + (b"\x01" if enabled else b"\x00"))

    def set_zfs_state(
        self,
        *,
        installed: bool = False,
        loaded: bool = False,
        dev_zfs: bool = False,
        signed: bool | None = None,
    ) -> None:
        self.zfs_installed = installed
        self.zfs_module_loaded = loaded
        self.dev_zfs_present = dev_zfs
        if signed is not None:
            self.zfs_module_signed = signed
        if installed:
            self.available_binaries.update({"zpool", "zfs"})
        else:
            self.available_binaries.difference_update({"zpool", "zfs"})

        dev_path = self.rootfs / "dev/zfs"
        sys_mod_dir = self.rootfs / "sys/module/zfs"
        proc_mods = self.rootfs / "proc/modules"
        proc_mods.parent.mkdir(parents=True, exist_ok=True)

        if dev_zfs:
            dev_path.parent.mkdir(parents=True, exist_ok=True)
            dev_path.write_text("", encoding="utf-8")
        elif dev_path.exists():
            dev_path.unlink()

        if loaded:
            sys_mod_dir.mkdir(parents=True, exist_ok=True)
            proc_mods.write_text(
                "zfs 4505600 0 - Live 0x0000000000000000 (POE)\nkvm 1142784 0 - Live 0x0000000000000000\n",
                encoding="utf-8",
            )
        else:
            if sys_mod_dir.exists():
                shutil.rmtree(sys_mod_dir)
            proc_mods.write_text("kvm 1142784 0 - Live 0x0000000000000000\n", encoding="utf-8")

    def set_wg_peers(self, peers: list[dict[str, Any]]) -> None:
        """Configure NS8 WireGuard peer nodes in both `wg` CLI and NS8 Redis."""
        self.wg_peers = list(peers)
        for key in list(self.redis.hashes):
            if re.match(r"^node/\d+/vpn$", key) and key != "node/1/vpn":
                del self.redis.hashes[key]
        for peer in peers:
            nid = int(peer["node_id"])
            wg_ip = peer["wg_ip"]
            self.redis.hashes[f"node/{nid}/vpn"] = {
                "ip_address": wg_ip,
                "public_key": peer.get("public_key", f"pubkey-node{nid}"),
                "endpoint": peer.get("endpoint", f"198.51.100.{nid}:55820"),
            }
            if "rtt_ms" in peer:
                self.ping_rtt_ms[wg_ip] = peer["rtt_ms"]
                pve_ip = peer.get("pve_overlay_ip", f"10.254.239.{nid}")
                self.ping_rtt_ms[pve_ip] = peer["rtt_ms"]

    # ------------------------------------------------------------------
    # Base Environment & Strict Upstream NS8 Agent Modules
    # ------------------------------------------------------------------

    def _init_base_env(self) -> None:
        defaults = {
            "MODULE_ID": "proxmox1",
            "MODULE_UUID": "99999999-aaaa-bbbb-cccc-111111111111",
            "NODE_ID": "1",
            "TCP_PORT": "20001",
            "TCP_PORTS": "20001",
            "AGENT_ID": "module/proxmox1",
            "AGENT_STATE_DIR": str(self.state_dir),
            "AGENT_INSTALL_DIR": str(IMAGEROOOT_DIR),
            "PROXMOX_VE_IMAGE": "ghcr.io/bls-isp/proxmox-ve:latest",
        }
        self.disk_env = dict(defaults)
        self.staged_env = dict(defaults)
        self.env_file.write_text(format_env_text(self.disk_env), encoding="utf-8")
        for k, v in defaults.items():
            self.monkeypatch.setenv(k, v)
        self.monkeypatch.chdir(self.state_dir)

    def seed_env(self, **kwargs: Any) -> None:
        """Pre-seed committed environment variables on disk and in os.environ."""
        for k, v in kwargs.items():
            sval = str(v)
            self.disk_env[k] = sval
            self.staged_env[k] = sval
            self.monkeypatch.setenv(k, sval)
        self.env_file.write_text(format_env_text(self.disk_env), encoding="utf-8")

    def _build_agent_modules(
        self,
    ) -> tuple[StrictNS8Module, StrictNS8Module, StrictNS8Module, StrictNS8Module]:
        harness = self
        agent_mod = StrictNS8Module("agent", REAL_NS8_AGENT_EXPORTS)
        tasks_mod = StrictNS8Module("agent.tasks", REAL_NS8_AGENT_TASKS_EXPORTS)
        ldapproxy_mod = StrictNS8Module("agent.ldapproxy", REAL_NS8_AGENT_LDAPPROXY_EXPORTS)
        ldapclient_mod = StrictNS8Module("agent.ldapclient", REAL_NS8_AGENT_LDAPCLIENT_EXPORTS)

        # Constants matching upstream agent/__init__.py
        agent_mod.SD_EMERG = "<0>"
        agent_mod.SD_ALERT = "<1>"
        agent_mod.SD_CRIT = "<2>"
        agent_mod.SD_ERR = "<3>"
        agent_mod.SD_WARNING = "<4>"
        agent_mod.SD_NOTICE = "<5>"
        agent_mod.SD_INFO = "<6>"
        agent_mod.SD_DEBUG = "<7>"

        def redis_connect(privileged: bool = False, use_replica: bool = False, **kwargs: Any) -> MockRedis:
            return harness.redis

        def read_envfile(file_path: str | os.PathLike[str]) -> dict[str, str]:
            p = pathlib.Path(harness._translate_linux_path(file_path))
            if not p.is_absolute():
                p = harness.state_dir / p
            if not p.exists():
                raise FileNotFoundError(f"Environment file not found: {file_path}")
            return parse_env_text(p.read_text(encoding="utf-8"))

        def write_envfile(file_path: str | os.PathLike[str], envmap: dict[str, Any]) -> None:
            p = pathlib.Path(harness._translate_linux_path(file_path))
            if not p.is_absolute():
                p = harness.state_dir / p
            p.parent.mkdir(parents=True, exist_ok=True)
            str_map = {str(k): str(v) for k, v in envmap.items()}
            p.write_text(format_env_text(str_map), encoding="utf-8")

        def set_env(var_name: str, var_value: Any) -> None:
            sval = "" if var_value is None else str(var_value)
            harness.staged_env[var_name] = sval
            harness.dirty_keys.add(var_name)
            harness.set_env_calls.append((var_name, var_value))
            harness.events.append(("set_env", (var_name, var_value)))

        def mset_env(env_dict: dict[str, Any]) -> None:
            if not env_dict:
                return
            for k, v in env_dict.items():
                set_env(k, v)

        def unset_env(var_name: str) -> None:
            harness.staged_env.pop(var_name, None)
            harness.dirty_keys.add(var_name)
            harness.unset_env_calls.append(var_name)
            harness.events.append(("unset_env", var_name))

        def munset_env(var_list: list[str]) -> None:
            for k in var_list or []:
                unset_env(k)

        def dump_env() -> None:
            harness.disk_env = dict(harness.staged_env)
            harness.env_file.write_text(format_env_text(harness.disk_env), encoding="utf-8")
            for k in list(os.environ):
                if k in harness.unset_env_calls and k not in harness.disk_env:
                    os.environ.pop(k, None)
            for k, v in harness.disk_env.items():
                os.environ[k] = v
            harness.dirty_keys.clear()
            harness.dump_env_calls += 1
            harness.events.append(("dump_env", dict(harness.disk_env)))

        def get_progress_callback(range_low: int, range_high: int) -> Callable[[int], None]:
            assert_exp(range_low < range_high)
            delta = range_high - range_low

            def cbk(progress: int) -> None:
                if 0 <= progress <= 100:
                    set_progress(range_low + int(delta * progress / 100))

            return cbk

        def run_helper(*args: Any, log_command: bool = True, **kwargs: Any) -> subprocess.CompletedProcess:
            cp = harness._dispatch_command(list(args), check=False, text_mode=True)
            return subprocess.CompletedProcess(args, cp.returncode)

        def prepare_restic_command(rdb: Any, repository: Any, repo_path: Any, podman_args: Any, restic_args: Any) -> tuple[list[str], dict[str, str]]:
            return (["podman", "run", *podman_args, "restic", *restic_args], {})

        def run_restic(rdb: Any, repository: Any, repo_path: Any, podman_args: Any, restic_args: Any, progress_callback: Any = None, **kwargs: Any) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(["podman"], 0)

        def get_existing_volume_args() -> list[str]:
            return [f"--volume={os.environ['AGENT_STATE_DIR']}:/srv/state"]

        def get_state_volume_args() -> list[str]:
            return [f"--volume={os.environ['AGENT_STATE_DIR']}:/srv/state"]

        def set_status(value: str) -> None:
            harness.status_history.append(value)
            harness.events.append(("set_status", value))

        def set_progress(value: int) -> None:
            harness.progress_history.append(int(value))

        def set_weight(step_name: str, weight: int) -> None:
            pass

        def slurp_file(file_name: str) -> str:
            p = pathlib.Path(harness._translate_linux_path(file_name))
            return p.read_text(encoding="utf-8").strip()

        def resolve_agent_id(agent_selector: str, node_id: str | int | None = None) -> str | None:
            if node_id is None:
                node_id = os.environ.get("NODE_ID")
            if agent_selector == "node":
                return f"node/{node_id}" if node_id else None
            if agent_selector == "self":
                return os.environ["AGENT_ID"]
            if agent_selector.endswith("@node"):
                svc = agent_selector[: -len("@node")]
                if svc == "traefik":
                    return harness.traefik_agent_id
                inst = harness.redis.get(f"node/{node_id}/default_instance/{svc}") if node_id else None
                return f"module/{inst}" if inst else f"module/{svc}1"
            if agent_selector.endswith("@cluster"):
                svc = agent_selector[: -len("@cluster")]
                inst = harness.redis.get(f"cluster/default_instance/{svc}")
                return f"module/{inst}" if inst else f"module/{svc}1"
            if str(agent_selector).isnumeric():
                return f"node/{agent_selector}"
            if agent_selector == "cluster" or agent_selector.startswith(("module/", "node/")):
                return agent_selector
            return f"module/{agent_selector}"

        def assert_exp(exp: Any, message: str = "Assertion failed") -> None:
            if not exp:
                if message:
                    print(message, file=sys.stderr)
                sys.exit(2)

        def get_image_name_from_url(image_url: str) -> str:
            _, image_nametag = image_url.rsplit("/", 1)
            image_name, _ = image_nametag.replace("@", ":", 1).split(":", 1)
            return image_name

        def get_module_seq(module_id: str) -> int:
            mtype = module_id.strip("0123456789")
            try:
                return int(module_id.removeprefix(mtype))
            except (TypeError, ValueError):
                return -1

        def list_service_providers(
            rdb: Any,
            service: str,
            transport: str = "*",
            filters: dict[str, Any] = {},
            sortby: str = "node_proximity",
        ) -> list[dict[str, Any]]:
            if "traefik" in service:
                return [dict(p) for p in harness.traefik_providers]
            return []

        def get_smarthost_settings(rdb: Any) -> dict[str, Any]:
            return {
                "port": 587,
                "host": "",
                "username": "",
                "password": "",
                "enabled": False,
                "encrypt_smtp": "starttls",
                "tls_verify": True,
            }

        def http_route_in_use(domain: str | None = None, path: str = "") -> bool:
            harness.http_route_checks.append((domain, path))
            harness.events.append(("http_route_in_use", (domain, path)))
            if not domain:
                return False
            existing = harness.traefik_routes.get(os.environ.get("MODULE_ID", ""))
            if existing and str(existing.get("host") or "").lower() == domain.lower():
                return False
            return domain.lower() in {d.lower() for d in harness.routes_in_use}

        def tcp_port_in_use(port: int) -> bool:
            return False

        def get_hostname() -> str:
            return "ns8.example.org"

        def bind_user_domains(domain_list: list[str], check: bool = False) -> bool:
            res = tasks_run(
                agent_id="cluster",
                action="bind-user-domains",
                data={"domains": list(domain_list)},
                extra={"isNotificationHidden": True},
            )
            if check:
                assert_exp(res["exit_code"] == 0)
            return res["exit_code"] == 0

        def get_bound_domain_list(rdb: Any, module_id: str | None = None) -> list[str]:
            return list(harness.bound_user_domains)

        def add_public_service(name: str, ports: list[str], replace_ports: bool = False) -> bool:
            node_id = os.environ["NODE_ID"]
            res = tasks_run(
                agent_id=f"node/{node_id}",
                action="add-public-service",
                data={"service": name, "replace_ports": replace_ports, "ports": ports},
            )
            return res["exit_code"] == 0

        def remove_public_service(name: str) -> bool:
            node_id = os.environ["NODE_ID"]
            res = tasks_run(
                agent_id=f"node/{node_id}",
                action="remove-public-service",
                data={"service": name},
            )
            return res["exit_code"] == 0

        def add_tun(name: str, ip: str) -> bool:
            return tasks_run(f"node/{os.environ['NODE_ID']}", "add-tun", data={"tun": name, "ip": ip})["exit_code"] == 0

        def remove_tun(name: str) -> bool:
            return tasks_run(f"node/{os.environ['NODE_ID']}", "remove-tun", data={"tun": name})["exit_code"] == 0

        def add_custom_zone(name: str, interface: str, ports: list[str] = [], rules: list[str] = []) -> bool:
            return (
                tasks_run(
                    f"node/{os.environ['NODE_ID']}",
                    "add-custom-zone",
                    data={"zone": name, "interface": interface, "ports": ports, "rules": rules},
                )["exit_code"]
                == 0
            )

        def remove_custom_zone(name: str) -> bool:
            return tasks_run(f"node/{os.environ['NODE_ID']}", "remove-custom-zone", data={"zone": name})["exit_code"] == 0

        def add_rich_rules(rich_rules: list[str]) -> bool:
            return tasks_run(f"node/{os.environ['NODE_ID']}", "add-rich-rules", data={"rich_rules": rich_rules})["exit_code"] == 0

        def remove_rich_rules(rich_rules: list[str]) -> bool:
            return tasks_run(f"node/{os.environ['NODE_ID']}", "remove-rich-rules", data={"rich_rules": rich_rules})["exit_code"] == 0

        def list_rich_rules(raise_on_error: bool = False) -> list[str]:
            res = tasks_run(
                f"node/{os.environ['NODE_ID']}",
                "list-rich-rules",
                extra={"isNotificationHidden": True},
            )
            if res["exit_code"] != 0:
                if raise_on_error:
                    raise RuntimeError(res.get("error", "list-rich-rules failed"))
                return []
            return list((res.get("output") or {}).get("rich_rules", []))

        def allocate_ports(ports_number: int, protocol: str, module_id: str = "", keep_existing: bool = False) -> Any:
            return (20001, 20001 + ports_number - 1)

        def deallocate_ports(protocol: str, module_id: str = "") -> Any:
            return (20001, 20001)

        def certificate_event_matches(event: dict[str, Any], name: str) -> bool:
            return name in event.get("names", [])

        def get_certificate_and_key(name: str) -> tuple[str, str]:
            return ("MOCK-CERT", "MOCK-KEY")

        def set_route(data: dict[str, Any], error_passthrough: bool = True, agent_id: str | None = None) -> dict[str, Any]:
            payload = dict(data)
            if error_passthrough:
                payload.setdefault("lets_encrypt_check", True)
                payload.setdefault("lets_encrypt_cleanup", True)
            tid = agent_id or resolve_agent_id("traefik@node") or harness.traefik_agent_id
            res = tasks_run(agent_id=tid, action="set-route", data=payload, extra={"isNotificationHidden": True})
            if error_passthrough and res["exit_code"] != 0:
                if 1 < res["exit_code"] < 30:
                    set_status("validation-failed")
                print(res["error"], end="", file=sys.stderr)
                json.dump(res["output"], fp=sys.stdout)
                sys.exit(res["exit_code"])
            return res

        def set_certificate(data: dict[str, Any], error_passthrough: bool = True, agent_id: str | None = None) -> dict[str, Any]:
            tid = agent_id or resolve_agent_id("traefik@node") or harness.traefik_agent_id
            return tasks_run(agent_id=tid, action="set-certificate", data=data, extra={"isNotificationHidden": True})

        def get_route(route_id: str, agent_id: str | None = None) -> dict[str, Any]:
            tid = agent_id or resolve_agent_id("traefik@node") or harness.traefik_agent_id
            res = tasks_run(agent_id=tid, action="get-route", data={"instance": route_id}, extra={"isNotificationHidden": True})
            return (res["output"] or {}) if res["exit_code"] == 0 else {}

        def get_certificate(fqdn: str, agent_id: str | None = None) -> dict[str, Any]:
            tid = agent_id or resolve_agent_id("traefik@node") or harness.traefik_agent_id
            res = tasks_run(agent_id=tid, action="get-certificate", data={"fqdn": fqdn}, extra={"isNotificationHidden": True})
            return (res["output"] or {}) if res["exit_code"] == 0 else {}

        # --- agent.tasks ---
        def tasks_run(agent_id: str, action: str, data: Any = {}, **kwargs: Any) -> dict[str, Any]:
            # Enforce NS8 RBAC: module with `cluster:accountconsumer` can ONLY call `bind-user-domains` on `cluster`!
            if agent_id == "cluster" and action != "bind-user-domains":
                raise RuntimeError(
                    f"403 Forbidden: cluster:accountconsumer only permits 'bind-user-domains' on cluster, "
                    f"forbidden action={action!r}"
                )

            # Validate payload strictly against upstream NS8 JSON Schemas!
            if action in UPSTREAM_TASK_SCHEMAS:
                assert isinstance(data, dict), f"Upstream NS8 task {action!r} requires a JSON object payload, got {type(data)}"
                jsonschema.validate(instance=data, schema=UPSTREAM_TASK_SCHEMAS[action])

            record = {"agent_id": agent_id, "action": action, "data": data, "kwargs": kwargs}
            harness.task_calls.append(record)
            harness.events.append(("tasks.run", record))

            if (agent_id, action) in harness.task_handlers:
                return harness.task_handlers[(agent_id, action)](record)
            if action == "set-route" and isinstance(data, dict):
                inst = data.get("instance", os.environ.get("MODULE_ID", "proxmox1"))
                harness.traefik_routes[inst] = dict(data)
                harness.traefik_routes_by_agent[(agent_id, inst)] = dict(data)
                return {"output": "", "error": "", "exit_code": 0}
            if action == "get-route" and isinstance(data, dict):
                inst = data.get("instance", os.environ.get("MODULE_ID", "proxmox1"))
                return {"output": harness.traefik_routes.get(inst, {}), "error": "", "exit_code": 0}
            if action == "delete-route" and isinstance(data, dict):
                inst = data.get("instance", os.environ.get("MODULE_ID", "proxmox1"))
                harness.traefik_routes.pop(inst, None)
                harness.traefik_routes_by_agent.pop((agent_id, inst), None)
                return {"output": "", "error": "", "exit_code": 0}
            if action in ("add-public-service", "remove-public-service"):
                harness.firewall_calls.append([action, json.dumps(data or {})])
                return {"output": "", "error": "", "exit_code": 0}
            if action == "add-rich-rules" and isinstance(data, dict):
                for rule in data.get("rich_rules", []):
                    if rule not in harness.rich_rules:
                        harness.rich_rules.append(rule)
                harness.firewall_calls.append(["add-rich-rules", json.dumps(data)])
                return {"output": "", "error": "", "exit_code": 0}
            if action == "remove-rich-rules" and isinstance(data, dict):
                for rule in data.get("rich_rules", []):
                    if rule in harness.rich_rules:
                        harness.rich_rules.remove(rule)
                harness.firewall_calls.append(["remove-rich-rules", json.dumps(data)])
                return {"output": "", "error": "", "exit_code": 0}
            if action == "list-rich-rules":
                return {"output": {"rich_rules": list(harness.rich_rules)}, "error": "", "exit_code": 0}
            if action == "bind-user-domains" and isinstance(data, dict):
                harness.bound_user_domains = list(data.get("domains", []))
                mod_id = os.environ.get("MODULE_ID", "proxmox1")
                harness.redis.hashes.setdefault("cluster/module_domains", {})[mod_id] = " ".join(harness.bound_user_domains)
                return {"output": "", "error": "", "exit_code": 0}
            if action == "list-user-domains":
                return {
                    "output": {"domains": list(harness.ldap_domains.values())},
                    "error": "",
                    "exit_code": 0,
                }
            if action == "list-domain-users" and isinstance(data, dict):
                dom_name = data.get("domain", "")
                if dom_name not in harness.ldap_domains:
                    return {"output": None, "error": f"Domain {dom_name!r} not found", "exit_code": 2}
                dir_entry = harness.domain_directory.get(dom_name, {"users": [], "groups": []})
                return {"output": {"users": [dict(u) for u in dir_entry.get("users", [])]}, "error": "", "exit_code": 0}
            if action == "list-domain-groups" and isinstance(data, dict):
                dom_name = data.get("domain", "")
                if dom_name not in harness.ldap_domains:
                    return {"output": None, "error": f"Domain {dom_name!r} not found", "exit_code": 2}
                dir_entry = harness.domain_directory.get(dom_name, {"users": [], "groups": []})
                return {"output": {"groups": [dict(g) for g in dir_entry.get("groups", [])]}, "error": "", "exit_code": 0}
            return {"output": {}, "error": "", "exit_code": 0}

        def tasks_run_nowait(agent_id: str, action: str, data: Any = {}, **kwargs: Any) -> str:
            tasks_run(agent_id, action, data=data, **kwargs)
            return "mock-task-id"

        def tasks_runp(tasks: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
            return [tasks_run(t["agent_id"], t["action"], data=t.get("data", {})) for t in tasks]

        def tasks_runp_nowait(tasks: list[dict[str, Any]], **kwargs: Any) -> list[str]:
            return [tasks_run_nowait(t["agent_id"], t["action"], data=t.get("data", {})) for t in tasks]

        def tasks_runp_brief(tasks: list[dict[str, Any]], **kwargs: Any) -> int:
            results = tasks_runp(tasks, **kwargs)
            return sum(1 for r in results if r.get("exit_code", 0) != 0)

        # --- agent.ldapproxy (ONLY Ldapproxy exists upstream, enforcing bind_user_domains before get_domain!) ---
        class Ldapproxy:
            def __init__(self, node_id: int | str | None = None) -> None:
                if node_id is None:
                    node_id = os.environ.get("NODE_ID", "1")
                self.node_id = int(node_id)
                self.domains: dict[str, dict[str, Any]] | None = None
                self.bound_domain_list: list[str] = []

            def _load_domains(self) -> dict[str, dict[str, Any]]:
                # Mirrors upstream NethServer/ns8-core agent/ldapproxy.py: snapshots bound_domain_list when loaded!
                self.bound_domain_list = list(harness.bound_user_domains)
                return {k: dict(v) for k, v in harness.ldap_domains.items()}

            def get_domains_list(self) -> list[str]:
                if self.domains is None:
                    self.domains = self._load_domains()
                return list(self.domains.keys())

            def get_domain(self, domain: str) -> dict[str, Any] | None:
                if self.domains is None:
                    self.domains = self._load_domains()
                harness.events.append(("ldapproxy.get_domain", domain))
                if "MODULE_ID" in os.environ and domain in self.domains and domain not in self.bound_domain_list:
                    raise AssertionError(
                        f"<4>agent.ldapproxy: domain {domain} should not be used by "
                        f"{os.getenv('MODULE_ID')}. Invoke agent.bind_user_domains("
                        f"{self.bound_domain_list + [domain]!r}) BEFORE Ldapproxy().get_domain({domain!r})!"
                    )
                dom = self.domains.get(domain)
                if dom is None:
                    return None
                schema = dom["schema"]
                hidden_users = ["Guest", "krbtgt", "ldapservice"] if schema == "ad" else []
                hidden_groups = (
                    [
                        "DnsUpdateProxy",
                        "Domain Computers",
                        "Domain Controllers",
                        "Domain Guests",
                        "Domain Users",
                        "Group Policy Creator Owners",
                        "Read-only Domain Controllers",
                        "Protected Users",
                    ]
                    if schema == "ad"
                    else (["locals"] if schema == "rfc2307" else [])
                )
                return {
                    "host": dom.get("host", "127.0.0.1"),
                    "port": str(dom.get("port", "20100")),
                    "schema": schema,
                    "location": dom.get("location", "internal"),
                    "base_dn": dom["base_dn"],
                    "bind_dn": dom["bind_dn"],
                    "bind_password": dom["bind_password"],
                    "hidden_users": hidden_users,
                    "hidden_groups": hidden_groups,
                }

            def get_ldap_users_search_filter_clause(self, domain: str) -> str:
                return ""

            def get_ldap_groups_search_filter_clause(self, domain: str) -> str:
                return ""

        class LdapclientEntryNotFound(Exception):
            pass

        class LdapclientUnknownSchema(Exception):
            pass

        class _MockLdapConnInstance:
            def __init__(
                self,
                host: str,
                port: str | int,
                bind_dn: str,
                bind_password: str,
                base_dn: str,
                schema: str,
                hidden_users: list[str],
                hidden_groups: list[str],
                **kwargs: Any,
            ) -> None:
                self.host = host
                self.port = int(port)
                self.bind_dn = bind_dn
                self.bind_password = bind_password
                self.base_dn = base_dn
                self.schema = schema
                self.hidden_users = hidden_users
                self.hidden_groups = hidden_groups
                self.extra_args = kwargs
                self._dom_key = "ldap.example.org" if "dc=ldap" in str(base_dn).lower() else "ad.example.org"

            def __enter__(self) -> None:
                # Exact upstream NethServer/ns8-core agent/ldapclient/base.py:48 behavior (`pass` -> returns None!)
                return None

            def __exit__(self, *exc: Any) -> None:
                pass

            def list_users(self, extra_info: bool = False) -> list[dict[str, Any]]:
                entry = harness.domain_directory.get(self._dom_key, {"users": []})
                results: list[dict[str, Any]] = []
                for u in entry.get("users", []):
                    base_user: dict[str, Any] = {
                        "user": u["user"],
                        "display_name": u.get("display_name", ""),
                        "locked": bool(u.get("locked", False)),
                    }
                    if extra_info:
                        base_user["mail"] = u.get("mail", "")
                        base_user["expired"] = bool(u.get("expired", False))
                        base_user["password_expiration"] = int(u.get("password_expiration", -1))
                        base_user["phone_extension"] = u.get("phone_extension", "")
                        if self.schema == "ad":
                            base_user["must_change"] = bool(u.get("must_change", False))
                    results.append(base_user)
                return results

            def list_groups(self) -> list[dict[str, Any]]:
                entry = harness.domain_directory.get(self._dom_key, {"groups": []})
                return [
                    {
                        "group": g["group"],
                        "description": g.get("description", ""),
                        "users": list(g.get("users", [])),
                    }
                    for g in entry.get("groups", [])
                ]

            def get_group(self, group: str) -> dict[str, Any]:
                entry = harness.domain_directory.get(self._dom_key, {"groups": [], "users": []})
                users_by_id = {u["user"]: u for u in entry.get("users", [])}
                for g in entry.get("groups", []):
                    if g["group"].lower() == group.lower():
                        return {
                            "group": g["group"],
                            "description": g.get("description", ""),
                            "users": [
                                {"user": u, "display_name": users_by_id.get(u, {}).get("display_name", u)}
                                for u in g.get("users", [])
                            ],
                        }
                raise LdapclientEntryNotFound(group)

            def get_user(self, user: str) -> dict[str, Any]:
                entry = harness.domain_directory.get(self._dom_key, {"groups": [], "users": []})
                for u in entry.get("users", []):
                    if u["user"].lower() == user.lower():
                        member_groups = [
                            {"group": g["group"], "description": g.get("description", "")}
                            for g in entry.get("groups", [])
                            if u["user"] in g.get("users", [])
                        ]
                        return {
                            "user": u["user"],
                            "display_name": u.get("display_name", ""),
                            "groups": member_groups,
                            "locked": bool(u.get("locked", False)),
                        }
                raise LdapclientEntryNotFound(user)

        class Ldapclient:
            @staticmethod
            def factory(**kwargs: Any) -> _MockLdapConnInstance:
                if "schema" not in kwargs:
                    raise KeyError("schema")
                if kwargs["schema"] not in ("ad", "rfc2307"):
                    raise LdapclientUnknownSchema(kwargs["schema"])
                return _MockLdapConnInstance(**kwargs)

        tasks_mod.run = tasks_run
        tasks_mod.run_nowait = tasks_run_nowait
        tasks_mod.runp = tasks_runp
        tasks_mod.runp_nowait = tasks_runp_nowait
        tasks_mod.runp_brief = tasks_runp_brief
        tasks_mod.TaskError = RuntimeError
        tasks_mod.TaskValidationError = ValueError

        ldapproxy_mod.Ldapproxy = Ldapproxy
        ldapclient_mod.Ldapclient = Ldapclient
        ldapclient_mod.LdapclientEntryNotFound = LdapclientEntryNotFound
        ldapclient_mod.LdapclientUnknownSchema = LdapclientUnknownSchema

        agent_mod.redis_connect = redis_connect
        agent_mod.read_envfile = read_envfile
        agent_mod.write_envfile = write_envfile
        agent_mod.set_env = set_env
        agent_mod.mset_env = mset_env
        agent_mod.unset_env = unset_env
        agent_mod.munset_env = munset_env
        agent_mod.get_progress_callback = get_progress_callback
        agent_mod.run_helper = run_helper
        agent_mod.prepare_restic_command = prepare_restic_command
        agent_mod.run_restic = run_restic
        agent_mod.get_existing_volume_args = get_existing_volume_args
        agent_mod.get_state_volume_args = get_state_volume_args
        agent_mod.dump_env = dump_env
        agent_mod.set_status = set_status
        agent_mod.set_progress = set_progress
        agent_mod.set_weight = set_weight
        agent_mod.slurp_file = slurp_file
        agent_mod.resolve_agent_id = resolve_agent_id
        agent_mod.assert_exp = assert_exp
        agent_mod.get_image_name_from_url = get_image_name_from_url
        agent_mod.add_public_service = add_public_service
        agent_mod.add_tun = add_tun
        agent_mod.remove_tun = remove_tun
        agent_mod.add_custom_zone = add_custom_zone
        agent_mod.remove_public_service = remove_public_service
        agent_mod.remove_custom_zone = remove_custom_zone
        agent_mod.add_rich_rules = add_rich_rules
        agent_mod.remove_rich_rules = remove_rich_rules
        agent_mod.list_rich_rules = list_rich_rules
        agent_mod.get_module_seq = get_module_seq
        agent_mod.list_service_providers = list_service_providers
        agent_mod.get_smarthost_settings = get_smarthost_settings
        agent_mod.http_route_in_use = http_route_in_use
        agent_mod.tcp_port_in_use = tcp_port_in_use
        agent_mod.get_hostname = get_hostname
        agent_mod.bind_user_domains = bind_user_domains
        agent_mod.get_bound_domain_list = get_bound_domain_list
        agent_mod.allocate_ports = allocate_ports
        agent_mod.deallocate_ports = deallocate_ports
        agent_mod.certificate_event_matches = certificate_event_matches
        agent_mod.get_certificate_and_key = get_certificate_and_key
        agent_mod.set_route = set_route
        agent_mod.set_certificate = set_certificate
        agent_mod.get_route = get_route
        agent_mod.get_certificate = get_certificate
        agent_mod.tasks = tasks_mod
        agent_mod.ldapproxy = ldapproxy_mod
        agent_mod.ldapclient = ldapclient_mod

        return agent_mod, tasks_mod, ldapproxy_mod, ldapclient_mod

    # ------------------------------------------------------------------
    # Subprocess Mock Router
    # ------------------------------------------------------------------

    def _normalize_cmd(self, args: Any) -> list[str]:
        if isinstance(args, (bytes, bytearray)):
            args = args.decode("utf-8", errors="replace")
        if isinstance(args, pathlib.Path):
            return [str(args)]
        if isinstance(args, str):
            return shlex.split(args, posix=True)
        return [str(a) for a in args]

    def _dispatch_command(
        self,
        raw_args: Any,
        check: bool = False,
        text_mode: bool = True,
        input_data: Any = None,
        **kwargs: Any,
    ) -> subprocess.CompletedProcess:
        tokens = self._normalize_cmd(raw_args)
        if not tokens:
            return self._mk_proc(tokens, 0, "", "", text_mode, check)

        idx = 0
        while idx < len(tokens) and PurePosixPath(tokens[idx].replace("\\", "/")).name in ("sudo", "env", "nice"):
            idx += 1
            while idx < len(tokens) and ("=" in tokens[idx] or tokens[idx].startswith("-")):
                idx += 1
        cmd = tokens[idx:] if idx < len(tokens) else tokens
        prog = PurePosixPath(cmd[0].replace("\\", "/")).name

        if prog in ("sh", "bash") and len(cmd) >= 3 and cmd[1] == "-c":
            if "chpasswd" in cmd[2]:
                self._record_chpasswd(cmd[2], input_data)
                self.subprocess_calls.append(cmd)
                self.events.append(("subprocess", list(cmd)))
                return self._mk_proc(cmd, 0, "", "", text_mode, check)
            return self._dispatch_command(cmd[2], check=check, text_mode=text_mode, input_data=input_data, **kwargs)

        self.subprocess_calls.append(cmd)
        self.events.append(("subprocess", list(cmd)))

        if input_data is not None and any("chpasswd" in tok for tok in cmd):
            self._record_chpasswd(" ".join(cmd), input_data)

        if prog in self.custom_cmd_handlers:
            cp = self.custom_cmd_handlers[prog](cmd)
            return self._finalize_proc(cp, text_mode, check)

        handler_map: dict[str, Callable[[list[str]], tuple[int, str, str]]] = {
            "podman": lambda c: self._handle_podman(c, input_data=input_data),
            "pvesh": self._handle_pvesh,
            "pveum": self._handle_pveum,
            "pvecm": self._handle_pvecm,
            "chpasswd": lambda c: (self._record_chpasswd(" ".join(c), input_data) or (0, "", "")),
            "nmcli": self._handle_nmcli,
            "ip": self._handle_ip,
            "mokutil": self._handle_mokutil,
            "modprobe": self._handle_modprobe,
            "modinfo": self._handle_modinfo,
            "lsmod": self._handle_lsmod,
            "zpool": self._handle_zpool,
            "zfs": self._handle_zfs,
            "lsblk": self._handle_lsblk,
            "ping": self._handle_ping,
            "systemd-run": self._handle_systemd_run,
            "systemctl": self._handle_systemctl,
            "wg": self._handle_wg,
            "firewall-cmd": self._handle_firewall_cmd,
            "dnf": self._handle_pkg_mgr,
            "yum": self._handle_pkg_mgr,
            "apt-get": self._handle_pkg_mgr,
            "apt": self._handle_pkg_mgr,
            "rpm": self._handle_pkg_query,
            "dpkg": self._handle_pkg_query,
            "curl": self._handle_curl,
            "which": self._handle_which,
        }

        if prog in handler_map:
            rc, out, err = handler_map[prog](cmd)
            return self._mk_proc(cmd, rc, out, err, text_mode, check)

        return self._mk_proc(cmd, 0, "", "", text_mode, check)

    def _mk_proc(
        self,
        cmd: list[str],
        rc: int,
        out: str,
        err: str,
        text_mode: bool,
        check: bool,
    ) -> subprocess.CompletedProcess:
        stdout_val: Any = out if text_mode else out.encode("utf-8")
        stderr_val: Any = err if text_mode else err.encode("utf-8")
        cp = subprocess.CompletedProcess(args=cmd, returncode=rc, stdout=stdout_val, stderr=stderr_val)
        if check and rc != 0:
            raise subprocess.CalledProcessError(rc, cmd, output=stdout_val, stderr=stderr_val)
        return cp

    def _finalize_proc(self, cp: subprocess.CompletedProcess, text_mode: bool, check: bool) -> subprocess.CompletedProcess:
        out = cp.stdout if isinstance(cp.stdout, str) else (cp.stdout or b"").decode("utf-8")
        err = cp.stderr if isinstance(cp.stderr, str) else (cp.stderr or b"").decode("utf-8")
        return self._mk_proc(list(cp.args), cp.returncode, out, err, text_mode, check)

    # --- Specific CLI command handlers ---

    def _record_chpasswd(self, cmd_text: str, input_data: Any) -> None:
        if isinstance(input_data, (bytes, bytearray)):
            decoded = input_data.decode("utf-8", errors="replace")
        elif input_data is not None:
            decoded = str(input_data)
        else:
            decoded = cmd_text
        if decoded not in self.chpasswd_inputs:
            self.chpasswd_inputs.append(decoded)

    def _populate_synced_realm_entities(self, realm: str) -> None:
        for grp in self.simulated_ldap_synced_groups:
            gid = f"{grp}-{realm}"
            if not any(g.get("groupid") == gid for g in self.pve_groups):
                self.pve_groups.append({"groupid": gid, "comment": f"Synced from {realm}"})
        for usr in self.simulated_ldap_synced_users:
            uid = usr if "@" in usr else f"{usr}@{realm}"
            if not any(u.get("userid") == uid for u in self.pve_users):
                self.pve_users.append({"userid": uid, "enable": 1})

    def _handle_podman(self, cmd: list[str], input_data: Any = None) -> tuple[int, str, str]:
        if len(cmd) < 2:
            return 0, "", ""
        sub = cmd[1]
        if sub == "exec":
            i = 2
            while i < len(cmd) and cmd[i].startswith("-"):
                if cmd[i] in ("-e", "--env", "-u", "--user", "-w", "--workdir") and i + 1 < len(cmd):
                    i += 2
                else:
                    i += 1
            if i + 1 < len(cmd):
                inner = cmd[i + 1 :]
                if not self.pve_container_running:
                    return 125, "", "Error: container is not running\n"
                inner_prog = PurePosixPath(inner[0].replace("\\", "/")).name
                if inner_prog in ("sh", "bash") and len(inner) >= 3 and inner[1] == "-c":
                    if "chpasswd" in inner[2]:
                        self._record_chpasswd(inner[2], input_data)
                        return 0, "", ""
                    inner = shlex.split(inner[2], posix=True)
                    inner_prog = PurePosixPath(inner[0].replace("\\", "/")).name if inner else ""
                if inner_prog == "chpasswd":
                    self._record_chpasswd(" ".join(inner), input_data)
                    return 0, "", ""
                if inner_prog == "pvesh":
                    return self._handle_pvesh(inner)
                if inner_prog == "pveum":
                    return self._handle_pveum(inner, input_data=input_data)
                if inner_prog == "pvecm":
                    return self._handle_pvecm(inner)
                if inner_prog == "pvesm":
                    return self._handle_pvesm(inner)
            return (0, "", "") if self.pve_container_running else (125, "", "Error: container not running\n")
        if sub == "network":
            if "reload" in cmd:
                self.podman_network_reloads.append(list(cmd))
                self.events.append(("podman.network.reload", list(cmd)))
                return 0, f"{os.environ.get('MODULE_ID', 'proxmox1')}-pve\n", ""
            if "inspect" in cmd:
                return (
                    0,
                    json.dumps([{"name": "podman", "subnets": [{"subnet": "10.88.0.0/16", "gateway": "10.88.0.1"}]}]),
                    "",
                )
            return 0, "", ""
        if sub == "inspect":
            if not self.pve_container_running:
                return 1, "[]\n", "Error: no such container\n"
            if "-f" in cmd or "--format" in cmd:
                fmt_idx = cmd.index("-f") if "-f" in cmd else cmd.index("--format")
                fmt_str = cmd[fmt_idx + 1] if fmt_idx + 1 < len(cmd) else ""
                if "IPAddress" in fmt_str and "Prefix" in fmt_str:
                    return 0, "10.88.0.2/16\n", ""
                if "IPAddress" in fmt_str:
                    return 0, "10.88.0.2\n", ""
                if "Gateway" in fmt_str:
                    return 0, "10.88.0.1\n", ""
                if "Pid" in fmt_str:
                    return 0, "4242\n", ""
                return 0, "true\n", ""
            return (
                0,
                json.dumps(
                    [
                        {
                            "State": {"Running": True, "Status": "running", "Pid": 4242},
                            "NetworkSettings": {
                                "Gateway": "10.88.0.1",
                                "IPAddress": "10.88.0.2",
                                "IPPrefixLen": 16,
                                "Networks": {
                                    "podman": {
                                        "Gateway": "10.88.0.1",
                                        "IPAddress": "10.88.0.2",
                                        "IPPrefixLen": 16,
                                    }
                                },
                            },
                        }
                    ]
                ),
                "",
            )
        if sub == "ps":
            mod_id = os.environ.get("MODULE_ID", "proxmox1")
            out = f"{mod_id}-pve\n" if self.pve_container_running else ""
            return 0, out, ""
        return 0, "", ""

    def _handle_pvesh(self, cmd: list[str]) -> tuple[int, str, str]:
        rest = [t for t in cmd[1:] if t not in ("--noproxy", "--quiet")]
        verb = rest[0] if rest else "get"
        path = rest[1] if len(rest) > 1 else "/"
        if not path.startswith("/"):
            path = "/" + path
        extra = rest[2:]
        self.pvesh_calls.append((verb, path, extra))

        if (verb, path) in self.pvesh_custom:
            custom = self.pvesh_custom[(verb, path)]
            if callable(custom):
                return custom(cmd)
            return 0, json.dumps(custom), ""

        def _parse_kv(tokens: list[str]) -> dict[str, str]:
            kv: dict[str, str] = {}
            idx = 0
            while idx < len(tokens):
                tok = tokens[idx]
                if tok in ("--output-format", "-output-format") and idx + 1 < len(tokens):
                    idx += 2
                    continue
                if tok.startswith("-"):
                    k = tok.lstrip("-")
                    if "=" in k:
                        k, v = k.split("=", 1)
                        kv[k] = v
                        idx += 1
                    elif idx + 1 < len(tokens) and not tokens[idx + 1].startswith("-"):
                        kv[k] = tokens[idx + 1]
                        idx += 2
                    else:
                        kv[k] = "1"
                        idx += 1
                else:
                    idx += 1
            return kv

        opts = _parse_kv(extra)

        if path == "/cluster/backup":
            if verb == "get":
                return 0, json.dumps(self.pve_backup_jobs), ""
            if verb == "create":
                self.pve_backup_jobs.append(dict(opts))
                return 0, json.dumps({"status": "ok"}), ""

        if path == "/access/domains" or path.startswith("/access/domains/"):
            subpath = path.split("/access/domains/", 1)[1] if path.startswith("/access/domains/") else None
            if subpath and subpath.endswith("/sync"):
                realm_to_sync = subpath[: -len("/sync")]
                self.pve_realm_syncs.append({"realm": realm_to_sync, **opts})
                self._populate_synced_realm_entities(realm_to_sync)
                return 0, json.dumps("UPID:pve-node1:00001000:00000000:65000000:ldapsync:" + realm_to_sync + ":root@pam:"), ""
            realm_in_path = subpath
            if verb == "get":
                if realm_in_path:
                    for dom in self.pve_domains:
                        if dom.get("realm") == realm_in_path:
                            return 0, json.dumps(dom), ""
                    return 2, "", f"realm '{realm_in_path}' does not exist\n"
                return 0, json.dumps(self.pve_domains), ""
            if verb == "create":
                realm = realm_in_path or opts.get("realm", "ns8")
                if opts.get("type") == "ldap":
                    if "domain" in opts:
                        return 2, "", "400 Parameter verification failed.\ndomain: property is not defined in schema\n"
                    if not opts.get("base_dn") or not opts.get("user_attr"):
                        return 2, "", "400 Parameter verification failed.\nbase_dn/user_attr: property is missing\n"
                entry = {"realm": realm, **opts}
                self.pve_domains = [d for d in self.pve_domains if d.get("realm") != realm]
                self.pve_domains.append(entry)
                return 0, json.dumps(entry), ""
            if verb == "set":
                # Real Proxmox VE rejects mutating 'type' via pvesh set /access/domains/<realm>!
                if "type" in opts:
                    return 2, "", "400 Parameter verification failed.\ntype: property is not defined in schema\n"
                realm = realm_in_path or opts.get("realm", "ns8")
                prev = next((d for d in self.pve_domains if d.get("realm") == realm), {"realm": realm})
                if prev.get("type") == "ldap" and "domain" in opts:
                    return 2, "", "400 Parameter verification failed.\ndomain: property is not defined in schema\n"
                entry = {**prev, **opts, "realm": realm}
                self.pve_domains = [d for d in self.pve_domains if d.get("realm") != realm]
                self.pve_domains.append(entry)
                return 0, json.dumps(entry), ""
            if verb == "delete" and realm_in_path:
                self.pve_domains = [d for d in self.pve_domains if d.get("realm") != realm_in_path]
                return 0, json.dumps({"deleted": realm_in_path}), ""

        if path == "/access/users" or path.startswith("/access/users/"):
            uid_in_path = path.split("/access/users/", 1)[1] if path.startswith("/access/users/") else None
            if verb == "get":
                if uid_in_path:
                    for u in self.pve_users:
                        if u.get("userid") == uid_in_path:
                            return 0, json.dumps(u), ""
                    return 2, "", f"user '{uid_in_path}' does not exist\n"
                return 0, json.dumps(self.pve_users), ""
            if verb in ("create", "set"):
                uid = uid_in_path or opts.get("userid", "")
                entry = {"userid": uid, "enable": int(opts.get("enable", 1)), **opts}
                self.pve_users = [u for u in self.pve_users if u.get("userid") != uid]
                self.pve_users.append(entry)
                return 0, json.dumps(entry), ""
            if verb == "delete" and uid_in_path:
                self.pve_users = [u for u in self.pve_users if u.get("userid") != uid_in_path]
                return 0, json.dumps({}), ""

        if path == "/access/groups" or path.startswith("/access/groups/"):
            gid_in_path = path.split("/access/groups/", 1)[1] if path.startswith("/access/groups/") else None
            if verb == "get":
                if gid_in_path:
                    for g in self.pve_groups:
                        if g.get("groupid") == gid_in_path:
                            return 0, json.dumps(g), ""
                    return 2, "", f"group '{gid_in_path}' does not exist\n"
                return 0, json.dumps(self.pve_groups), ""
            if verb in ("create", "set"):
                gid = gid_in_path or opts.get("groupid", "")
                entry = {"groupid": gid, **opts}
                self.pve_groups = [g for g in self.pve_groups if g.get("groupid") != gid]
                self.pve_groups.append(entry)
                return 0, json.dumps(entry), ""

        if path == "/access/acl":
            if verb == "get":
                return 0, json.dumps(self.pve_acls), ""
            if verb in ("set", "create", "put"):
                acl_path = opts.get("path", "/")
                roles = [r.strip() for r in opts.get("roles", "Administrator").split(",") if r.strip()]
                users = [u.strip() for u in opts.get("users", "").split(",") if u.strip()]
                groups = [g.strip() for g in opts.get("groups", "").split(",") if g.strip()]
                is_del = str(opts.get("delete", "0")).lower() in ("1", "true")
                for r in roles:
                    for u in users:
                        self.pve_acls = [
                            a for a in self.pve_acls if not (a.get("path") == acl_path and a.get("ugid") == u and a.get("roleid") == r)
                        ]
                        if not is_del:
                            self.pve_acls.append({"path": acl_path, "ugid": u, "type": "user", "roleid": r, "propagate": 1})
                    for g in groups:
                        ugid = g.lstrip("@")
                        self.pve_acls = [
                            a for a in self.pve_acls if not (a.get("path") == acl_path and a.get("ugid") == ugid and a.get("roleid") == r)
                        ]
                        if not is_del:
                            self.pve_acls.append({"path": acl_path, "ugid": ugid, "type": "group", "roleid": r, "propagate": 1})
                return 0, json.dumps({}), ""

        if path == "/access/ticket" and verb == "create":
            raw_username = opts.get("username", "")
            realm_opt = opts.get("realm", "")
            full_uid = f"{raw_username}@{realm_opt}" if realm_opt else raw_username
            realm_key = full_uid.split("@", 1)[1] if "@" in full_uid else "pam"
            dom_cfg = next((d for d in self.pve_domains if d.get("realm") == realm_key), {})
            case_sensitive = str(dom_cfg.get("case-sensitive", "1")).lower() not in ("0", "false")
            if not case_sensitive:
                matches = [
                    str(u.get("userid"))
                    for u in self.pve_users
                    if str(u.get("userid", "")).lower() == full_uid.lower()
                ]
                if len(matches) > 1:
                    return (
                        2,
                        "",
                        f"401 authentication failure: ambiguous case insensitive match of username '{full_uid}', cannot safely grant access!\n",
                    )
            else:
                matches = [str(u.get("userid")) for u in self.pve_users if u.get("userid") == full_uid]
            if not matches:
                return 2, "", f"401 authentication failure: no such user ('{full_uid}')\n"
            canonical_uid = matches[0]
            user_obj = next(u for u in self.pve_users if u.get("userid") == canonical_uid)
            if str(user_obj.get("enable", 1)) in ("0", "false", "False"):
                return 2, "", f"401 authentication failure: user '{canonical_uid}' is disabled\n"
            return (
                0,
                json.dumps(
                    {
                        "username": canonical_uid,
                        "ticket": f"PVE:{canonical_uid}:6B149180::mock",
                        "CSRFPreventionToken": "6B149180:mockcsrf",
                    }
                ),
                "",
            )

        if path == "/storage" or path.startswith("/storage/"):
            st_name = path.split("/storage/", 1)[1] if path.startswith("/storage/") else opts.get("storage", "")
            if verb == "get":
                if path.startswith("/storage/"):
                    for st in self.pve_storages:
                        if st.get("storage") == st_name:
                            return 0, json.dumps(st), ""
                    return 2, "", f"storage '{st_name}' does not exist\n"
                return 0, json.dumps(self.pve_storages), ""
            if verb in ("create", "set"):
                entry = {"storage": st_name, **opts}
                self.pve_storages = [s for s in self.pve_storages if s.get("storage") != st_name]
                self.pve_storages.append(entry)
                return 0, json.dumps(entry), ""

        if path == "/version":
            return 0, json.dumps({"version": "9.3.0", "release": "9.3"}), ""
        if path == "/cluster/status":
            return 0, json.dumps([{"type": "node", "name": os.environ.get("PVE_HOSTNAME", "pve-node1"), "online": 1}]), ""
        if path == "/nodes":
            return 0, json.dumps([{"node": os.environ.get("PVE_HOSTNAME", "pve-node1"), "status": "online"}]), ""

        return 0, json.dumps({}), ""

    def _handle_pveum(self, cmd: list[str], input_data: Any = None) -> tuple[int, str, str]:
        if len(cmd) < 2:
            return 0, "", ""
        sub = cmd[1]
        sub2 = cmd[2] if len(cmd) > 2 else ""
        if sub == "user":
            if sub2 in ("add", "modify") and len(cmd) > 3:
                uid = cmd[3]
                self.pve_users = [u for u in self.pve_users if u.get("userid") != uid]
                self.pve_users.append({"userid": uid, "enable": 1})
                return 0, "", ""
            if sub2 == "delete" and len(cmd) > 3:
                self.pve_users = [u for u in self.pve_users if u.get("userid") != cmd[3]]
                return 0, "", ""
            if sub2 == "list":
                return 0, json.dumps(self.pve_users), ""
        if sub == "group":
            if sub2 in ("add", "modify") and len(cmd) > 3:
                gid = cmd[3]
                self.pve_groups = [g for g in self.pve_groups if g.get("groupid") != gid]
                self.pve_groups.append({"groupid": gid})
                return 0, "", ""
            if sub2 == "list":
                return 0, json.dumps(self.pve_groups), ""
        if sub == "acl":
            if sub2 in ("modify", "delete") and len(cmd) > 3:
                acl_path = cmd[3]
                users: list[str] = []
                groups: list[str] = []
                roles: list[str] = ["Administrator"]
                is_del = sub2 == "delete" or "-delete" in cmd or "--delete" in cmd
                idx = 4
                while idx < len(cmd):
                    tok = cmd[idx]
                    if tok in ("-user", "--user", "-users", "--users") and idx + 1 < len(cmd):
                        users.extend(x.strip() for x in cmd[idx + 1].split(",") if x.strip())
                        idx += 2
                    elif tok in ("-group", "--group", "-groups", "--groups") and idx + 1 < len(cmd):
                        groups.extend(x.strip().lstrip("@") for x in cmd[idx + 1].split(",") if x.strip())
                        idx += 2
                    elif tok in ("-role", "--role", "-roles", "--roles") and idx + 1 < len(cmd):
                        roles = [x.strip() for x in cmd[idx + 1].split(",") if x.strip()]
                        idx += 2
                    else:
                        idx += 1
                for r in roles:
                    for u in users:
                        self.pve_acls = [
                            a for a in self.pve_acls if not (a.get("path") == acl_path and a.get("ugid") == u and a.get("roleid") == r)
                        ]
                        if not is_del:
                            self.pve_acls.append({"path": acl_path, "ugid": u, "type": "user", "roleid": r, "propagate": 1})
                    for g in groups:
                        self.pve_acls = [
                            a for a in self.pve_acls if not (a.get("path") == acl_path and a.get("ugid") == g and a.get("roleid") == r)
                        ]
                        if not is_del:
                            self.pve_acls.append({"path": acl_path, "ugid": g, "type": "group", "roleid": r, "propagate": 1})
                return 0, "", ""
            if sub2 == "list":
                return 0, json.dumps(self.pve_acls), ""
        if sub == "realm" and sub2 == "sync" and len(cmd) > 3:
            realm_to_sync = cmd[3]
            self.pve_realm_syncs.append({"realm": realm_to_sync})
            self._populate_synced_realm_entities(realm_to_sync)
            return 0, "", ""
        if sub == "passwd" and len(cmd) > 2:
            self._record_chpasswd(" ".join(cmd), input_data)
            return 0, "", ""
        return 0, "", ""

    def _handle_pvecm(self, cmd: list[str]) -> tuple[int, str, str]:
        self.pvecm_calls.append(list(cmd))
        if len(cmd) >= 2 and cmd[1] == "status":
            return 0, "Cluster information\n-------------------\nName: ns8-pve\nQuorum: Yes\n", ""
        return 0, "Successfully configured cluster.\n", ""

    def _handle_pvesm(self, cmd: list[str]) -> tuple[int, str, str]:
        if len(cmd) >= 4 and cmd[1] == "add":
            stype, sname = cmd[2], cmd[3]
            self.pve_storages = [s for s in self.pve_storages if s.get("storage") != sname]
            self.pve_storages.append({"storage": sname, "type": stype})
        return 0, "", ""

    def _handle_nmcli(self, cmd: list[str]) -> tuple[int, str, str]:
        self.nmcli_calls.append(list(cmd))
        joined = " ".join(cmd)
        if "connection" in cmd and "show" in cmd:
            if "-t" in cmd or "--terse" in cmd:
                lines = [
                    f"{c['name']}:{c['uuid']}:{c['type']}:{c['device']}"
                    for c in self.nm_connections
                ]
                return 0, "\n".join(lines) + "\n", ""
            lines = ["NAME  UUID  TYPE  DEVICE"] + [
                f"{c['name']}  {c['uuid']}  {c['type']}  {c['device']}"
                for c in self.nm_connections
            ]
            return 0, "\n".join(lines) + "\n", ""
        if "connection" in cmd and "add" in cmd:
            con_name = "br-pve0"
            ifname = "br-pve0"
            con_type = "bridge"
            for idx, tok in enumerate(cmd):
                if tok in ("con-name", "connection.id") and idx + 1 < len(cmd):
                    con_name = cmd[idx + 1]
                elif tok in ("ifname", "connection.interface-name") and idx + 1 < len(cmd):
                    ifname = cmd[idx + 1]
                elif tok == "type" and idx + 1 < len(cmd):
                    con_type = cmd[idx + 1]
            self.nm_connections.append(
                {"name": con_name, "uuid": f"uuid-{con_name}", "type": con_type, "device": ifname}
            )
            if con_type == "bridge" and not any(i["ifname"] == ifname for i in self.host_interfaces):
                self.host_interfaces.append(
                    {
                        "ifindex": len(self.host_interfaces) + 1,
                        "ifname": ifname,
                        "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
                        "operstate": "UP",
                        "link_type": "ether",
                        "address": "52:54:00:12:34:56",
                        "addr_info": [{"family": "inet", "local": "192.168.10.15", "prefixlen": 24}],
                    }
                )
                self._sync_sys_class_net()
            return 0, f"Connection '{con_name}' successfully added.\n", ""
        if "connection" in cmd and "delete" in cmd:
            target = cmd[-1]
            self.nm_connections = [c for c in self.nm_connections if c["name"] != target and c["device"] != target]
            self.host_interfaces = [
                i for i in self.host_interfaces if i["ifname"] != target or target in ("eth0", "eth1", "lo", "wg0")
            ]
            return 0, f"Connection '{target}' successfully deleted.\n", ""
        if "device" in joined and "status" in joined:
            return 0, "eth0:ethernet:connected:System eth0\neth1:ethernet:connected:System eth1\n", ""
        return 0, "", ""

    def _handle_ip(self, cmd: list[str]) -> tuple[int, str, str]:
        is_json = "-j" in cmd or "-json" in cmd or "--json" in cmd
        non_flags = [t for t in cmd[1:] if not t.startswith("-")]
        obj = non_flags[0] if non_flags else "addr"
        sub = non_flags[1] if len(non_flags) > 1 else "show"

        if obj in ("route", "r"):
            routes = [
                {"dst": "default", "gateway": self.default_gw_ip, "dev": self.default_gw_dev, "prefsrc": "192.168.10.15"},
                {"dst": "192.168.10.0/24", "dev": self.default_gw_dev, "prefsrc": "192.168.10.15"},
                {"dst": "10.5.4.0/24", "dev": "wg0", "prefsrc": "10.5.4.1"},
            ]
            if is_json:
                return 0, json.dumps(routes), ""
            text = (
                f"default via {self.default_gw_ip} dev {self.default_gw_dev} proto dhcp src 192.168.10.15 metric 100\n"
                "10.5.4.0/24 dev wg0 proto kernel scope link src 10.5.4.1\n"
            )
            return 0, text, ""

        if obj in ("addr", "address", "a", "link", "l"):
            if sub in ("add", "set", "del", "delete"):
                if obj in ("link", "l") and sub == "add" and "bridge" in cmd:
                    bname = "br-pve0"
                    for i, tok in enumerate(cmd):
                        if tok == "name" and i + 1 < len(cmd):
                            bname = cmd[i + 1]
                    if not any(x["ifname"] == bname for x in self.host_interfaces):
                        self.host_interfaces.append(
                            {
                                "ifindex": len(self.host_interfaces) + 1,
                                "ifname": bname,
                                "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
                                "operstate": "UP",
                                "link_type": "ether",
                                "address": "52:54:00:12:34:56",
                                "addr_info": [{"family": "inet", "local": "192.168.10.15", "prefixlen": 24}],
                            }
                        )
                        self._sync_sys_class_net()
                return 0, "", ""

            target_dev = None
            if len(non_flags) >= 3:
                target_dev = non_flags[3] if non_flags[2] == "dev" and len(non_flags) >= 4 else non_flags[2]
            ifaces = [i for i in self.host_interfaces if target_dev is None or i["ifname"] == target_dev]
            if target_dev and not ifaces:
                return 1, "", f'Device "{target_dev}" does not exist.\n'
            if is_json:
                return 0, json.dumps(ifaces), ""
            lines = []
            for iface in ifaces:
                lines.append(
                    f"{iface['ifindex']}: {iface['ifname']}: <{','.join(iface['flags'])}> state {iface['operstate']}"
                )
                lines.append(f"    link/{iface['link_type']} {iface['address']}")
                for ai in iface.get("addr_info", []):
                    lines.append(f"    {ai['family']} {ai['local']}/{ai['prefixlen']} scope global {iface['ifname']}")
            return 0, "\n".join(lines) + "\n", ""

        return 0, "[]" if is_json else "", ""

    def _handle_mokutil(self, cmd: list[str]) -> tuple[int, str, str]:
        if "--sb-state" in cmd:
            if self.secure_boot_enabled:
                return 0, "SecureBoot enabled\n", ""
            return 0, "SecureBoot disabled\n", ""
        return 0, "", ""

    def _handle_modprobe(self, cmd: list[str]) -> tuple[int, str, str]:
        if "zfs" in cmd:
            if self.secure_boot_enabled and not self.zfs_module_signed and not self.zfs_module_loaded:
                return 1, "", "modprobe: ERROR: could not insert 'zfs': Key was rejected by service\n"
            if "-n" not in cmd and "--dry-run" not in cmd and "-r" not in cmd:
                self.set_zfs_state(
                    installed=True,
                    loaded=True,
                    dev_zfs=True,
                    signed=self.zfs_module_signed,
                )
        return 0, "", ""

    def _handle_modinfo(self, cmd: list[str]) -> tuple[int, str, str]:
        if not self.zfs_installed and not self.zfs_module_loaded and not self.zfs_module_signed:
            return 1, "", "modinfo: ERROR: Module zfs not found.\n"
        if "-F" in cmd and "signer" in cmd:
            return (0, "OS Kernel Module Signing Key\n", "") if self.zfs_module_signed else (0, "", "")
        return 0, "filename:       /lib/modules/zfs.ko\n", ""

    def _handle_lsmod(self, cmd: list[str]) -> tuple[int, str, str]:
        lines = ["Module                  Size  Used by", "kvm                  1142784  0"]
        if self.zfs_module_loaded:
            lines.append("zfs                  4505600  0")
        return 0, "\n".join(lines) + "\n", ""

    def _handle_zpool(self, cmd: list[str]) -> tuple[int, str, str]:
        if not self.zfs_installed:
            return 127, "", "zpool: command not found\n"
        if len(cmd) < 2:
            return 0, "", ""
        sub = cmd[1]
        if sub == "version":
            return 0, "zfs-2.2.6-1\nzfs-kmod-2.2.6-1\n", ""
        if sub == "list":
            if not self.zfs_pools:
                if "-H" in cmd:
                    return 0, "", ""
                return 0, "no pools available\n", ""
            cols = ["name", "size", "alloc", "free", "health"]
            for i, tok in enumerate(cmd):
                if tok == "-o" and i + 1 < len(cmd):
                    cols = [c.strip().lower() for c in cmd[i + 1].split(",")]
            rows = []
            if "-H" not in cmd:
                rows.append("\t".join(c.upper() for c in cols))
            for pool in self.zfs_pools:
                vals = [str(pool.get(c, "-")) for c in cols]
                rows.append("\t".join(vals))
            return 0, "\n".join(rows) + "\n", ""
        if sub in ("create", "import"):
            positional: list[str] = []
            idx = 2
            opts_with_arg = {"-o", "-O", "-m", "-R", "-t", "-c", "-d", "-T"}
            while idx < len(cmd):
                tok = cmd[idx]
                if tok in opts_with_arg:
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                positional.append(tok)
                idx += 1
            if sub == "create":
                pool_name = positional[0] if positional else "tank"
                self.zfs_pools = [p for p in self.zfs_pools if p.get("name") != pool_name]
                self.zfs_pools.append(
                    {"name": pool_name, "size": "500G", "alloc": "1M", "free": "499G", "cap": "0%", "health": "ONLINE"}
                )
            elif sub == "import" and positional:
                pool_name = positional[0]
                if not any(p.get("name") == pool_name for p in self.zfs_pools):
                    self.zfs_pools.append(
                        {"name": pool_name, "size": "1T", "alloc": "10G", "free": "990G", "cap": "1%", "health": "ONLINE"}
                    )
            return 0, "", ""
        return 0, "", ""

    def _handle_zfs(self, cmd: list[str]) -> tuple[int, str, str]:
        if not self.zfs_installed:
            return 127, "", "zfs: command not found\n"
        return 0, "", ""

    def _handle_lsblk(self, cmd: list[str]) -> tuple[int, str, str]:
        if "-J" in cmd or "--json" in cmd:
            return 0, json.dumps({"blockdevices": self.available_disks}), ""
        lines = [f"{d['name']} {d['size']} {d.get('model', 'DISK')} {d.get('type', 'disk')}" for d in self.available_disks]
        return 0, "\n".join(lines) + "\n", ""

    def _handle_ping(self, cmd: list[str]) -> tuple[int, str, str]:
        target = cmd[-1]
        for idx, tok in enumerate(cmd[1:], start=1):
            if tok.startswith("-"):
                continue
            prev = cmd[idx - 1]
            if prev in ("-c", "-W", "-w", "-i", "-I", "-s", "-t") and tok.replace(".", "", 1).isdigit() and tok.count(".") < 3:
                continue
            target = tok
        rtt = self.ping_rtt_ms.get(target, 1.5)
        if rtt is None:
            return (
                1,
                f"PING {target} ({target}) 56(84) bytes of data.\n--- {target} ping statistics ---\n3 packets transmitted, 0 received, 100% packet loss\n",
                "",
            )
        out = (
            f"PING {target} ({target}) 56(84) bytes of data.\n"
            f"64 bytes from {target}: icmp_seq=1 ttl=64 time={rtt:.2f} ms\n"
            f"64 bytes from {target}: icmp_seq=2 ttl=64 time={rtt:.2f} ms\n"
            f"\n--- {target} ping statistics ---\n"
            f"2 packets transmitted, 2 received, 0% packet loss, time 1001ms\n"
            f"rtt min/avg/max/mdev = {rtt:.3f}/{rtt:.3f}/{rtt:.3f}/0.010 ms\n"
        )
        return 0, out, ""

    def _handle_systemd_run(self, cmd: list[str]) -> tuple[int, str, str]:
        unit_name = "ns8-pve-bridge-rollback"
        on_active = "60s"
        for i, tok in enumerate(cmd):
            if tok.startswith("--unit="):
                unit_name = tok.split("=", 1)[1]
            elif tok == "--unit" and i + 1 < len(cmd):
                unit_name = cmd[i + 1]
            elif tok.startswith("--on-active="):
                on_active = tok.split("=", 1)[1]
            elif tok == "--on-active" and i + 1 < len(cmd):
                on_active = cmd[i + 1]
        base_unit = re.sub(r"\.(timer|service)$", "", unit_name)
        self.transient_timers[base_unit] = {"unit": unit_name, "on_active": on_active, "cmd": list(cmd)}
        return 0, f"Running timer as unit: {base_unit}.timer\n", ""

    def _handle_systemctl(self, cmd: list[str]) -> tuple[int, str, str]:
        self.systemctl_calls.append(list(cmd))
        non_flags = [t for t in cmd[1:] if not t.startswith("-")]
        verb = non_flags[0] if non_flags else ""
        units = non_flags[1:] if len(non_flags) > 1 else []

        if verb in ("start", "restart", "reload-or-restart") or (verb == "enable" and "--now" in cmd):
            if self.dirty_keys:
                self.unflushed_before_service_start.append((list(cmd), set(self.dirty_keys)))
            if any("proxmox-ve" in u for u in units):
                self.pve_service_active = True
                self.pve_container_running = True

        if verb in ("stop", "disable", "reset-failed", "kill"):
            for u in units:
                base = re.sub(r"\.(timer|service)$", "", u)
                if "rollback" in base:
                    if verb in ("stop", "disable", "kill"):
                        self.cancelled_timers.append(u)
                        self.transient_timers.pop(base, None)
                if "proxmox-ve" in base and verb == "stop":
                    self.pve_service_active = False
                    self.pve_container_running = False

        if verb == "is-active":
            u = units[0] if units else ""
            base = re.sub(r"\.(timer|service)$", "", u)
            if "rollback" in base:
                active = base in self.transient_timers
                return (0, "active\n", "") if active else (3, "inactive\n", "")
            if "proxmox-ve" in base:
                return (0, "active\n", "") if self.pve_service_active else (3, "inactive\n", "")
            return 0, "active\n", ""

        return 0, "", ""

    def _handle_wg(self, cmd: list[str]) -> tuple[int, str, str]:
        if "dump" in cmd:
            lines = ["local-privkey\tlocal-pubkey\t55820\toff"]
            for p in self.wg_peers:
                lines.append(
                    f"{p.get('public_key', 'peerkey')}\t(none)\t{p.get('endpoint', '192.168.10.16:55820')}\t"
                    f"{p['wg_ip']}/32\t1700000000\t1024\t2048\t25"
                )
            return 0, "\n".join(lines) + "\n", ""
        lines = ["interface: wg0", "  public key: local-pubkey", "  listening port: 55820"]
        for p in self.wg_peers:
            lines.extend(
                [
                    f"peer: {p.get('public_key', 'peerkey')}",
                    f"  endpoint: {p.get('endpoint', '192.168.10.16:55820')}",
                    f"  allowed ips: {p['wg_ip']}/32",
                ]
            )
        return 0, "\n".join(lines) + "\n", ""

    def _handle_firewall_cmd(self, cmd: list[str]) -> tuple[int, str, str]:
        self.firewall_calls.append(list(cmd))
        for idx, tok in enumerate(cmd):
            if tok.startswith("--query-source="):
                src = tok.split("=", 1)[1]
                return (0, "yes\n", "") if src in self.trusted_sources else (1, "no\n", "")
            if tok == "--query-source" and idx + 1 < len(cmd):
                src = cmd[idx + 1]
                return (0, "yes\n", "") if src in self.trusted_sources else (1, "no\n", "")
            if tok.startswith("--add-source="):
                self.trusted_sources.add(tok.split("=", 1)[1])
            elif tok == "--add-source" and idx + 1 < len(cmd):
                self.trusted_sources.add(cmd[idx + 1])
            elif tok.startswith("--remove-source="):
                self.trusted_sources.discard(tok.split("=", 1)[1])
            elif tok == "--remove-source" and idx + 1 < len(cmd):
                self.trusted_sources.discard(cmd[idx + 1])
            elif tok.startswith("--add-rich-rule="):
                rule = tok.split("=", 1)[1]
                if rule not in self.rich_rules:
                    self.rich_rules.append(rule)
            elif tok == "--add-rich-rule" and idx + 1 < len(cmd):
                if cmd[idx + 1] not in self.rich_rules:
                    self.rich_rules.append(cmd[idx + 1])
            elif tok.startswith("--remove-rich-rule="):
                rule = tok.split("=", 1)[1]
                if rule in self.rich_rules:
                    self.rich_rules.remove(rule)
            elif tok == "--remove-rich-rule" and idx + 1 < len(cmd):
                if cmd[idx + 1] in self.rich_rules:
                    self.rich_rules.remove(cmd[idx + 1])
        return 0, "success\n", ""

    def _handle_pkg_mgr(self, cmd: list[str]) -> tuple[int, str, str]:
        self.package_manager_calls.append(list(cmd))
        joined = " ".join(cmd).lower()
        if "install" in cmd and "zfs" in joined:
            self.zfs_installed = True
            self.available_binaries.update({"zpool", "zfs"})
        return 0, "Complete!\n", ""

    def _handle_pkg_query(self, cmd: list[str]) -> tuple[int, str, str]:
        joined = " ".join(cmd).lower()
        if "zfs" in joined:
            return (0, "zfs installed\n", "") if self.zfs_installed else (1, "", "package zfs is not installed\n")
        return 0, "installed\n", ""

    def _handle_curl(self, cmd: list[str]) -> tuple[int, str, str]:
        if not self.pve_container_running or not self.pve_https_reachable:
            return 28, "", "curl: (28) Operation timed out\n"
        return 0, json.dumps({"data": {"version": "9.3.1", "release": "9.3"}}), ""

    def _handle_which(self, cmd: list[str]) -> tuple[int, str, str]:
        name = cmd[-1] if len(cmd) > 1 else ""
        if name in self.available_binaries:
            return 0, f"/usr/sbin/{name}\n", ""
        return 1, "", ""

    # ------------------------------------------------------------------
    # Patching Installation
    # ------------------------------------------------------------------

    def _install_patches(self) -> None:
        agent_mod, tasks_mod, ldapproxy_mod, ldapclient_mod = self._build_agent_modules()
        self.monkeypatch.setitem(sys.modules, "agent", agent_mod)
        self.monkeypatch.setitem(sys.modules, "agent.tasks", tasks_mod)
        self.monkeypatch.setitem(sys.modules, "agent.ldapproxy", ldapproxy_mod)
        self.monkeypatch.setitem(sys.modules, "agent.ldapclient", ldapclient_mod)

        bin_str = str(IMAGEROOOT_BIN)
        if bin_str not in sys.path:
            self.monkeypatch.syspath_prepend(bin_str)

        harness = self

        def fake_run(args: Any, *popenargs: Any, **kwargs: Any) -> subprocess.CompletedProcess:
            check = bool(kwargs.pop("check", False))
            input_data = kwargs.pop("input", None)
            text_mode = bool(kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding"))
            return harness._dispatch_command(args, check=check, text_mode=text_mode, input_data=input_data, **kwargs)

        def fake_check_output(args: Any, *popenargs: Any, **kwargs: Any) -> Any:
            text_mode = bool(kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding"))
            cp = harness._dispatch_command(args, check=True, text_mode=text_mode, **kwargs)
            return cp.stdout

        def fake_check_call(args: Any, *popenargs: Any, **kwargs: Any) -> int:
            cp = harness._dispatch_command(args, check=True, text_mode=True, **kwargs)
            return cp.returncode

        def fake_call(args: Any, *popenargs: Any, **kwargs: Any) -> int:
            cp = harness._dispatch_command(args, check=False, text_mode=True, **kwargs)
            return cp.returncode

        class FakePopen:
            def __init__(self, args: Any, **kwargs: Any) -> None:
                text_mode = bool(kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding"))
                cp = harness._dispatch_command(args, check=False, text_mode=text_mode, **kwargs)
                self.args = cp.args
                self.returncode = cp.returncode
                self._stdout = cp.stdout
                self._stderr = cp.stderr
                self.stdout = io.StringIO(cp.stdout) if text_mode else io.BytesIO(cp.stdout)
                self.stderr = io.StringIO(cp.stderr) if text_mode else io.BytesIO(cp.stderr)
                self.pid = 42424

            def communicate(self, input: Any = None, timeout: float | None = None) -> tuple[Any, Any]:
                if input is not None and any("chpasswd" in str(a) for a in self.args):
                    harness._record_chpasswd(" ".join(str(a) for a in self.args), input)
                return self._stdout, self._stderr

            def wait(self, timeout: float | None = None) -> int:
                return self.returncode

            def poll(self) -> int:
                return self.returncode

            def __enter__(self) -> "FakePopen":
                return self

            def __exit__(self, *exc: Any) -> None:
                pass

        self.monkeypatch.setattr(subprocess, "run", fake_run)
        self.monkeypatch.setattr(subprocess, "check_output", fake_check_output)
        self.monkeypatch.setattr(subprocess, "check_call", fake_check_call)
        self.monkeypatch.setattr(subprocess, "call", fake_call)
        self.monkeypatch.setattr(subprocess, "Popen", FakePopen)
        self.monkeypatch.setattr(time, "sleep", lambda secs: harness.sleep_calls.append(float(secs)))

        orig_urlopen = urllib.request.urlopen

        class _MockHttpResp:
            status = 200

            def __init__(self, body: bytes) -> None:
                self._body = body

            def read(self) -> bytes:
                return self._body

            def getcode(self) -> int:
                return 200

            def __enter__(self) -> "_MockHttpResp":
                return self

            def __exit__(self, *exc: Any) -> None:
                pass

        def fake_urlopen(url: Any, *args: Any, **kwargs: Any) -> Any:
            target_url = url.full_url if hasattr(url, "full_url") else str(url)
            if any(host in target_url for host in ("127.0.0.1", "10.5.4.", "10.254.239.")):
                if not harness.pve_container_running or not harness.pve_https_reachable:
                    raise urllib.error.URLError("Connection timed out")
                return _MockHttpResp(json.dumps({"data": {"version": "9.3.1", "release": "9.3"}}).encode("utf-8"))
            return orig_urlopen(url, *args, **kwargs)

        self.monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

        orig_which = shutil.which

        def fake_which(cmd: str, mode: int = os.F_OK | os.X_OK, path: str | None = None) -> str | None:
            base = PurePosixPath(str(cmd).replace("\\", "/")).name
            if base in harness.available_binaries:
                return f"/usr/sbin/{base}"
            if base in ("zpool", "zfs", "mokutil", "nmcli", "dnf", "yum", "apt-get", "apt"):
                return None
            return orig_which(cmd, mode=mode, path=path)

        self.monkeypatch.setattr(shutil, "which", fake_which)

        orig_open = builtins.open
        orig_io_open = io.open
        orig_exists = os.path.exists
        orig_isfile = os.path.isfile
        orig_isdir = os.path.isdir
        orig_lexists = os.path.lexists
        orig_makedirs = os.makedirs
        orig_mkdir = os.mkdir
        orig_listdir = os.listdir
        orig_scandir = os.scandir
        orig_stat = os.stat
        orig_access = os.access
        orig_glob = glob_mod.glob

        self.monkeypatch.setattr(builtins, "open", lambda file, *a, **kw: orig_open(harness._translate_linux_path(file), *a, **kw))
        self.monkeypatch.setattr(io, "open", lambda file, *a, **kw: orig_io_open(harness._translate_linux_path(file), *a, **kw))
        self.monkeypatch.setattr(os.path, "exists", lambda p: orig_exists(harness._translate_linux_path(p)))
        self.monkeypatch.setattr(os.path, "isfile", lambda p: orig_isfile(harness._translate_linux_path(p)))
        self.monkeypatch.setattr(os.path, "isdir", lambda p: orig_isdir(harness._translate_linux_path(p)))
        self.monkeypatch.setattr(os.path, "lexists", lambda p: orig_lexists(harness._translate_linux_path(p)))
        self.monkeypatch.setattr(os, "makedirs", lambda name, *a, **kw: orig_makedirs(harness._translate_linux_path(name), *a, **kw))
        self.monkeypatch.setattr(os, "mkdir", lambda path, *a, **kw: orig_mkdir(harness._translate_linux_path(path), *a, **kw))
        self.monkeypatch.setattr(os, "listdir", lambda path=".": orig_listdir(harness._translate_linux_path(path)))
        self.monkeypatch.setattr(os, "scandir", lambda path=".": orig_scandir(harness._translate_linux_path(path)))
        self.monkeypatch.setattr(os, "stat", lambda path, *a, **kw: orig_stat(harness._translate_linux_path(path), *a, **kw))
        self.monkeypatch.setattr(os, "access", lambda path, mode, *a, **kw: orig_access(harness._translate_linux_path(path), mode, *a, **kw))
        self.monkeypatch.setattr(glob_mod, "glob", lambda pathname, *a, **kw: orig_glob(harness._translate_linux_path(pathname), *a, **kw))

        orig_p_exists = pathlib.Path.exists
        orig_p_is_file = pathlib.Path.is_file
        orig_p_is_dir = pathlib.Path.is_dir
        orig_p_is_char = pathlib.Path.is_char_device
        orig_p_read_text = pathlib.Path.read_text
        orig_p_read_bytes = pathlib.Path.read_bytes
        orig_p_write_text = pathlib.Path.write_text
        orig_p_write_bytes = pathlib.Path.write_bytes
        orig_p_open = pathlib.Path.open
        orig_p_mkdir = pathlib.Path.mkdir
        orig_p_glob = pathlib.Path.glob
        orig_p_iterdir = pathlib.Path.iterdir

        def _tp(self_path: pathlib.Path) -> pathlib.Path:
            res = harness._translate_linux_path(self_path)
            return res if isinstance(res, pathlib.Path) else pathlib.Path(res)

        def _fake_is_char(self_path: pathlib.Path) -> bool:
            norm = str(self_path).replace("\\", "/")
            if re.match(r"^(?:[A-Za-z]:)?/dev/", norm):
                return orig_p_exists(_tp(self_path))
            return orig_p_is_char(self_path)

        self.monkeypatch.setattr(pathlib.Path, "exists", lambda self: orig_p_exists(_tp(self)))
        self.monkeypatch.setattr(pathlib.Path, "is_file", lambda self: orig_p_is_file(_tp(self)))
        self.monkeypatch.setattr(pathlib.Path, "is_dir", lambda self: orig_p_is_dir(_tp(self)))
        self.monkeypatch.setattr(pathlib.Path, "is_char_device", _fake_is_char)
        self.monkeypatch.setattr(pathlib.Path, "read_text", lambda self, *a, **kw: orig_p_read_text(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "read_bytes", lambda self, *a, **kw: orig_p_read_bytes(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "write_text", lambda self, *a, **kw: orig_p_write_text(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "write_bytes", lambda self, *a, **kw: orig_p_write_bytes(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "open", lambda self, *a, **kw: orig_p_open(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "mkdir", lambda self, *a, **kw: orig_p_mkdir(_tp(self), *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "glob", lambda self, pat, *a, **kw: orig_p_glob(_tp(self), pat, *a, **kw))
        self.monkeypatch.setattr(pathlib.Path, "iterdir", lambda self: orig_p_iterdir(_tp(self)))

    # ------------------------------------------------------------------
    # Action & Step Runner (Strict sys.stdin Input Passing)
    # ------------------------------------------------------------------

    def assert_env_dumped(self) -> None:
        """Assert every agent.set_env() was flushed via agent.dump_env() before service start and step exit."""
        assert not self.unflushed_before_service_start, (
            f"agent.set_env keys were NOT flushed via agent.dump_env() before systemctl start/restart: "
            f"{self.unflushed_before_service_start}"
        )
        assert not self.unflushed_before_step_exit, (
            f"agent.set_env keys were NOT flushed via agent.dump_env() before action step exit: "
            f"{self.unflushed_before_step_exit}"
        )
        assert not self.dirty_keys, (
            f"Unflushed agent.set_env keys remaining: {self.dirty_keys}"
        )

    def _reload_helper_modules(self) -> None:
        for mod_name in ("pve_api", "host_ops"):
            if mod_name in sys.modules:
                importlib.reload(sys.modules[mod_name])

    def _run_shell_step(self, script_path: pathlib.Path) -> tuple[int, str, str]:
        text = script_path.read_text(encoding="utf-8")
        out_chunks: list[str] = []
        err_chunks: list[str] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("set "):
                continue
            if line.startswith(("if ", "then", "else", "fi", "for ", "do", "done", "case ", "esac")):
                m = re.search(r"\b(systemctl|podman|firewall-cmd)\b.*", line)
                if not m:
                    continue
                line = m.group(0).rstrip("; ")
            if line.startswith("exec "):
                line = line[5:].strip()
            line = re.sub(
                r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}",
                lambda m: os.environ.get(m.group(1), m.group(2)),
                line,
            )
            line = re.sub(
                r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
                lambda m: os.environ.get(m.group(1), ""),
                line,
            )
            line = re.sub(
                r"\$([A-Za-z_][A-Za-z0-9_]*)",
                lambda m: os.environ.get(m.group(1), ""),
                line,
            )
            if "=" in line.split()[0] and not line.split()[0].startswith("-"):
                parts = line.split(None, 1)
                k, v = parts[0].split("=", 1)
                os.environ[k] = v.strip("\"'")
                if len(parts) == 1:
                    continue
                line = parts[1]
            tokens = shlex.split(line, posix=True)
            if not tokens:
                continue
            if tokens[0] == "exit":
                return (
                    int(tokens[1]) if len(tokens) > 1 and tokens[1].isdigit() else 0,
                    "".join(out_chunks),
                    "".join(err_chunks),
                )
            if tokens[0] == "echo":
                out_chunks.append(" ".join(tokens[1:]) + "\n")
                continue
            if tokens[0] in ("systemctl", "podman", "firewall-cmd", "nmcli", "ip", "systemd-run", "modprobe", "zpool"):
                cp = self._dispatch_command(tokens, check=False, text_mode=True)
                if cp.stdout:
                    out_chunks.append(cp.stdout)
                if cp.stderr:
                    err_chunks.append(cp.stderr)
                if cp.returncode != 0:
                    return cp.returncode, "".join(out_chunks), "".join(err_chunks)
        return 0, "".join(out_chunks), "".join(err_chunks)

    def run_step(self, script_path: pathlib.Path, input_data: Any = None) -> ActionRunResult:
        """Execute a single NS8 action step script in-process, delivering input strictly on sys.stdin."""
        assert script_path.exists(), f"Action step script does not exist: {script_path}"
        if self.env_file.exists():
            on_disk = parse_env_text(self.env_file.read_text(encoding="utf-8"))
            self.disk_env = dict(on_disk)
            self.staged_env = dict(on_disk)
            for k, v in on_disk.items():
                os.environ[k] = v

        self._reload_helper_modules()
        stdin_payload = json.dumps(input_data) if input_data is not None else ""

        source = script_path.read_text(encoding="utf-8")
        first_line = source.splitlines()[0] if source.splitlines() else ""

        if "sh" in first_line and "python" not in first_line:
            rc, out, err = self._run_shell_step(script_path)
            return ActionRunResult(exit_code=rc, stdout=out, stderr=err, steps_run=[script_path.name])

        old_stdin, old_stdout, old_stderr, old_argv = sys.stdin, sys.stdout, sys.stderr, sys.argv
        buf_out = io.StringIO()
        buf_err = io.StringIO()
        sys.stdin = io.StringIO(stdin_payload)
        sys.stdout = buf_out
        sys.stderr = buf_err
        sys.argv = [str(script_path)]

        exit_code = 0
        try:
            code = compile(source, str(script_path), "exec")
            ns: dict[str, Any] = {
                "__name__": "__main__",
                "__file__": str(script_path),
                "__package__": None,
            }
            exec(code, ns)
        except SystemExit as exc:
            if exc.code is None:
                exit_code = 0
            elif isinstance(exc.code, int):
                exit_code = exc.code
            else:
                print(exc.code, file=buf_err)
                exit_code = 1
        finally:
            sys.stdin, sys.stdout, sys.stderr, sys.argv = old_stdin, old_stdout, old_stderr, old_argv

        if self.dirty_keys:
            self.unflushed_before_step_exit.append((f"{script_path.parent.name}/{script_path.name}", set(self.dirty_keys)))

        return ActionRunResult(
            exit_code=exit_code,
            stdout=buf_out.getvalue(),
            stderr=buf_err.getvalue(),
            steps_run=[script_path.name],
        )

    def run_action(self, action_name: str, input_data: Any = None) -> ActionRunResult:
        """Execute all numbered step scripts in imageroot/actions/<action_name>/ in lexicographical order."""
        action_dir = IMAGEROOOT_ACTIONS / action_name
        assert action_dir.is_dir(), f"Action directory missing: {action_dir}"
        step_files = sorted(
            p
            for p in action_dir.iterdir()
            if p.is_file()
            and not p.name.endswith((".json", ".md", ".pyc"))
            and not p.name.startswith(".")
        )
        assert step_files, f"No executable step scripts found in {action_dir}"

        combined_out: list[str] = []
        combined_err: list[str] = []
        steps_executed: list[str] = []

        for step in step_files:
            res = self.run_step(step, input_data=input_data)
            steps_executed.append(step.name)
            if res.stdout:
                combined_out.append(res.stdout)
            if res.stderr:
                combined_err.append(res.stderr)
            if res.exit_code != 0:
                return ActionRunResult(
                    exit_code=res.exit_code,
                    stdout="".join(combined_out),
                    stderr="".join(combined_err),
                    steps_run=steps_executed,
                )

        return ActionRunResult(
            exit_code=0,
            stdout="".join(combined_out),
            stderr="".join(combined_err),
            steps_run=steps_executed,
        )


@pytest.fixture
def ns8_harness(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> NS8MockHarness:
    """Provide an isolated, upstream-strict NS8 mock harness per test."""
    return NS8MockHarness(tmp_path=tmp_path, monkeypatch=monkeypatch)
