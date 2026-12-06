"""Static architectural and NS8 contract audit tests for ns8-proxmox.

Verifies critical NethServer 8 rules across `imageroot/`, `pve-container/`,
root `Containerfile`, and `ui/`:
1. `imageroot/actions/get-status` MUST NOT exist.
2. Every Python script calling `set_env` / `unset_env` also calls `dump_env()`.
3. Systemd `.service` units NEVER use `--pull=always` and bind Traefik backend
   strictly to `127.0.0.1:${TCP_PORT}:8006` (emergency port conditional only).
4. `imageroot/etc/state-include.conf` and `imageroot/bin/module-dump-state`
   NEVER include raw `/var/lib/vz` VM disks in Restic backups.
5. Zero CRLF (`\r\n`) line endings across `imageroot/**` and `pve-container/**`.
6. UI (`ui/src/`) NEVER calls `createSuccessNotificationForApp`, loads both
   `de` and `en` in `main.js` with mandatory core i18n keys, registers Carbon
   icon tags, and matches exact action names & JSON payload keys of
   `imageroot/actions/*`.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
from typing import Any

import pytest

from conftest import (
    REAL_NS8_AGENT_EXPORTS,
    REAL_NS8_AGENT_LDAPCLIENT_EXPORTS,
    REAL_NS8_AGENT_LDAPPROXY_EXPORTS,
    REAL_NS8_AGENT_TASKS_EXPORTS,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
IMAGEROOOT = REPO_ROOT / "imageroot"
PVE_CONTAINER = REPO_ROOT / "pve-container"
UI_DIR = REPO_ROOT / "ui"

CORE_NS8_ACTIONS = {
    "get-status",
    "get-name",
    "get-node-info",
    "list-installed-modules",
    "list-user-domains",
    "list-domain-users",
    "list-domain-groups",
    "list-backup-repositories",
    "list-backups",
    "list-service-providers",
}

EXPECTED_UI_MODULE_ACTIONS = {
    "get-configuration",
    "configure-module",
    "list-domain-principals",
    "sync-user-domain",
    "get-network-config",
    "configure-lan-bridge",
    "confirm-lan-bridge",
    "get-zfs-status",
    "configure-zfs",
    "get-multinode-status",
    "configure-multinode",
}

REQUIRED_CORE_I18N_KEYS = (
    ("action", "list-installed-modules"),
    ("action", "list-domain-users"),
    ("action", "list-domain-groups"),
    ("task", "cannot_create_task"),
    ("error", "cannot_retrieve_installed_modules"),
    ("error", "cannot_retrieve_module_info"),
)


def _iter_python_files_under_imageroot() -> list[pathlib.Path]:
    files: list[pathlib.Path] = []
    if not IMAGEROOOT.exists():
        return files
    for p in sorted(IMAGEROOOT.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix in (".json", ".conf", ".service", ".md", ".pyc"):
            continue
        if p.suffix == ".py":
            files.append(p)
            continue
        try:
            first_line = p.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
        except (IndexError, OSError):
            continue
        if "python" in first_line:
            files.append(p)
    return files


def _strip_js_and_html_comments(source: str) -> str:
    no_html = re.sub(r"<!--.*?-->", "", source, flags=re.DOTALL)
    no_block = re.sub(r"/\*.*?\*/", "", no_html, flags=re.DOTALL)
    no_line = re.sub(r"(?<!:)//[^\n]*", "", no_block)
    return no_line


def _get_nested_key(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    cur: Any = data
    for segment in path:
        if not isinstance(cur, dict) or segment not in cur:
            return None
        cur = cur[segment]
    return cur


def test_get_status_action_must_not_exist() -> None:
    """NS8 provides a built-in get-status action; custom override breaks Status.vue."""
    assert (IMAGEROOOT / "actions").is_dir(), "imageroot/actions directory must exist"
    forbidden = IMAGEROOOT / "actions" / "get-status"
    assert not forbidden.exists(), (
        "CRITICAL NS8 VIOLATION: imageroot/actions/get-status MUST NOT exist! "
        "Move custom status fields into get-configuration."
    )


def test_every_python_set_env_calls_dump_env() -> None:
    """Every Python script in imageroot calling set_env/unset_env must also call dump_env()."""
    py_files = _iter_python_files_under_imageroot()
    assert py_files, "Expected Python action/helper scripts under imageroot/"

    offenders: list[str] = []
    checked_with_set_env = 0

    for py_file in py_files:
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))

        calls_set_env = False
        calls_dump_env = False

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = None
                if isinstance(func, ast.Attribute):
                    name = func.attr
                elif isinstance(func, ast.Name):
                    name = func.id
                if name in ("set_env", "unset_env"):
                    calls_set_env = True
                elif name == "dump_env":
                    calls_dump_env = True

        if calls_set_env:
            checked_with_set_env += 1
            if not calls_dump_env:
                offenders.append(str(py_file.relative_to(REPO_ROOT)))

    assert checked_with_set_env > 0, "Expected at least one action calling agent.set_env()"
    assert not offenders, (
        f"Python scripts calling set_env/unset_env WITHOUT calling agent.dump_env(): {offenders}"
    )


def test_all_imageroot_agent_calls_exist_in_upstream_ns8_core() -> None:
    """AST audit verifying every agent.* reference in imageroot/** exists in upstream NethServer/ns8-core."""
    py_files = _iter_python_files_under_imageroot()
    assert py_files, "Expected Python action/helper scripts under imageroot/"

    submodule_exports = {
        "tasks": REAL_NS8_AGENT_TASKS_EXPORTS,
        "ldapproxy": REAL_NS8_AGENT_LDAPPROXY_EXPORTS,
        "ldapclient": REAL_NS8_AGENT_LDAPCLIENT_EXPORTS,
    }
    violations: list[str] = []

    for py_file in py_files:
        rel = str(py_file.relative_to(REPO_ROOT))
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))

        # Track aliases (e.g. `import agent as ag`, `from agent import foo`, `from agent.ldapproxy import ...`)
        agent_aliases: set[str] = set()
        submod_aliases: dict[str, str] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "agent":
                        agent_aliases.add(alias.asname or "agent")
                    elif alias.name.startswith("agent."):
                        sub = alias.name.split(".", 1)[1]
                        if sub not in REAL_NS8_AGENT_EXPORTS:
                            violations.append(f"{rel}:{node.lineno}: unknown upstream submodule {alias.name!r}")
                        elif alias.asname and sub in submodule_exports:
                            submod_aliases[alias.asname] = sub
            elif isinstance(node, ast.ImportFrom):
                if node.module == "agent":
                    for alias in node.names:
                        if alias.name not in REAL_NS8_AGENT_EXPORTS:
                            violations.append(
                                f"{rel}:{node.lineno}: 'from agent import {alias.name}' does NOT exist in ns8-core"
                            )
                        elif alias.name in submodule_exports:
                            submod_aliases[alias.asname or alias.name] = alias.name
                elif node.module and node.module.startswith("agent."):
                    sub = node.module.split(".", 1)[1]
                    allowed = submodule_exports.get(sub)
                    if allowed is None:
                        violations.append(f"{rel}:{node.lineno}: unknown upstream submodule {node.module!r}")
                    else:
                        for alias in node.names:
                            if alias.name != "*" and alias.name not in allowed:
                                violations.append(
                                    f"{rel}:{node.lineno}: 'from {node.module} import {alias.name}' "
                                    f"does NOT exist in ns8-core (allowed: {sorted(allowed)})"
                                )

        for node in ast.walk(tree):
            # Direct attribute chains like `agent.foo` or `agent.tasks.run` or `agent.ldapproxy.Ldapproxy`
            if isinstance(node, ast.Attribute):
                chain: list[str] = []
                cur: ast.AST = node
                while isinstance(cur, ast.Attribute):
                    chain.append(cur.attr)
                    cur = cur.value
                chain.reverse()
                if isinstance(cur, ast.Name):
                    if cur.id in agent_aliases or cur.id == "agent":
                        top_attr = chain[0]
                        if top_attr not in REAL_NS8_AGENT_EXPORTS:
                            violations.append(
                                f"{rel}:{node.lineno}: 'agent.{top_attr}' does NOT exist in NethServer/ns8-core"
                            )
                        elif len(chain) >= 2 and top_attr in submodule_exports:
                            sub_attr = chain[1]
                            if sub_attr not in submodule_exports[top_attr]:
                                violations.append(
                                    f"{rel}:{node.lineno}: 'agent.{top_attr}.{sub_attr}' does NOT exist in NethServer/ns8-core"
                                )
                    elif cur.id in submod_aliases:
                        sub_name = submod_aliases[cur.id]
                        if chain[0] not in submodule_exports[sub_name]:
                            violations.append(
                                f"{rel}:{node.lineno}: '{cur.id}.{chain[0]}' (agent.{sub_name}) does NOT exist in ns8-core"
                            )

            # Also inspect getattr/hasattr(agent, "...") string probes so dead/fake attributes aren't hidden
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr"):
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    target_obj = node.args[0]
                    attr_name = node.args[1].value
                    if isinstance(target_obj, ast.Name) and (target_obj.id in agent_aliases or target_obj.id == "agent"):
                        if attr_name not in REAL_NS8_AGENT_EXPORTS:
                            violations.append(
                                f"{rel}:{node.lineno}: {node.func.id}(agent, {attr_name!r}) probes non-existent ns8-core attribute"
                            )
                    elif (
                        isinstance(target_obj, ast.Attribute)
                        and isinstance(target_obj.value, ast.Name)
                        and (target_obj.value.id in agent_aliases or target_obj.value.id == "agent")
                        and target_obj.attr in submodule_exports
                    ):
                        if attr_name not in submodule_exports[target_obj.attr]:
                            violations.append(
                                f"{rel}:{node.lineno}: {node.func.id}(agent.{target_obj.attr}, {attr_name!r}) "
                                f"probes non-existent ns8-core attribute"
                            )

    assert not violations, (
        "Non-existent NethServer/ns8-core agent attributes referenced in imageroot/:\n"
        + "\n".join(sorted(set(violations)))
    )

    # Also verify no imageroot script invokes forbidden cluster/list-* tasks (403 under cluster:accountconsumer)
    forbidden_cluster_actions = {"list-user-domains", "list-domain-users", "list-domain-groups"}
    rbac_offenders: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                    if isinstance(arg, ast.Constant) and arg.value in forbidden_cluster_actions:
                        rbac_offenders.append(
                            f"{py_file.relative_to(REPO_ROOT)}:{node.lineno} calls forbidden cluster task {arg.value!r}"
                        )
    assert not rbac_offenders, (
        "Unauthorized cluster task calls under cluster:accountconsumer:\n" + "\n".join(rbac_offenders)
    )


def test_strict_agent_mock_rejects_nonexistent_attributes_and_bad_schemas(ns8_harness) -> None:
    """Self-test ensuring strict conftest agent raises AttributeError on fake attrs and validates task schemas."""
    import jsonschema
    import agent
    import agent.ldapproxy
    import agent.tasks

    for fake_attr in ("read_input", "unbind_user_domains", "get_route_traefik_id", "log_err"):
        with pytest.raises(AttributeError, match="has no attribute"):
            getattr(agent, fake_attr)

    with pytest.raises(AttributeError, match="has no attribute"):
        _ = agent.ldapproxy.Ldapclient

    with pytest.raises(jsonschema.ValidationError):
        agent.tasks.run("module/traefik1", "set-route", data={"instance": "proxmox1", "insecure_skip_verify": True})

    with pytest.raises(jsonschema.ValidationError):
        agent.tasks.run("node/1", "add-public-service", data={"service": "pve", "tcp_ports": [8006]})


def test_harness_detects_missing_dump_env_before_service_start(ns8_harness) -> None:
    """Self-test ensuring ns8_harness catches unflushed set_env before systemctl restart."""
    import subprocess
    import agent

    agent.set_env("TEST_UNFLUSHED", "1")
    subprocess.run(["systemctl", "restart", "proxmox-ve.service"], check=False)
    with pytest.raises(AssertionError, match="NOT flushed via agent.dump_env"):
        ns8_harness.assert_env_dumped()


def test_systemd_service_no_pull_always_and_localhost_port_binding() -> None:
    """Systemd units must avoid --pull=always and bind Traefik port strictly to 127.0.0.1:${TCP_PORT}:8006."""
    service_files = list(IMAGEROOOT.rglob("*.service"))
    assert service_files, "Expected at least proxmox-ve.service under imageroot/systemd/"

    pve_service = IMAGEROOOT / "systemd" / "system" / "proxmox-ve.service"
    assert pve_service.is_file(), f"Missing rootful systemd unit: {pve_service}"

    for svc in service_files:
        content = svc.read_text(encoding="utf-8")
        assert "--pull=always" not in content, (
            f"{svc.relative_to(REPO_ROOT)} uses forbidden '--pull=always' (must use '--pull=missing')"
        )

    pve_content = pve_service.read_text(encoding="utf-8")
    assert "--pull=missing" in pve_content, "proxmox-ve.service should specify --pull=missing"
    assert re.search(
        r"127\.0\.0\.1:\$\{?TCP_PORT\}?:8006", pve_content
    ), "proxmox-ve.service must bind Traefik backend strictly to 127.0.0.1:${TCP_PORT}:8006"

    # Emergency port 8006 must NOT be hardcoded unconditionally as `-p 8006:8006` or `-p 0.0.0.0:8006:8006`
    non_comment_lines = [
        ln.strip() for ln in pve_content.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]
    joined_active = "\n".join(non_comment_lines)
    assert not re.search(
        r"(?:-p|--publish)\s+(?:0\.0\.0\.0:)?8006:8006", joined_active
    ), "Emergency port 8006 must be conditional via ${EMERGENCY_PORT_ARGS}, never unconditionally published!"
    assert "EMERGENCY_PORT_ARGS" in joined_active, (
        "proxmox-ve.service must support conditional emergency port via EMERGENCY_PORT_ARGS"
    )
    assert "ZFS_DEVICE_ARGS" in joined_active, (
        "proxmox-ve.service must support conditional /dev/zfs passthrough via ZFS_DEVICE_ARGS"
    )
    assert "WG_PORT_ARGS" in joined_active, (
        "proxmox-ve.service must support NS8 WireGuard wg0 multi-node Traefik ingress via WG_PORT_ARGS"
    )
    assert "modprobe" in joined_active and "fuse" in joined_active and "tun" in joined_active, (
        "proxmox-ve.service must pre-load fuse and tun kernel modules via ExecStartPre modprobe"
    )


def test_restic_backup_excludes_raw_vm_disks() -> None:
    """state-include.conf and module-dump-state must back up PVE config ONLY, never /var/lib/vz VM disks."""
    state_include = IMAGEROOOT / "etc" / "state-include.conf"
    dump_state = IMAGEROOOT / "bin" / "module-dump-state"
    cleanup_state = IMAGEROOOT / "bin" / "module-cleanup-state"

    assert state_include.is_file(), "Missing imageroot/etc/state-include.conf"
    assert dump_state.is_file(), "Missing imageroot/bin/module-dump-state"
    assert cleanup_state.is_file(), "Missing imageroot/bin/module-cleanup-state"

    include_lines = [
        ln.strip()
        for ln in state_include.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert include_lines, "state-include.conf must list config backup paths"

    forbidden_patterns = (
        r"/var/lib/vz\b",
        r"VM_STORAGE_PATH",
        r"\.qcow2\b",
        r"\.vmdk\b",
        r"\.raw\b",
        r"\bimages/",
    )
    for line in include_lines:
        for pat in forbidden_patterns:
            assert not re.search(pat, line), (
                f"state-include.conf includes forbidden raw VM storage path/pattern ({pat}): {line!r}"
            )

    dump_active_lines = [
        ln.strip()
        for ln in dump_state.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    dump_active = "\n".join(dump_active_lines)
    assert "/var/lib/vz" not in dump_active and "VM_STORAGE_PATH" not in dump_active, (
        "module-dump-state must NEVER copy or dump /var/lib/vz or VM_STORAGE_PATH into Restic state!"
    )
    assert "config.db" in dump_active or "pve-cluster" in dump_active or "/etc/pve" in dump_active, (
        "module-dump-state must dump Proxmox configuration (pmxcfs config.db / /etc/pve)"
    )


def test_lf_only_line_endings_and_root_containerfile() -> None:
    """All files under imageroot/** and pve-container/** (plus build scripts) must use LF-only line endings."""
    assert IMAGEROOOT.is_dir(), "Missing imageroot/"
    assert PVE_CONTAINER.is_dir(), "Missing pve-container/"

    crlf_offenders: list[str] = []
    targets: list[pathlib.Path] = []
    for folder in (IMAGEROOOT, PVE_CONTAINER):
        for p in sorted(folder.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                targets.append(p)
    for extra in (REPO_ROOT / "Containerfile", REPO_ROOT / "build-images.sh", REPO_ROOT / ".gitattributes"):
        if extra.is_file():
            targets.append(extra)

    assert targets, "No files found in imageroot/ or pve-container/"
    for path in targets:
        raw = path.read_bytes()
        if b"\r" in raw:
            crlf_offenders.append(str(path.relative_to(REPO_ROOT)))

    assert not crlf_offenders, f"CRLF (\\r) line endings detected in Linux module files: {crlf_offenders}"

    root_cf = REPO_ROOT / "Containerfile"
    assert root_cf.is_file(), "Root NS8 Containerfile is missing"
    cf_text = root_cf.read_text(encoding="utf-8")
    assert r"s/\r$//" in cf_text, "Root Containerfile must strip \\r via sed -i 's/\\r$//'"
    assert "chmod +x" in cf_text, "Root Containerfile must run chmod +x on imageroot scripts"
    for required_label in (
        "org.nethserver.rootfull",
        "org.nethserver.max-per-node",
        "org.nethserver.tcp-ports-demand",
        "org.nethserver.authorizations",
        "org.nethserver.images",
    ):
        assert required_label in cf_text, f"Root Containerfile missing mandatory label {required_label}"
    assert "traefik@any:routeadm" in cf_text, (
        "Root Containerfile must request traefik@any:routeadm for multi-node NS8 Traefik ingress over wg0"
    )


def test_pve_container_runtime_units_and_scripts() -> None:
    """Verify PVE 9 (Debian 13 Trixie) runtime image, deterministic preinit unit, NAT vmbr0, and CI gates."""
    pve_cf = (PVE_CONTAINER / "Containerfile").read_text(encoding="utf-8")
    assert "debian:trixie" in pve_cf, "pve-container/Containerfile must use Debian 13 (debian:trixie) for Proxmox VE 9"
    assert "debian:bookworm" not in pve_cf, "Stale debian:bookworm base image reference found in pve-container/Containerfile"
    assert "proxmox-archive-keyring-trixie.gpg" in pve_cf, (
        "pve-container/Containerfile must fetch official proxmox-archive-keyring-trixie.gpg"
    )
    assert "Suites: trixie" in pve_cf and "pve-no-subscription" in pve_cf, (
        "pve-container/Containerfile must configure DEB822 Suites: trixie pve-no-subscription repository"
    )
    assert "pve-enterprise.sources" in pve_cf, (
        "pve-container/Containerfile must remove pve-enterprise.sources so PVE 9 shows no unauthorized repo errors"
    )
    assert "STOPSIGNAL SIGRTMIN+3" in pve_cf
    assert "/sbin/init" in pve_cf
    for pkg in ("pve-manager", "qemu-server", "pve-container", "pve-cluster", "corosync", "novnc-pve", "zfsutils-linux"):
        assert pkg in pve_cf, f"pve-container/Containerfile missing required package {pkg}"

    preinit_svc = (PVE_CONTAINER / "ns8-pve-preinit.service").read_text(encoding="utf-8")
    assert "pve-cluster.service" in preinit_svc and "Before=" in preinit_svc
    preinit_sh = (PVE_CONTAINER / "ns8-pve-preinit.sh").read_text(encoding="utf-8")
    assert "vmbr0" in preinit_sh and "10.254.240.1" in preinit_sh
    assert "MASQUERADE" in preinit_sh or "masquerade" in preinit_sh
    assert "unconfined" in preinit_sh

    apitoken_svc = (PVE_CONTAINER / "ns8-pve-apitoken.service").read_text(encoding="utf-8")
    assert "After=" in apitoken_svc and "pvedaemon.service" in apitoken_svc
    apitoken_sh = (PVE_CONTAINER / "ns8-pve-apitoken.sh").read_text(encoding="utf-8")
    assert "ns8-agent@pam" in apitoken_sh
    assert "ns8-api.token" in apitoken_sh
    assert "local-qcow2" in apitoken_sh

    # pmxcfs FUSE mountpoint /etc/pve must be emptied/backed-up prior to mounting and not bind solely to dev lo
    combined_pve_boot = pve_cf + "\n" + preinit_sh
    assert "/etc/pve" in combined_pve_boot, "pve-container must prepare /etc/pve mountpoint for pmxcfs FUSE"
    assert not re.search(r'ip\s+addr\s+add\s+"?\$\{?PVE_NODE_IP\}?/32"?\s+dev\s+lo\b', preinit_sh), (
        "ns8-pve-preinit.sh must NOT bind PVE_NODE_IP to loopback 'dev lo' (breaks pmxcfs/corosync non-loopback check)"
    )

    # CI workflow must include live-boot PVE 9.x version gate, restart persistence, & /access/ticket smoke gate
    ci_wf = (REPO_ROOT / ".github" / "workflows" / "build-images.yml").read_text(encoding="utf-8")
    assert "/etc/pve" in ci_wf and "/access/domains" in ci_wf and "/access/ticket" in ci_wf and "8006" in ci_wf, (
        ".github/workflows/build-images.yml must include live-boot smoke test verifying /etc/pve mount, "
        "pvesh /access/domains + user/ACL, /access/ticket login ticket generation, and https://127.0.0.1:8006"
    )
    assert 'startswith("9.")' in ci_wf or "startswith('9.')" in ci_wf, (
        ".github/workflows/build-images.yml must assert Proxmox VE 9.x version via startswith(\"9.\")"
    )
    assert "podman restart" in ci_wf, (
        ".github/workflows/build-images.yml must test container restart persistence (podman restart)"
    )
    assert "podman network reload" in ci_wf and "sAMAccountName" in ci_wf and "Genera" in ci_wf, (
        ".github/workflows/build-images.yml must smoke-test podman network reload and mixed-case Genera/genera LDAP ticket login"
    )


def test_ui_no_create_success_notification_and_i18n_complete() -> None:
    """UI must never call createSuccessNotificationForApp and must load de+en with mandatory core keys."""
    ui_src = UI_DIR / "src"
    assert ui_src.is_dir(), "Missing ui/src/ directory"

    source_files = list(ui_src.rglob("*.vue")) + list(ui_src.rglob("*.js"))
    assert source_files, "No .vue or .js files found in ui/src/"

    for sf in source_files:
        cleaned = _strip_js_and_html_comments(sf.read_text(encoding="utf-8"))
        assert "createSuccessNotificationForApp" not in cleaned, (
            f"{sf.relative_to(REPO_ROOT)} calls non-existent createSuccessNotificationForApp()!"
        )

    main_js = (ui_src / "main.js").read_text(encoding="utf-8")
    assert "fallbackLocale" in main_js and re.search(r"""fallbackLocale\s*:\s*['"]en['"]""", main_js), (
        "ui/src/main.js must configure fallbackLocale: 'en'"
    )
    assert re.search(r"\bde\b", main_js) and re.search(r"\ben\b", main_js), (
        "ui/src/main.js must load both 'de' and 'en' translation messages"
    )

    for lang in ("en", "de"):
        trans_path = UI_DIR / "public" / "i18n" / lang / "translation.json"
        assert trans_path.is_file(), f"Missing translation file: {trans_path.relative_to(REPO_ROOT)}"
        data = json.loads(trans_path.read_text(encoding="utf-8"))
        for key_path in REQUIRED_CORE_I18N_KEYS:
            val = _get_nested_key(data, key_path)
            assert isinstance(val, str) and val.strip(), (
                f"Missing mandatory NS8 i18n key {'.'.join(key_path)!r} in {trans_path.relative_to(REPO_ROOT)}"
            )

    def _flatten_keys(obj: dict[str, Any], prefix: str = "") -> set[str]:
        keys: set[str] = set()
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                keys |= _flatten_keys(v, full)
            else:
                keys.add(full)
        return keys

    en_keys = _flatten_keys(json.loads((UI_DIR / "public/i18n/en/translation.json").read_text(encoding="utf-8")))
    de_keys = _flatten_keys(json.loads((UI_DIR / "public/i18n/de/translation.json").read_text(encoding="utf-8")))
    assert en_keys == de_keys, f"EN/DE i18n key mismatch: only_en={sorted(en_keys - de_keys)}, only_de={sorted(de_keys - en_keys)}"

    for ui_meta in (
        UI_DIR / "public/metadata.json",
        UI_DIR / "public/i18n/en/translation.json",
        UI_DIR / "public/i18n/de/translation.json",
    ):
        assert "Proxmox VE 8" not in ui_meta.read_text(encoding="utf-8"), (
            f"Stale 'Proxmox VE 8' label found in {ui_meta.relative_to(REPO_ROOT)} (must reflect Proxmox VE 9)"
        )


def _extract_braced_block(source: str, header_pattern: str) -> str:
    """Return text inside balanced `{ ... }` immediately following `header_pattern`."""
    m = re.search(header_pattern, source)
    if not m:
        return ""
    start = m.end()
    depth = 1
    idx = start
    while idx < len(source) and depth > 0:
        if source[idx] == "{":
            depth += 1
        elif source[idx] == "}":
            depth -= 1
        idx += 1
    return source[start : idx - 1]


def test_ui_carbon_icon_components_registered() -> None:
    """Every Carbon icon tag (<*16|20|24|32 />) must be in components, and :icon props in data()/IconService."""
    ui_src = UI_DIR / "src"
    assert ui_src.is_dir(), "Missing ui/src/"

    unregistered: list[str] = []
    for vue_file in sorted(ui_src.rglob("*.vue")):
        text = vue_file.read_text(encoding="utf-8")
        tmpl_match = re.search(r"<template>(.*)</template>", text, flags=re.DOTALL)
        script_match = re.search(r"<script[^>]*>(.*)</script>", text, flags=re.DOTALL)
        if not tmpl_match or not script_match:
            continue
        tmpl = _strip_js_and_html_comments(tmpl_match.group(1))
        script = _strip_js_and_html_comments(script_match.group(1))

        # Match PascalCase Carbon icon tags ending in 16, 20, 24, or 32 (excluding Ns* components)
        icon_tags = set(re.findall(r"<([A-Z][A-Za-z0-9]*(?:16|20|24|32))\b", tmpl))
        if icon_tags:
            comp_block = _extract_braced_block(script, r"components\s*:\s*\{")
            for icon in sorted(icon_tags):
                if not re.search(rf"\b{re.escape(icon)}\b", comp_block):
                    unregistered.append(
                        f"{vue_file.relative_to(REPO_ROOT)}: <{icon} /> missing in components: {{ ... }}"
                    )

        # Match Carbon icons passed as `:icon="IconName20"` props and verify exposure in `data()` or `IconService`
        prop_icons = set(re.findall(r""":icon\s*=\s*['"]([A-Z][A-Za-z0-9]*(?:16|20|24|32))['"]""", tmpl))
        if prop_icons:
            data_block = _extract_braced_block(script, r"data\s*\(\s*\)\s*\{")
            for icon in sorted(prop_icons):
                if not re.search(rf"\b{re.escape(icon)}\b", data_block):
                    unregistered.append(
                        f"{vue_file.relative_to(REPO_ROOT)}: :icon=\"{icon}\" missing in data()"
                    )

    assert not unregistered, "Unregistered @carbon/icons-vue template tags:\n" + "\n".join(unregistered)


def _extract_ui_task_invocations(vue_text: str) -> list[tuple[str, set[str] | None]]:
    """Extract (action_name, top_level_data_keys_or_None) from NS8 createModuleTaskForApp calls."""
    cleaned = _strip_js_and_html_comments(vue_text)
    results: list[tuple[str, set[str] | None]] = []

    # Resolve local const action = "foo-bar" variables if used
    action_vars = dict(
        re.findall(r"""(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*['"]([a-z0-9-]+)['"]""", cleaned)
    )

    for match in re.finditer(r"createModuleTaskForApp\s*\(", cleaned):
        start = match.end()
        # Capture balanced parentheses of createModuleTaskForApp(...)
        depth = 1
        i = start
        while i < len(cleaned) and depth > 0:
            if cleaned[i] == "(":
                depth += 1
            elif cleaned[i] == ")":
                depth -= 1
            i += 1
        call_body = cleaned[start : i - 1]

        # Extract action: "name" or action: varName or shorthand { action, ... }
        act_name: str | None = None
        m_lit = re.search(r"""\baction\s*:\s*['"]([a-z0-9-]+)['"]""", call_body)
        if m_lit:
            act_name = m_lit.group(1)
        else:
            m_var = re.search(r"\baction\s*:\s*([A-Za-z_$][A-Za-z0-9_$]*)", call_body)
            if m_var and m_var.group(1) in action_vars:
                act_name = action_vars[m_var.group(1)]
            elif re.search(r"\{\s*action\s*,", call_body) and "action" in action_vars:
                act_name = action_vars["action"]

        if not act_name:
            continue

        # Extract literal object keys inside `data: { ... }` if an inline object literal is passed
        data_keys: set[str] | None = None
        m_data = re.search(r"\bdata\s*:\s*\{", call_body)
        if m_data:
            b_start = m_data.end()
            b_depth = 1
            j = b_start
            while j < len(call_body) and b_depth > 0:
                if call_body[j] == "{":
                    b_depth += 1
                elif call_body[j] == "}":
                    b_depth -= 1
                j += 1
            obj_body = call_body[b_start : j - 1]
            # Top-level keys only (depth 0 relative to obj_body)
            top_chars: list[str] = []
            sub_depth = 0
            for ch in obj_body:
                if ch in "{[(":
                    sub_depth += 1
                elif ch in "}])":
                    sub_depth -= 1
                elif sub_depth == 0:
                    top_chars.append(ch)
            flat_top = "".join(top_chars)
            keys: set[str] = set()
            for segment in flat_top.split(","):
                seg = segment.strip()
                if not seg or seg.startswith("..."):
                    continue
                m_kv = re.match(r"""^['"]?([A-Za-z_][A-Za-z0-9_]*)['"]?\s*:""", seg)
                if m_kv:
                    keys.add(m_kv.group(1))
                else:
                    m_short = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)$", seg)
                    if m_short:
                        keys.add(m_short.group(1))
            data_keys = keys

        results.append((act_name, data_keys))

    # Also catch string action names passed via helper wrappers if any
    if not results:
        for m in re.finditer(r"""['"]([a-z]+(?:-[a-z0-9]+)+)['"]""", cleaned):
            cand = m.group(1)
            if cand in EXPECTED_UI_MODULE_ACTIONS:
                results.append((cand, None))

    return results


def test_ui_actions_and_payload_keys_match_imageroot_contracts() -> None:
    """Every module action called by UI views must exist in imageroot/actions and match validate-input.json."""
    ui_views = UI_DIR / "src" / "views"
    actions_dir = IMAGEROOOT / "actions"
    assert ui_views.is_dir(), "Missing ui/src/views/"
    assert actions_dir.is_dir(), "Missing imageroot/actions/"

    existing_module_actions = {p.name for p in actions_dir.iterdir() if p.is_dir()}
    seen_module_actions: set[str] = set()
    contract_errors: list[str] = []

    for vue_file in sorted((UI_DIR / "src").rglob("*.vue")):
        invocations = _extract_ui_task_invocations(vue_file.read_text(encoding="utf-8"))
        for action_name, data_keys in invocations:
            if action_name in CORE_NS8_ACTIONS:
                continue
            seen_module_actions.add(action_name)
            if action_name not in existing_module_actions:
                contract_errors.append(
                    f"{vue_file.relative_to(REPO_ROOT)} calls unknown module action {action_name!r}"
                )
                continue

            schema_path = actions_dir / action_name / "validate-input.json"
            if schema_path.is_file() and data_keys is not None and len(data_keys) > 0:
                schema = json.loads(schema_path.read_text(encoding="utf-8"))
                allowed_props = set(schema.get("properties", {}).keys())
                required_props = set(schema.get("required", []))
                if allowed_props and schema.get("additionalProperties", True) is False:
                    unknown = data_keys - allowed_props
                    if unknown:
                        contract_errors.append(
                            f"{vue_file.relative_to(REPO_ROOT)} sends unknown keys {sorted(unknown)} "
                            f"to {action_name} (allowed: {sorted(allowed_props)})"
                        )
                missing_req = required_props - data_keys
                if missing_req:
                    contract_errors.append(
                        f"{vue_file.relative_to(REPO_ROOT)} omits required keys {sorted(missing_req)} "
                        f"for {action_name}"
                    )

    missing_ui_wiring = EXPECTED_UI_MODULE_ACTIONS - seen_module_actions
    assert not missing_ui_wiring, (
        f"UI views are missing task calls for expected backend actions: {sorted(missing_ui_wiring)}"
    )
    assert not contract_errors, "Frontend-Backend action/payload contract mismatches:\n" + "\n".join(contract_errors)

    # v1.2.1: Settings.vue must query NS8 directory users & groups directly via createClusterTaskForApp
    settings_text = _strip_js_and_html_comments((ui_views / "Settings.vue").read_text(encoding="utf-8"))
    assert "createClusterTaskForApp" in settings_text, "Settings.vue must use createClusterTaskForApp for cluster tasks"
    assert "list-domain-users" in settings_text and "list-domain-groups" in settings_text, (
        "Settings.vue must load directory users and groups via cluster list-domain-users & list-domain-groups"
    )
