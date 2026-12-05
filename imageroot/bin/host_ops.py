#!/usr/bin/env python3
#
# Copyright (C) 2026 NethServer Community
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Host infrastructure operations helper for ns8-proxmox.

Provides clean, modular, mock-friendly helpers for:
- Host OS detection (/etc/os-release: Rocky/Alma/RHEL 9 vs. Debian 12)
- UEFI Secure Boot detection (mokutil --sb-state & /sys/firmware/efi/efivars/SecureBoot-*)
- NetworkManager (nmcli) / iproute2 (ip -j) host NIC inspection & bridge management
- OpenZFS kernel module / pool / block device inspection & installation
- NS8 WireGuard (wg0) peer discovery, VXLAN/route overlay, & ping RTT measurement
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Configurable system paths (overrideable in tests)
OS_RELEASE_PATH = "/etc/os-release"
EFIVARS_DIR = "/sys/firmware/efi/efivars"
DEV_ZFS_PATH = "/dev/zfs"
SYS_MODULE_ZFS_PATH = "/sys/module/zfs"
PROC_MODULES_PATH = "/proc/modules"
WG0_CONF_PATH = "/etc/nethserver/wg0.conf"
WG0_WIREGUARD_CONF_PATH = "/etc/wireguard/wg0.conf"

DEFAULT_BRIDGE_NAME = "br-pve0"
DEFAULT_PVE_BRIDGE = "vmbr1"
DEFAULT_ROLLBACK_TIMEOUT = 60
COROSYNC_MAX_RTT_MS = 10.0
PVE_OVERLAY_SUBNET_PREFIX = "10.254.239"
NS8_WG_SUBNET_PREFIX = "10.5.4"

VIRTUAL_IFACE_PREFIXES = (
    "lo",
    "wg",
    "vmbr",
    "br-pve",
    "veth",
    "podman",
    "cni-",
    "virbr",
    "docker",
    "tap",
    "fwbr",
    "fwpr",
    "fwln",
    "vxlan",
    "tun",
)

SAFE_IDENTIFIER_RE = re.compile(r"^[a-zA-Z0-9_.:-]+$")
SAFE_POOL_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$")
RESERVED_ZFS_NAMES = {"mirror", "raidz", "raidz1", "raidz2", "raidz3", "spare", "log", "cache", "special", "dedup"}


