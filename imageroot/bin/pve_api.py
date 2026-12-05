#!/usr/bin/env python3
"""Proxmox VE CLI API & container network helper for NethServer 8 (ns8-proxmox).

Executes `podman exec ${MODULE_ID}-pve pvesh <get|create|set|delete> <path> ... --output-format json`
with exponential retry-with-backoff when `pmxcfs` (`/etc/pve` cluster filesystem) is still coming
online during container startup, provides `reload_container_network()` to restore rootful Podman
netavark/iptables port forwarding after NS8 `firewall-cmd --reload`, and handles stopped or mock/test
environments gracefully.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import subprocess
import sys
import time
from typing import Any

DEFAULT_CFS_MAX_RETRIES = 6
DEFAULT_CFS_INITIAL_BACKOFF_SEC = 0.25
DEFAULT_CFS_MAX_BACKOFF_SEC = 2.0

TRANSIENT_CFS_ERROR_MARKERS = (
    "pve cluster filesystem not online",
    "cfs-lock",
    "ipcc_send_rec",
)


class PveApiError(RuntimeError):
    """Raised when a Proxmox VE `pvesh` command returns a non-zero exit status."""

    def __init__(self, message: str, returncode: int = 1, stderr: str = "") -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


def get_module_id(module_id: str | None = None) -> str:
    """Return active NS8 MODULE_ID from explicit argument or environment."""
    return (module_id or os.environ.get("MODULE_ID") or "proxmox1").strip()


def get_container_name(module_id: str | None = None) -> str:
    """Return deterministic Podman container name `${MODULE_ID}-pve`."""
    return f"{get_module_id(module_id)}-pve"


def detect_node_wg_ip(node_id: str | int | None = None, rdb: Any = None) -> str:
    """Detect local NS8 node's WireGuard `wg0` IPv4 (`10.5.4.<NODE_ID>`) via Redis or `ip -j addr`."""
    nid = str(node_id or os.environ.get("NODE_ID") or "1").strip()

    if rdb is not None:
        try:
            raw_vpn = rdb.hget(f"node/{nid}/vpn", "ip_address")
            if raw_vpn:
                cand = str(raw_vpn).split("/", 1)[0].strip()
                addr = ipaddress.ip_address(cand)
                if addr.version == 4 and not addr.is_loopback:
                    return cand
        except Exception:
            pass

    try:
        cp = subprocess.run(
            ["ip", "-4", "-j", "addr", "show", "wg0"],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode == 0 and cp.stdout.strip():
            ifaces = json.loads(cp.stdout)
            for iface in ifaces if isinstance(ifaces, list) else []:
                for ai in iface.get("addr_info", []) if isinstance(iface, dict) else []:
                    cand = str(ai.get("local") or "").strip()
                    if not cand:
                        continue
                    addr = ipaddress.ip_address(cand)
                    if addr.version == 4 and not addr.is_loopback:
                        return cand
    except (OSError, ValueError, json.JSONDecodeError):
        pass

    return ""


def is_transient_cfs_error(error_text: str) -> bool:
    """Return True if `pvesh` failed due to transient `pmxcfs` warm-up (`cfs-lock` / not online)."""
    lower = (error_text or "").lower()
    return any(marker in lower for marker in TRANSIENT_CFS_ERROR_MARKERS)


def wait_for_pmxcfs_online(
    module_id: str | None = None,
    *,
    timeout_sec: float = 45.0,
    poll_interval_sec: float = 1.0,
) -> bool:
    """Wait up to `timeout_sec` for `/etc/pve/.version` (`pmxcfs` FUSE mount) inside `${MODULE_ID}-pve`."""
    ctr = get_container_name(module_id)
    deadline = time.monotonic() + max(0.0, timeout_sec)
    while True:
        try:
            cp = subprocess.run(
                ["podman", "exec", ctr, "test", "-f", "/etc/pve/.version"],
                capture_output=True,
                text=True,
                check=False,
            )
            if cp.returncode == 0:
                return True
        except OSError:
            return False

        now = time.monotonic()
        if now >= deadline:
            return False
        time.sleep(min(poll_interval_sec, max(0.05, deadline - now)))


def reload_container_network(
    module_id: str | None = None,
    tcp_port: int | str | None = None,
) -> bool:
    """Restore rootful Podman DNAT/FORWARD rules wiped by `firewall-cmd --reload` (`fwadm`).

    Executes `podman network reload <ctr>` (falling back to `podman network reload --all`),
    then verifies `https://127.0.0.1:${TCP_PORT}/api2/json/version` when the service is active,
    restarting `proxmox-ve.service` if the published port is still unreachable.
    """
    mod_id = get_module_id(module_id)
    ctr = get_container_name(mod_id)
    port_str = str(tcp_port or os.environ.get("TCP_PORT") or "20001").strip()

    reloaded = False
    try:
        cp_reload = subprocess.run(
            ["podman", "network", "reload", ctr],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp_reload.returncode == 0:
            reloaded = True
        else:
            cp_all = subprocess.run(
                ["podman", "network", "reload", "--all"],
                capture_output=True,
                text=True,
                check=False,
            )
            reloaded = cp_all.returncode == 0
    except OSError:
        return False

    # Verify published localhost backend port responds if proxmox-ve.service is currently active
    try:
        cp_active = subprocess.run(
            ["systemctl", "is-active", "proxmox-ve.service"],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp_active.returncode == 0 and is_container_running(mod_id):
            cp_probe = subprocess.run(
                ["curl", "-skf", "-m", "5", f"https://127.0.0.1:{port_str}/api2/json/version"],
                capture_output=True,
                text=True,
                check=False,
            )
            if cp_probe.returncode != 0:
                subprocess.run(
                    ["systemctl", "restart", "proxmox-ve.service"],
                    stdout=sys.stderr,
                    stderr=sys.stderr,
                    check=False,
                )
                wait_for_pmxcfs_online(mod_id, timeout_sec=30.0, poll_interval_sec=1.0)
                return True
    except OSError:
        pass

    return reloaded


def _serialize_param_value(val: Any) -> str:
    if isinstance(val, bool):
        return "1" if val else "0"
    return str(val)


def build_pvesh_args(
    verb: str,
    api_path: str,
    params: dict[str, Any] | None = None,
    module_id: str | None = None,
) -> list[str]:
    """Construct `podman exec ${MODULE_ID}-pve pvesh ... --output-format json` command list."""
    method = verb.strip().lower()
    if method not in ("get", "create", "set", "delete"):
        raise ValueError(f"Unsupported pvesh verb: {verb!r}")

    norm_path = api_path.strip()
    if not norm_path.startswith("/"):
        norm_path = "/" + norm_path

    cmd: list[str] = [
        "podman",
        "exec",
        get_container_name(module_id),
        "pvesh",
        method,
        norm_path,
    ]

    if params:
        for key, value in params.items():
            if value is None:
                continue
            flag = f"--{key.lstrip('-')}"
            cmd.extend([flag, _serialize_param_value(value)])

    cmd.extend(["--output-format", "json"])
    return cmd


def is_container_running(module_id: str | None = None) -> bool:
    """Return True if the `${MODULE_ID}-pve` Podman container is currently running."""
    ctr = get_container_name(module_id)
    try:
        cp = subprocess.run(
            ["podman", "inspect", "-f", "{{.State.Running}}", ctr],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False

    if cp.returncode != 0:
        return False

    out = (cp.stdout or "").strip().lower()
    if out == "true":
        return True
    if out == "false":
        return False

    # Fallback check via pvesh /version if `podman inspect` output format is simplified
    try:
        pvesh_get("/version", module_id=module_id, max_retries=0)
        return True
    except PveApiError:
        return False


def request(
    verb: str,
    api_path: str,
    params: dict[str, Any] | None = None,
    *,
    module_id: str | None = None,
    default: Any = None,
    raise_on_error: bool = True,
    max_retries: int | None = None,
    initial_backoff_sec: float = DEFAULT_CFS_INITIAL_BACKOFF_SEC,
    max_backoff_sec: float = DEFAULT_CFS_MAX_BACKOFF_SEC,
) -> Any:
    """Execute a `pvesh` API request inside `${MODULE_ID}-pve` and decode its JSON response.

    Automatically retries with exponential backoff when `pvesh` encounters a transient
    `pmxcfs` warm-up error (`pve cluster filesystem not online` / `cfs-lock`).
    """
    if max_retries is None:
        try:
            retries = int(os.environ.get("PVE_API_MAX_RETRIES", str(DEFAULT_CFS_MAX_RETRIES)))
        except ValueError:
            retries = DEFAULT_CFS_MAX_RETRIES
    else:
        retries = max(0, int(max_retries))

    cmd = build_pvesh_args(verb, api_path, params=params, module_id=module_id)
    attempt = 0

    while True:
        try:
            cp = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            if raise_on_error:
                raise PveApiError(
                    f"Failed to execute podman/pvesh: {exc}",
                    returncode=127,
                    stderr=str(exc),
                ) from exc
            return default

        if cp.returncode == 0:
            break

        err_text = (cp.stderr or cp.stdout or "").strip()
        if cp.returncode != 125 and attempt < retries and is_transient_cfs_error(err_text):
            delay = min(max_backoff_sec, initial_backoff_sec * (2**attempt))
            attempt += 1
            time.sleep(delay)
            continue

        if raise_on_error:
            raise PveApiError(
                f"pvesh {verb} {api_path} failed (rc={cp.returncode}): {err_text}",
                returncode=cp.returncode,
                stderr=err_text,
            )
        return default

    raw_out = (cp.stdout or "").strip()
    if not raw_out:
        return {} if default is None else default

    try:
        return json.loads(raw_out)
    except json.JSONDecodeError:
        return raw_out


def pvesh_get(
    api_path: str,
    params: dict[str, Any] | None = None,
    *,
    module_id: str | None = None,
    default: Any = None,
    raise_on_error: bool = True,
    max_retries: int | None = None,
) -> Any:
    return request(
        "get",
        api_path,
        params=params,
        module_id=module_id,
        default=default,
        raise_on_error=raise_on_error,
        max_retries=max_retries,
    )


def pvesh_create(
    api_path: str,
    params: dict[str, Any] | None = None,
    *,
    module_id: str | None = None,
    raise_on_error: bool = True,
    max_retries: int | None = None,
) -> Any:
    return request(
        "create",
        api_path,
        params=params,
        module_id=module_id,
        raise_on_error=raise_on_error,
        max_retries=max_retries,
    )


def pvesh_set(
    api_path: str,
    params: dict[str, Any] | None = None,
    *,
    module_id: str | None = None,
    raise_on_error: bool = True,
    max_retries: int | None = None,
) -> Any:
    return request(
        "set",
        api_path,
        params=params,
        module_id=module_id,
        raise_on_error=raise_on_error,
        max_retries=max_retries,
    )


def pvesh_delete(
    api_path: str,
    params: dict[str, Any] | None = None,
    *,
    module_id: str | None = None,
    raise_on_error: bool = True,
    max_retries: int | None = None,
) -> Any:
    return request(
        "delete",
        api_path,
        params=params,
        module_id=module_id,
        raise_on_error=raise_on_error,
        max_retries=max_retries,
    )


get = pvesh_get
create = pvesh_create
set_config = pvesh_set
delete = pvesh_delete


def get_backup_status(module_id: str | None = None) -> dict[str, Any]:
    """Query Proxmox `/cluster/backup` and compute VM-Backup-Warnampel state."""
    jobs_raw = pvesh_get(
        "/cluster/backup",
        module_id=module_id,
        default=[],
        raise_on_error=False,
    )
    if not isinstance(jobs_raw, list):
        jobs_raw = []

    enabled_jobs = [
        job
        for job in jobs_raw
        if not isinstance(job, dict) or job.get("enabled", 1) not in (0, False, "0", "false")
    ]
    job_count = len(enabled_jobs)
    has_backup_jobs = job_count > 0
    return {
        "has_backup_jobs": has_backup_jobs,
        "job_count": job_count,
        "warning_active": not has_backup_jobs,
    }


class PveApi:
    """Object-oriented wrapper around Proxmox VE `pvesh` execution."""

    def __init__(self, module_id: str | None = None) -> None:
        self.module_id = get_module_id(module_id)

    def is_running(self) -> bool:
        return is_container_running(self.module_id)

    def wait_ready(self, timeout_sec: float = 45.0) -> bool:
        return wait_for_pmxcfs_online(self.module_id, timeout_sec=timeout_sec)

    def reload_network(self, tcp_port: int | str | None = None) -> bool:
        return reload_container_network(self.module_id, tcp_port=tcp_port)

    def get(self, api_path: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return pvesh_get(api_path, params=params, module_id=self.module_id, **kwargs)

    def create(self, api_path: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return pvesh_create(api_path, params=params, module_id=self.module_id, **kwargs)

    def set(self, api_path: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return pvesh_set(api_path, params=params, module_id=self.module_id, **kwargs)

    def delete(self, api_path: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return pvesh_delete(api_path, params=params, module_id=self.module_id, **kwargs)

    def get_backup_status(self) -> dict[str, Any]:
        return get_backup_status(self.module_id)


def _cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Execute Proxmox VE pvesh JSON API call inside NS8 container")
    parser.add_argument("verb", choices=["get", "create", "set", "delete"], help="pvesh operation")
    parser.add_argument("path", help="Proxmox API path (e.g. /cluster/backup)")
    parser.add_argument("--param", "-p", action="append", default=[], metavar="KEY=VALUE", help="API parameter")
    args = parser.parse_args(argv)

    params: dict[str, str] = {}
    for item in args.param:
        if "=" not in item:
            parser.error(f"Invalid --param {item!r}, expected KEY=VALUE")
        k, v = item.split("=", 1)
        params[k] = v

    try:
        res = request(args.verb, args.path, params=params, raise_on_error=True)
    except PveApiError as exc:
        print(exc.stderr or str(exc), file=sys.stderr)
        return exc.returncode or 1

    json.dump(res, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli_main())