def run_cmd(
    cmd: list[str],
    timeout: int = 60,
    env_extra: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a command without a shell and return a CompletedProcess safely."""
    run_env = None
    if env_extra:
        run_env = os.environ.copy()
        run_env.update(env_extra)
    try:
        res = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            env=run_env,
        )
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=int(getattr(res, "returncode", 0)),
            stdout=getattr(res, "stdout", "") or "",
            stderr=getattr(res, "stderr", "") or "",
        )
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(args=cmd, returncode=127, stdout="", stderr=str(exc))
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(args=cmd, returncode=124, stdout="", stderr=str(exc))
    except OSError as exc:
        return subprocess.CompletedProcess(args=cmd, returncode=126, stdout="", stderr=str(exc))


def get_module_id() -> str:
    """Return the current NS8 MODULE_ID (e.g. proxmox1)."""
    return os.environ.get("MODULE_ID", "proxmox1").strip() or "proxmox1"


def get_node_id() -> int:
    """Return the numeric NS8 NODE_ID (defaults to 1)."""
    raw = os.environ.get("NODE_ID", "1").strip()
    try:
        val = int(raw)
        return val if val >= 1 else 1
    except ValueError:
        return 1


def get_container_name(module_id: str | None = None) -> str:
    """Return the rootful Podman container name for Proxmox VE."""
    mid = module_id or get_module_id()
    return f"{mid}-pve"


def get_state_dir(module_id: str | None = None) -> Path:
    """Return a writable module state directory with safe fallback for test environments."""
    explicit = os.environ.get("AGENT_STATE_DIR", "").strip()
    if explicit:
        path = Path(explicit)
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError:
            pass

    mid = module_id or get_module_id()
    ns8_state = Path(f"/var/lib/nethserver/{mid}/state")
    if os.name != "nt":
        try:
            ns8_state.mkdir(parents=True, exist_ok=True)
            return ns8_state
        except OSError:
            pass

    fallback = Path(tempfile.gettempdir()) / f"ns8-proxmox-state-{mid}"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_rollback_script_path() -> str:
    """Resolve absolute path to ns8-pve-bridge-rollback.sh."""
    mid = get_module_id()
    ns8_bin = Path(f"/var/lib/nethserver/{mid}/bin/ns8-pve-bridge-rollback.sh")
    if ns8_bin.exists():
        return str(ns8_bin)
    local_bin = Path(__file__).resolve().parent / "ns8-pve-bridge-rollback.sh"
    return str(local_bin)


def read_json_input() -> dict[str, Any]:
    """Read NS8 action JSON payload safely from sys.stdin."""
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def parse_bool_env(key: str, default: bool = False) -> bool:
    """Parse boolean value from environment variable."""
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_int_env(key: str, default: int = 0) -> int:
    """Parse integer value from environment variable."""
    raw = os.environ.get(key)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def persist_env(agent_mod: Any, updates: dict[str, Any]) -> None:
    """Persist environment variables via NS8 agent and immediately flush with dump_env()."""
    for key, value in updates.items():
        str_val = str(value)
        agent_mod.set_env(key, str_val)
        os.environ[key] = str_val
    agent_mod.dump_env()


def run_pvesh(
    method: str,
    api_path: str,
    extra_args: list[str] | None = None,
    module_id: str | None = None,
) -> tuple[bool, Any]:
    """Execute pvesh inside the Proxmox container and parse JSON output if applicable."""
    container = get_container_name(module_id)
    cmd = ["podman", "exec", container, "pvesh", method, api_path]
    if extra_args:
        cmd.extend(extra_args)
    if method in ("get", "ls"):
        cmd.extend(["--output-format", "json"])
    res = run_cmd(cmd, timeout=30)
    if res.returncode != 0:
        return False, res.stderr.strip()
    out = res.stdout.strip()
    if not out:
        return True, None
    try:
        return True, json.loads(out)
    except json.JSONDecodeError:
        return True, out


# ---------------------------------------------------------------------------
# Host OS & UEFI Secure Boot Detection
# ---------------------------------------------------------------------------


def detect_host_os(os_release_path: str | None = None) -> dict[str, str]:
    """Parse /etc/os-release and classify Rocky/Alma/RHEL 9 vs. Debian 12."""
    target = os_release_path or OS_RELEASE_PATH
    fields: dict[str, str] = {}
    try:
        with open(target, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                fields[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass

    os_id = fields.get("ID", "").lower() or os.environ.get("HOST_OS_ID", "unknown").lower()
    id_like = fields.get("ID_LIKE", "").lower()
    version_id = fields.get("VERSION_ID", "")
    pretty_name = fields.get("PRETTY_NAME", os_id)

    if os_id in ("rocky", "almalinux", "rhel", "centos", "ol") or "rhel" in id_like or "fedora" in id_like:
        family = "el9"
    elif os_id in ("debian", "ubuntu") or "debian" in id_like:
        family = "debian"
    else:
        family = "unknown"

    return {
        "id": os_id,
        "id_like": id_like,
        "version_id": version_id,
        "pretty_name": pretty_name,
        "family": family,
    }


def detect_secure_boot(efivars_dir: str | None = None) -> bool:
    """Detect whether UEFI Secure Boot is enabled via mokutil and efivars."""
    mok = run_cmd(["mokutil", "--sb-state"], timeout=10)
    combined = f"{mok.stdout}\n{mok.stderr}".lower()
    if mok.returncode == 0 and "secureboot enabled" in combined:
        return True
    if "secureboot disabled" in combined or "efi variables are not supported" in combined:
        return False

    target_dir = efivars_dir or EFIVARS_DIR
    try:
        matches = sorted(glob.glob(os.path.join(target_dir, "SecureBoot-*")))
        for var_path in matches:
            with open(var_path, "rb") as fh:
                data = fh.read()
            if len(data) >= 5 and data[4] == 1:
                return True
            if len(data) == 1 and data[0] == 1:
                return True
            if len(data) >= 5 and data[4] == 0:
                return False
    except OSError:
        pass

    return False


# ---------------------------------------------------------------------------
# Host NIC Inspection & Bridge Operations
# ---------------------------------------------------------------------------


def _is_virtual_interface(ifname: str) -> bool:
    """Return True if interface is a loopback, VPN, bridge, or container virtual NIC."""
    if not ifname:
        return True
    for prefix in VIRTUAL_IFACE_PREFIXES:
        if ifname == prefix or ifname.startswith(prefix):
            return True
    return False


def list_host_interfaces() -> list[dict[str, Any]]:
    """Inspect physical/bond host NICs via 'ip -j' (with nmcli fallback)."""
    default_gw_devs: set[str] = set()
    route_res = run_cmd(["ip", "-j", "route", "show", "default"], timeout=10)
    if route_res.returncode == 0 and route_res.stdout.strip():
        try:
            routes = json.loads(route_res.stdout)
            if isinstance(routes, list):
                for rt in routes:
                    dev = rt.get("dev")
                    if isinstance(dev, str) and dev:
                        default_gw_devs.add(dev)
        except json.JSONDecodeError:
            pass

    addr_res = run_cmd(["ip", "-j", "addr", "show"], timeout=10)
    interfaces: list[dict[str, Any]] = []
    bridge_ipv4_map: dict[str, str] = {}

    if addr_res.returncode == 0 and addr_res.stdout.strip():
        try:
            raw_ifaces = json.loads(addr_res.stdout)
            if isinstance(raw_ifaces, list):
                for entry in raw_ifaces:
                    ifname = str(entry.get("ifname", ""))
                    if ifname.startswith("br-pve"):
                        for ai in entry.get("addr_info", []) or []:
                            if ai.get("family") == "inet" and ai.get("local"):
                                prefix = ai.get("prefixlen", 24)
                                bridge_ipv4_map[ifname] = f"{ai['local']}/{prefix}"
                                break

                for entry in raw_ifaces:
                    ifname = str(entry.get("ifname", ""))
                    if _is_virtual_interface(ifname):
                        continue
                    mac = str(entry.get("address", "") or "")
                    operstate = str(entry.get("operstate", "UNKNOWN") or "UNKNOWN")
                    master = str(entry.get("master", "") or "")

                    ipv4 = ""
                    for ai in entry.get("addr_info", []) or []:
                        if ai.get("family") == "inet" and ai.get("local"):
                            prefix = ai.get("prefixlen", 24)
                            ipv4 = f"{ai['local']}/{prefix}"
                            break
                    if not ipv4 and master in bridge_ipv4_map:
                        ipv4 = bridge_ipv4_map[master]

                    is_gw = bool(ifname in default_gw_devs or (master and master in default_gw_devs))
                    interfaces.append(
                        {
                            "name": ifname,
                            "mac": mac,
                            "ipv4": ipv4,
                            "is_default_gw": is_gw,
                            "operstate": operstate,
                        }
                    )
                return interfaces
        except json.JSONDecodeError:
            pass

    # Fallback via nmcli device status if 'ip -j' was unavailable
    nm_res = run_cmd(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"], timeout=10)
    if nm_res.returncode == 0 and nm_res.stdout.strip():
        for line in nm_res.stdout.splitlines():
            parts = line.split(":")
            if len(parts) < 3:
                continue
            dev, dev_type, state = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if dev_type not in ("ethernet", "bond", "vlan") or _is_virtual_interface(dev):
                continue
            interfaces.append(
                {
                    "name": dev,
                    "mac": "",
                    "ipv4": "",
                    "is_default_gw": dev in default_gw_devs,
                    "operstate": "UP" if "connected" in state.lower() else "DOWN",
                }
            )

    return interfaces


def get_rollback_unit_base(module_id: str | None = None) -> str:
    """Return transient systemd unit base name for the bridge dead-man's-switch."""
    mid = module_id or get_module_id()
    return f"ns8-pve-bridge-rollback-{mid}"


def backup_nic_profile(host_nic: str, module_id: str | None = None) -> dict[str, Any]:
    """Inspect and persist current NetworkManager / ip config of host_nic before bridging."""
    mid = module_id or get_module_id()
    con_name = ""
    nm_con = run_cmd(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", host_nic], timeout=10)
    if nm_con.returncode == 0 and nm_con.stdout.strip() and nm_con.stdout.strip() != "--":
        con_name = nm_con.stdout.strip().splitlines()[0].strip()

    ipv4_method = "auto"
    ipv4_addrs = ""
    ipv4_gw = ""
    ipv4_dns = ""
    mac_addr = ""

    if con_name:
        details = run_cmd(
            [
                "nmcli",
                "-g",
                "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns",
                "connection",
                "show",
                con_name,
            ],
            timeout=10,
        )
        if details.returncode == 0:
            lines = [ln.strip() for ln in details.stdout.splitlines()]
            if len(lines) >= 1 and lines[0]:
                ipv4_method = lines[0]
            if len(lines) >= 2:
                ipv4_addrs = lines[1]
            if len(lines) >= 3:
                ipv4_gw = lines[2]
            if len(lines) >= 4:
                ipv4_dns = lines[3]

    for iface in list_host_interfaces():
        if iface["name"] == host_nic:
            mac_addr = iface["mac"]
            if not ipv4_addrs and iface["ipv4"]:
                ipv4_addrs = iface["ipv4"]
            break

    backup = {
        "module_id": mid,
        "host_nic": host_nic,
        "orig_con_name": con_name,
        "ipv4_method": ipv4_method,
        "ipv4_addresses": ipv4_addrs,
        "ipv4_gateway": ipv4_gw,
        "ipv4_dns": ipv4_dns,
        "mac": mac_addr,
        "saved_at_epoch": int(time.time()),
    }
    backup_file = get_state_dir(mid) / "bridge-nic-backup.json"
    try:
        backup_file.write_text(json.dumps(backup, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return backup


def load_nic_backup(module_id: str | None = None) -> dict[str, Any]:
    """Load saved NIC backup profile if present."""
    mid = module_id or get_module_id()
    backup_file = get_state_dir(mid) / "bridge-nic-backup.json"
    try:
        return json.loads(backup_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def schedule_bridge_rollback_timer(
    host_nic: str,
    timeout_sec: int,
    orig_con_name: str = "",
    module_id: str | None = None,
) -> tuple[bool, str]:
    """Schedule transient systemd dead-man's-switch timer via systemd-run."""
    mid = module_id or get_module_id()
    unit_base = get_rollback_unit_base(mid)
    timer_unit = f"{unit_base}.timer"
    service_unit = f"{unit_base}.service"

    # Clean up any leftover transient units from earlier runs
    run_cmd(["systemctl", "stop", timer_unit, service_unit], timeout=10)
    run_cmd(["systemctl", "reset-failed", timer_unit, service_unit], timeout=10)

    rollback_script = get_rollback_script_path()
    cmd = [
        "systemd-run",
        f"--unit={unit_base}",
        f"--on-active={timeout_sec}s",
        rollback_script,
        mid,
        host_nic,
    ]
    if orig_con_name:
        cmd.append(orig_con_name)

    res = run_cmd(cmd, timeout=15)
    if res.returncode != 0:
        return False, res.stderr.strip() or "Failed to schedule systemd rollback timer"
    return True, timer_unit


def cancel_bridge_rollback_timer(module_id: str | None = None) -> bool:
    """Cancel and reset transient systemd dead-man's-switch rollback timer."""
    unit_base = get_rollback_unit_base(module_id)
    timer_unit = f"{unit_base}.timer"
    service_unit = f"{unit_base}.service"
    stop_res = run_cmd(["systemctl", "stop", timer_unit], timeout=10)
    run_cmd(["systemctl", "reset-failed", timer_unit, service_unit], timeout=10)
    return stop_res.returncode == 0


def create_host_lan_bridge(
    host_nic: str,
    backup: dict[str, Any],
    bridge_name: str = DEFAULT_BRIDGE_NAME,
    module_id: str | None = None,
) -> tuple[bool, str]:
    """Create Linux bridge br-pve0 enslaving host_nic and attach vmbr1 inside PVE container."""
    mid = module_id or get_module_id()
    slave_con = f"{bridge_name}-slave-{host_nic}"
    orig_con = backup.get("orig_con_name", "")
    ipv4_method = backup.get("ipv4_method", "auto") or "auto"
    ipv4_addrs = backup.get("ipv4_addresses", "")
    ipv4_gw = backup.get("ipv4_gateway", "")
    ipv4_dns = backup.get("ipv4_dns", "")
    mac_addr = backup.get("mac", "")

    # Remove stale bridge profiles if re-applying
    run_cmd(["nmcli", "connection", "delete", slave_con], timeout=10)
    run_cmd(["nmcli", "connection", "delete", bridge_name], timeout=10)

    add_bridge_cmd = [
        "nmcli",
        "connection",
        "add",
        "type",
        "bridge",
        "con-name",
        bridge_name,
        "ifname",
        bridge_name,
        "bridge.stp",
        "no",
    ]
    if mac_addr:
        add_bridge_cmd.extend(["802-3-ethernet.cloned-mac-address", mac_addr])
    if ipv4_method == "manual" and ipv4_addrs:
        add_bridge_cmd.extend(["ipv4.method", "manual", "ipv4.addresses", ipv4_addrs])
        if ipv4_gw and ipv4_gw != "--":
            add_bridge_cmd.extend(["ipv4.gateway", ipv4_gw])
        if ipv4_dns and ipv4_dns != "--":
            add_bridge_cmd.extend(["ipv4.dns", ipv4_dns])
    else:
        add_bridge_cmd.extend(["ipv4.method", "auto"])

    nm_res = run_cmd(add_bridge_cmd, timeout=20)
    if nm_res.returncode == 0:
        run_cmd(
            [
                "nmcli",
                "connection",
                "add",
                "type",
                "bridge-slave",
                "con-name",
                slave_con,
                "ifname",
                host_nic,
                "master",
                bridge_name,
            ],
            timeout=15,
        )
        if orig_con:
            run_cmd(
                ["nmcli", "connection", "modify", orig_con, "connection.autoconnect", "no"],
                timeout=10,
            )
        run_cmd(["nmcli", "connection", "up", bridge_name], timeout=25)
        run_cmd(["nmcli", "connection", "up", slave_con], timeout=25)
    else:
        # Fallback to iproute2 on Debian systems without NetworkManager
        run_cmd(["ip", "link", "add", "name", bridge_name, "type", "bridge"], timeout=10)
        if mac_addr:
            run_cmd(["ip", "link", "set", "dev", bridge_name, "address", mac_addr], timeout=10)
        run_cmd(["ip", "link", "set", "dev", host_nic, "master", bridge_name], timeout=10)
        if ipv4_addrs:
            run_cmd(["ip", "addr", "flush", "dev", host_nic], timeout=10)
            run_cmd(["ip", "addr", "add", ipv4_addrs, "dev", bridge_name], timeout=10)
        run_cmd(["ip", "link", "set", "dev", bridge_name, "up"], timeout=10)

    attach_bridge_to_pve_container(mid, bridge_name=bridge_name, pve_bridge=DEFAULT_PVE_BRIDGE)
    return True, bridge_name


def attach_bridge_to_pve_container(
    module_id: str | None = None,
    bridge_name: str = DEFAULT_BRIDGE_NAME,
    pve_bridge: str = DEFAULT_PVE_BRIDGE,
) -> None:
    """Plumb host bridge br-pve0 into the PVE container namespace as vmbr1."""
    mid = module_id or get_module_id()
    container = get_container_name(mid)
    pid_res = run_cmd(["podman", "inspect", "-f", "{{.State.Pid}}", container], timeout=10)
    pid = pid_res.stdout.strip()
    if pid_res.returncode != 0 or not pid or not pid.isdigit() or int(pid) <= 0:
        return

    short = re.sub(r"[^a-zA-Z0-9]", "", mid)[:8] or "pve"
    host_veth = f"vpveh{short}"[:15]
    cont_veth = f"vpvec{short}"[:15]

    run_cmd(["ip", "link", "del", host_veth], timeout=10)
    veth_res = run_cmd(
        ["ip", "link", "add", host_veth, "type", "veth", "peer", "name", cont_veth],
        timeout=10,
    )
    if veth_res.returncode != 0:
        return

    run_cmd(["ip", "link", "set", host_veth, "master", bridge_name], timeout=10)
    run_cmd(["ip", "link", "set", host_veth, "up"], timeout=10)
    run_cmd(["ip", "link", "set", cont_veth, "netns", pid], timeout=10)

    # Inside container: create vmbr1 bridging cont_veth so VMs get real LAN L2 access
    run_cmd(
        [
            "podman",
            "exec",
            container,
            "sh",
            "-c",
            (
                f"ip link show {pve_bridge} >/dev/null 2>&1 || ip link add name {pve_bridge} type bridge; "
                f"ip link set {cont_veth} master {pve_bridge} && "
                f"ip link set {cont_veth} up && "
                f"ip link set {pve_bridge} up"
            ),
        ],
        timeout=15,
    )


def detach_bridge_from_pve_container(
    module_id: str | None = None,
    pve_bridge: str = DEFAULT_PVE_BRIDGE,
) -> None:
    """Remove vmbr1 / veth link from the PVE container and host."""
    mid = module_id or get_module_id()
    container = get_container_name(mid)
    short = re.sub(r"[^a-zA-Z0-9]", "", mid)[:8] or "pve"
    host_veth = f"vpveh{short}"[:15]
    run_cmd(["ip", "link", "del", host_veth], timeout=10)
    run_cmd(["podman", "exec", container, "ip", "link", "del", pve_bridge], timeout=10)


def restore_host_nic_from_bridge(
    host_nic: str = "",
    orig_con_name: str = "",
    bridge_name: str = DEFAULT_BRIDGE_NAME,
    module_id: str | None = None,
) -> None:
    """Tear down br-pve0 and restore original host NIC NetworkManager profile."""
    mid = module_id or get_module_id()
    backup = load_nic_backup(mid)
    nic = host_nic or os.environ.get("BRIDGED_NIC", "") or backup.get("host_nic", "")
    orig_con = orig_con_name or os.environ.get("ORIG_NM_CONNECTION", "") or backup.get("orig_con_name", "")

    detach_bridge_from_pve_container(mid, pve_bridge=DEFAULT_PVE_BRIDGE)

    if nic:
        slave_con = f"{bridge_name}-slave-{nic}"
        run_cmd(["nmcli", "connection", "down", slave_con], timeout=15)
        run_cmd(["nmcli", "connection", "delete", slave_con], timeout=15)
    run_cmd(["nmcli", "connection", "down", bridge_name], timeout=15)
    run_cmd(["nmcli", "connection", "delete", bridge_name], timeout=15)

    if orig_con:
        run_cmd(
            ["nmcli", "connection", "modify", orig_con, "connection.autoconnect", "yes"],
            timeout=10,
        )
        run_cmd(["nmcli", "connection", "up", orig_con], timeout=25)
    elif nic:
        run_cmd(["ip", "link", "set", "dev", nic, "nomaster"], timeout=10)
        run_cmd(["ip", "link", "del", bridge_name], timeout=10)
        run_cmd(["nmcli", "device", "connect", nic], timeout=20)


# ---------------------------------------------------------------------------
# Host OpenZFS Inspection & Installation Helpers
# ---------------------------------------------------------------------------


def is_zfs_installed() -> bool:
    """Check whether OpenZFS userland tools (zpool) are installed on the host."""
    res = run_cmd(["zpool", "version"], timeout=10)
    return res.returncode == 0


def is_zfs_module_loaded() -> bool:
    """Check whether the zfs kernel module is currently loaded."""
    if os.path.exists(SYS_MODULE_ZFS_PATH):
        return True
    try:
        with open(PROC_MODULES_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("zfs "):
                    return True
    except OSError:
        pass
    return False


def is_zfs_module_signed() -> bool:
    """Check whether an installed zfs.ko carries a module signature for Secure Boot."""
    res = run_cmd(["modinfo", "-F", "signer", "zfs"], timeout=10)
    return res.returncode == 0 and bool(res.stdout.strip())


def list_zfs_pools(module_id: str | None = None) -> list[dict[str, Any]]:
    """List imported host ZFS pools and cross-check Proxmox storage registration."""
    res = run_cmd(["zpool", "list", "-H", "-o", "name,size,free,health"], timeout=15)
    if res.returncode != 0 or not res.stdout.strip():
        return []

    registered_pools: set[str] = set()
    ok, pve_storages = run_pvesh("get", "/storage", module_id=module_id)
    if ok and isinstance(pve_storages, list):
        for st in pve_storages:
            if isinstance(st, dict) and st.get("type") == "zfspool":
                pool_ref = str(st.get("pool") or st.get("storage") or "")
                if pool_ref:
                    registered_pools.add(pool_ref.split("/")[0])

    pools: list[dict[str, Any]] = []
    for line in res.stdout.splitlines():
        parts = line.strip().split("\t")
        if len(parts) < 4:
            parts = line.strip().split()
        if len(parts) < 4:
            continue
        name, size, free, health = parts[0], parts[1], parts[2], parts[3]
        pools.append(
            {
                "name": name,
                "size": size,
                "free": free,
                "health": health,
                "pve_registered": name in registered_pools,
            }
        )
    return pools


def list_available_disks() -> list[dict[str, str]]:
    """Return unmounted, unformatted whole block devices suitable for ZFS pool creation."""
    res = run_cmd(
        ["lsblk", "-J", "-o", "NAME,PATH,SIZE,TYPE,MODEL,FSTYPE,MOUNTPOINT"],
        timeout=15,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []

    disks: list[dict[str, str]] = []
    for dev in data.get("blockdevices", []) or []:
        if not isinstance(dev, dict) or dev.get("type") != "disk":
            continue
        if dev.get("fstype") or dev.get("mountpoint") or dev.get("children"):
            continue
        name = str(dev.get("name", ""))
        path = str(dev.get("path") or (f"/dev/{name}" if name else ""))
        if not path:
            continue
        disks.append(
            {
                "device": path,
                "size": str(dev.get("size") or ""),
                "model": str(dev.get("model") or "").strip(),
            }
        )
    return disks


def install_host_openzfs(os_info: dict[str, str]) -> tuple[bool, str]:
    """Install OpenZFS packages appropriate for Rocky/Alma/RHEL 9 or Debian 12."""
    family = os_info.get("family", "unknown")
    if family == "el9":
        run_cmd(["dnf", "install", "-y", "epel-release"], timeout=180)
        # Obtain running kernel release for matching kernel-devel headers if needed
        uname_res = run_cmd(["uname", "-r"], timeout=10)
        kver = uname_res.stdout.strip()
        if kver:
            run_cmd(["dnf", "install", "-y", f"kernel-devel-{kver}"], timeout=300)
        run_cmd(
            [
                "dnf",
                "install",
                "-y",
                "https://zfsonlinux.org/epel/zfs-release-2-3.el9.noarch.rpm",
            ],
            timeout=180,
        )
        # Prefer kABI-tracking kmod-zfs on EL9 so minor kernel updates stay resilient, fallback to DKMS
        kmod_res = run_cmd(
            ["dnf", "install", "-y", "--enablerepo=zfs-kmod", "zfs"],
            timeout=600,
        )
        if kmod_res.returncode != 0:
            dkms_res = run_cmd(["dnf", "install", "-y", "zfs"], timeout=600)
            if dkms_res.returncode != 0:
                return False, dkms_res.stderr.strip() or "Failed to install OpenZFS via dnf"
        return True, ""

    if family == "debian":
        env_ni = {"DEBIAN_FRONTEND": "noninteractive"}
        uname_res = run_cmd(["uname", "-r"], timeout=10)
        kver = uname_res.stdout.strip()
        headers_pkg = f"linux-headers-{kver}" if kver else "linux-headers-amd64"
        run_cmd(["apt-get", "update"], timeout=180, env_extra=env_ni)
        apt_res = run_cmd(
            [
                "apt-get",
                "install",
                "-y",
                headers_pkg,
                "zfsutils-linux",
                "zfs-dkms",
            ],
            timeout=600,
            env_extra=env_ni,
        )
        if apt_res.returncode != 0:
            return False, apt_res.stderr.strip() or "Failed to install OpenZFS via apt-get"
        return True, ""

    return False, f"Unsupported host OS for automatic OpenZFS installation: {os_info.get('id', 'unknown')}"


# ---------------------------------------------------------------------------
# NS8 WireGuard (wg0) Multi-Node Discovery, Ping RTT & VXLAN Overlay
# ---------------------------------------------------------------------------


def get_local_wg_ip(local_node_id: int | None = None) -> str:
    """Determine local NS8 WireGuard IPv4 address on wg0."""
    nid = local_node_id if local_node_id is not None else get_node_id()
    res = run_cmd(["ip", "-j", "addr", "show", "dev", "wg0"], timeout=10)
    if res.returncode == 0 and res.stdout.strip():
        try:
            entries = json.loads(res.stdout)
            if isinstance(entries, list):
                for entry in entries:
                    for ai in entry.get("addr_info", []) or []:
                        if ai.get("family") == "inet" and ai.get("local"):
                            return str(ai["local"])
        except json.JSONDecodeError:
            pass
    return os.environ.get("LOCAL_WG_IP", f"{NS8_WG_SUBNET_PREFIX}.{nid}")


def _node_id_from_ip(ip_addr: str) -> int | None:
    """Derive NS8 numeric node_id from last IPv4 octet (e.g. 10.5.4.2 -> 2)."""
    parts = ip_addr.strip().split(".")
    if len(parts) != 4:
        return None
    try:
        octet = int(parts[3])
        return octet if 1 <= octet <= 254 else None
    except ValueError:
        return None


def discover_wg_peers(
    local_node_id: int | None = None,
    local_wg_ip: str | None = None,
    wg_conf_path: str | None = None,
) -> list[dict[str, Any]]:
    """Discover peer NS8 cluster nodes on wg0 via 'wg', 'ip route', or wg0.conf."""
    nid = local_node_id if local_node_id is not None else get_node_id()
    own_wg = local_wg_ip or get_local_wg_ip(nid)
    peer_map: dict[int, str] = {}

    # 1. Inspect live WireGuard allowed-ips via 'wg' or 'ip -j route show dev wg0'
    wg_res = run_cmd(["wg", "show", "wg0", "allowed-ips"], timeout=10)
    if wg_res.returncode == 0 and wg_res.stdout.strip():
        for line in wg_res.stdout.splitlines():
            for token in line.split()[1:]:
                ip_part = token.split("/")[0].strip()
                peer_nid = _node_id_from_ip(ip_part)
                if peer_nid and peer_nid != nid and ip_part != own_wg and ip_part.startswith(f"{NS8_WG_SUBNET_PREFIX}."):
                    peer_map[peer_nid] = ip_part

    route_res = run_cmd(["ip", "-j", "route", "show", "dev", "wg0"], timeout=10)
    if route_res.returncode == 0 and route_res.stdout.strip():
        try:
            routes = json.loads(route_res.stdout)
            if isinstance(routes, list):
                for rt in routes:
                    dst = str(rt.get("dst", "")).split("/")[0].strip()
                    peer_nid = _node_id_from_ip(dst)
                    if (
                        peer_nid
                        and peer_nid != nid
                        and dst != own_wg
                        and dst.startswith(f"{NS8_WG_SUBNET_PREFIX}.")
                    ):
                        peer_map.setdefault(peer_nid, dst)
        except json.JSONDecodeError:
            pass

    # 2. Parse WireGuard wg0.conf AllowedIPs entries if present
    conf_candidates = [wg_conf_path] if wg_conf_path else [WG0_CONF_PATH, WG0_WIREGUARD_CONF_PATH]
    for conf_target in conf_candidates:
        if not conf_target:
            continue
        try:
            with open(conf_target, "r", encoding="utf-8") as fh:
                for raw_line in fh:
                    line = raw_line.strip()
                    if line.lower().startswith("allowedips"):
                        _, rhs = line.split("=", 1)
                        for item in rhs.split(","):
                            ip_part = item.strip().split("/")[0].strip()
                            peer_nid = _node_id_from_ip(ip_part)
                            if (
                                peer_nid
                                and peer_nid != nid
                                and ip_part != own_wg
                                and ip_part.startswith(f"{NS8_WG_SUBNET_PREFIX}.")
                            ):
                                peer_map.setdefault(peer_nid, ip_part)
        except OSError:
            pass

    # 3. Query NS8 Redis replica (node/*/vpn -> ip_address) when running inside live NS8 agent
    if os.environ.get("REDIS_REPLICA_ADDRESS") or os.environ.get("REDIS_ADDRESS"):
        try:
            import agent as _ns8_agent

            rdb = _ns8_agent.redis_connect(use_replica=True)
            for pkey in rdb.scan_iter("node/*/vpn"):
                key_str = str(pkey)
                raw_nid = key_str.removeprefix("node/").removesuffix("/vpn")
                if raw_nid.isdigit():
                    pnid = int(raw_nid)
                    vpn_ip = str(rdb.hget(key_str, "ip_address") or "").strip()
                    if pnid != nid and vpn_ip and vpn_ip != own_wg:
                        peer_map.setdefault(pnid, vpn_ip)
        except Exception:
            pass

    # 3. Optional WG_PEERS env list (e.g. "2:10.5.4.2,3:10.5.4.3" or JSON)
    env_peers = os.environ.get("WG_PEERS", "").strip()
    if env_peers:
        for entry in env_peers.split(","):
            entry = entry.strip()
            if ":" in entry:
                k, v = entry.split(":", 1)
                try:
                    pnid = int(k.strip())
                    if pnid != nid:
                        peer_map.setdefault(pnid, v.strip())
                except ValueError:
                    pass
            else:
                pnid = _node_id_from_ip(entry)
                if pnid and pnid != nid:
                    peer_map.setdefault(pnid, entry)

    results: list[dict[str, Any]] = []
    for peer_nid in sorted(peer_map.keys()):
        wg_ip = peer_map[peer_nid]
        reachable, rtt_ms = measure_ping_rtt(wg_ip)
        rec_mode = "corosync-lan" if (reachable and rtt_ms < COROSYNC_MAX_RTT_MS) else "wan-federation"
        results.append(
            {
                "node_id": peer_nid,
                "wg_ip": wg_ip,
                "pve_overlay_ip": f"{PVE_OVERLAY_SUBNET_PREFIX}.{peer_nid}",
                "rtt_ms": round(rtt_ms, 2),
                "recommended_mode": rec_mode,
                "reachable": reachable,
            }
        )
    return results


def measure_ping_rtt(target_ip: str, count: int = 3) -> tuple[bool, float]:
    """Measure live ICMP RTT in milliseconds to target_ip via ping."""
    res = run_cmd(["ping", "-c", str(count), "-W", "1", target_ip], timeout=10)
    if res.returncode != 0:
        return False, 999.0

    output = res.stdout or ""
    # Match iputils / BusyBox summary line: rtt min/avg/max/mdev = 0.800/1.250/1.900/0.200 ms
    summary_match = re.search(
        r"(?:rtt|round-trip)\s+min/avg/max/[a-z]+\s*=\s*[0-9.]+/([0-9.]+)/[0-9.]+",
        output,
        re.IGNORECASE,
    )
    if summary_match:
        try:
            return True, float(summary_match.group(1))
        except ValueError:
            pass

    # Fallback: average individual packet 'time=X.XX ms' lines
    samples = [float(m) for m in re.findall(r"time[=<]\s*([0-9.]+)\s*ms", output, re.IGNORECASE)]
    if samples:
        return True, sum(samples) / len(samples)

    return False, 999.0


def configure_wg_overlay(
    local_node_id: int,
    local_pve_ip: str,
    local_wg_ip: str,
    peer_wg_ips: list[str],
    enable: bool = True,
) -> bool:
    """Configure or tear down VXLAN/route overlay (10.254.239.0/24) over NS8 wg0."""
    vxlan_dev = "vxlan-pve0"
    run_cmd(["ip", "link", "del", vxlan_dev], timeout=10)
    if not enable:
        return False

    vxlan_res = run_cmd(
        [
            "ip",
            "link",
            "add",
            vxlan_dev,
            "type",
            "vxlan",
            "id",
            "239",
            "dstport",
            "4789",
            "local",
            local_wg_ip,
            "dev",
            "wg0",
            "nolearning",
        ],
        timeout=10,
    )
    if vxlan_res.returncode == 0:
        run_cmd(["ip", "addr", "add", f"{local_pve_ip}/24", "dev", vxlan_dev], timeout=10)
        run_cmd(["ip", "link", "set", "dev", vxlan_dev, "mtu", "1370", "up"], timeout=10)
        for p_wg in peer_wg_ips:
            if p_wg and p_wg != local_wg_ip:
                run_cmd(
                    ["bridge", "fdb", "append", "00:00:00:00:00:00", "dev", vxlan_dev, "dst", p_wg],
                    timeout=10,
                )
        return True

    # Fallback static host routes over wg0 if VXLAN kernel module is unavailable
    for p_wg in peer_wg_ips:
        pnid = _node_id_from_ip(p_wg)
        if pnid and pnid != local_node_id:
            run_cmd(
                [
                    "ip",
                    "route",
                    "replace",
                    f"{PVE_OVERLAY_SUBNET_PREFIX}.{pnid}/32",
                    "via",
                    p_wg,
                    "dev",
                    "wg0",
                ],
                timeout=10,
            )
    return True
