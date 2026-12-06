"""Functional tests for core NS8 lifecycle, Traefik, Backup-Guard, and AD/LDAP actions.

Covers:
- `create-module`: Deterministic `PVE_NODE_IP=10.254.239.<NODE_ID>` & `PVE_HOSTNAME=pve-node<NODE_ID>`,
  `agent.dump_env()` flush before service enablement.
- `configure-module`: Hostname collision check (`exit_code == 2` + `validation-failed`),
  Traefik HTTPS backend (`https://127.0.0.1:${TCP_PORT}`, `skip_cert_verify: True`),
  conditional emergency port `8006/tcp` firewall + Podman arg toggle, and `dump_env()` ordering.
- `get-configuration`: VM-Backup-Warnampel (`backup_status.warning_active == True` when 0 PVE
  backup jobs, `False` when >= 1 job) and `/dev/kvm` detection.
- `sync-user-domain`: NS8 Samba AD & OpenLDAP realm discovery via `agent.ldapproxy.Ldapclient`
  and realm registration/removal in Proxmox `/access/domains`.
- `restore-module`: Environment restoration with `agent.dump_env()` and node-safe overlay IP.
"""

from __future__ import annotations

import json
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _is_truthy_env(val: str | None) -> bool:
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def test_create_module_sets_deterministic_node_ip_and_dumps_env(ns8_harness) -> None:
    """create-module must compute PVE_NODE_IP=10.254.239.<NODE_ID> and flush dump_env()."""
    ns8_harness.seed_env(NODE_ID="3", MODULE_ID="proxmox1", TCP_PORT="20045")

    res = ns8_harness.run_action("create-module")
    assert res.exit_code == 0, f"create-module failed: {res.stderr}"
    ns8_harness.assert_env_dumped()
    assert ns8_harness.dump_env_calls >= 1, "create-module must call agent.dump_env()"

    assert ns8_harness.disk_env.get("PVE_NODE_IP") == "10.254.239.3"
    assert ns8_harness.disk_env.get("PVE_HOSTNAME") == "pve-node3"
    assert "/var/lib/nethserver/proxmox1/vz" in ns8_harness.disk_env.get("VM_STORAGE_PATH", "")
    assert not _is_truthy_env(ns8_harness.disk_env.get("EMERGENCY_PORT_ENABLED"))


def test_configure_module_hostname_collision_exits_2(ns8_harness) -> None:
    """01hostname-validation must reject an already-used Traefik FQDN with exit code 2."""
    ns8_harness.seed_env(
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
        TCP_PORT="20001",
    )
    ns8_harness.routes_in_use.add("taken-pve.example.org")

    res = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "taken-pve.example.org",
            "lets_encrypt": True,
            "http2https": True,
            "emergency_port_enabled": False,
        },
    )

    assert res.exit_code == 2, f"Expected exit code 2 on hostname collision, got {res.exit_code}"
    assert "validation-failed" in ns8_harness.status_history
    errors = json.loads(res.stdout)
    assert isinstance(errors, list) and len(errors) >= 1
    assert not ns8_harness.traefik_routes, "set-route must NOT execute when 01hostname-validation fails"


def test_configure_module_sets_https_traefik_route_with_skip_cert_verify(ns8_harness) -> None:
    """configure-module must register HTTPS Traefik backend with skip_cert_verify=True for PVE + noVNC."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )

    res = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.example.org",
            "lets_encrypt": True,
            "http2https": True,
            "emergency_port_enabled": False,
        },
    )

    assert res.exit_code == 0, f"configure-module failed: {res.stderr}"
    ns8_harness.assert_env_dumped()

    route = ns8_harness.traefik_routes.get("proxmox1")
    assert route is not None, f"Expected Traefik set-route call for proxmox1, calls={ns8_harness.task_calls}"
    assert route.get("url") == "https://127.0.0.1:20001", (
        f"Traefik backend URL must point to https://127.0.0.1:${{TCP_PORT}}, got {route.get('url')!r}"
    )
    assert route.get("skip_cert_verify") is True, (
        "Traefik route must set skip_cert_verify=True for Proxmox self-signed TLS & noVNC WebSockets"
    )
    assert route.get("host") == "pve.example.org"
    assert route.get("lets_encrypt") is True
    assert route.get("http2https") is True


def test_configure_module_toggles_emergency_port_8006_and_firewall(ns8_harness) -> None:
    """Enabling and disabling emergency_port_enabled must toggle EMERGENCY_PORT_ARGS and firewall 8006/tcp."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )

    # 1. Enable emergency port 8006
    res_on = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.example.org",
            "lets_encrypt": False,
            "http2https": True,
            "emergency_port_enabled": True,
        },
    )
    assert res_on.exit_code == 0, f"configure-module (emergency=True) failed: {res_on.stderr}"
    ns8_harness.assert_env_dumped()
    assert _is_truthy_env(ns8_harness.disk_env.get("EMERGENCY_PORT_ENABLED"))
    assert "8006:8006" in ns8_harness.disk_env.get("EMERGENCY_PORT_ARGS", ""), (
        f"Expected 8006:8006 in EMERGENCY_PORT_ARGS when enabled, got {ns8_harness.disk_env}"
    )
    fw_on_joined = " ".join(" ".join(c) for c in ns8_harness.firewall_calls)
    assert "8006" in fw_on_joined, (
        f"Expected firewall rule opening port 8006/tcp when emergency_port_enabled=True, calls={ns8_harness.firewall_calls}"
    )

    # 2. Disable emergency port 8006
    ns8_harness.firewall_calls.clear()
    res_off = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.example.org",
            "lets_encrypt": False,
            "http2https": True,
            "emergency_port_enabled": False,
        },
    )
    assert res_off.exit_code == 0, f"configure-module (emergency=False) failed: {res_off.stderr}"
    ns8_harness.assert_env_dumped()
    assert not _is_truthy_env(ns8_harness.disk_env.get("EMERGENCY_PORT_ENABLED"))
    assert "8006:8006" not in ns8_harness.disk_env.get("EMERGENCY_PORT_ARGS", ""), (
        "EMERGENCY_PORT_ARGS must be cleared when emergency_port_enabled=False"
    )
    fw_off_joined = " ".join(" ".join(c) for c in ns8_harness.firewall_calls)
    assert "8006" in fw_off_joined or "remove" in fw_off_joined, (
        f"Expected firewall cleanup for port 8006/tcp when disabled, calls={ns8_harness.firewall_calls}"
    )


def test_get_configuration_backup_warning_traffic_light_and_kvm_check(ns8_harness) -> None:
    """get-configuration must activate backup_status.warning_active iff 0 PVE backup jobs exist."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
        FQDN="pve.example.org",
        PVE_FQDN="pve.example.org",
        TRAEFIK_HOST="pve.example.org",
        LETS_ENCRYPT="True",
        HTTP2HTTPS="True",
        EMERGENCY_PORT_ENABLED="False",
    )

    # Case A: 0 backup jobs in Proxmox -> warning_active MUST be True
    ns8_harness.pve_backup_jobs = []
    ns8_harness.set_kvm_available(True)
    res_no_jobs = ns8_harness.run_action("get-configuration")
    assert res_no_jobs.exit_code == 0, f"get-configuration failed: {res_no_jobs.stderr}"
    cfg_a = res_no_jobs.json_output
    assert cfg_a["pve_node_ip"] == "10.254.239.1"
    assert cfg_a["pve_hostname"] == "pve-node1"
    assert cfg_a["tcp_port"] == 20001
    assert cfg_a["kvm_available"] is True
    assert cfg_a["backup_status"] == {
        "has_backup_jobs": False,
        "job_count": 0,
        "warning_active": True,
    }

    # Case B: >= 1 backup job configured in Proxmox -> warning_active MUST be False
    ns8_harness.pve_backup_jobs = [
        {"id": "backup-nightly", "storage": "pbs-nas", "schedule": "02:00", "enabled": 1}
    ]
    ns8_harness.set_kvm_available(False)
    res_with_job = ns8_harness.run_action("get-configuration")
    assert res_with_job.exit_code == 0
    cfg_b = res_with_job.json_output
    assert cfg_b["kvm_available"] is False
    assert cfg_b["backup_status"] == {
        "has_backup_jobs": True,
        "job_count": 1,
        "warning_active": False,
    }


def test_sync_user_domain_registers_and_removes_ns8_ad_realm(ns8_harness) -> None:
    """sync-user-domain must bind NS8 Samba AD / OpenLDAP domain into Proxmox /access/domains."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )

    # Enable Samba AD realm sync
    res_enable = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
        },
    )
    assert res_enable.exit_code == 0, f"sync-user-domain enable failed: {res_enable.stderr}"
    ns8_harness.assert_env_dumped()
    out_enable = res_enable.json_output
    assert out_enable["status"] == "ok"
    assert out_enable["type"] in ("ad", "ldap")
    realm_name = out_enable["realm"]
    assert realm_name, "Expected non-empty Proxmox realm identifier"
    matching_domains = [d for d in ns8_harness.pve_domains if d.get("realm") == realm_name]
    assert matching_domains, (
        f"Expected realm {realm_name!r} to be created in Proxmox /access/domains, got {ns8_harness.pve_domains}"
    )
    created_realm = matching_domains[0]
    # Inside rootful Podman bridge container, 127.0.0.1 is the container itself, not the NS8 host!
    assert created_realm.get("server1") != "127.0.0.1" or bool(created_realm.get("server2")), (
        f"Proxmox realm must reach NS8 host ldapproxy/AD from rootful container (not 127.0.0.1 alone): {created_realm}"
    )

    # Verify agent.bind_user_domains([domain]) was invoked BEFORE Ldapproxy().get_domain(domain)
    bind_indices = [
        idx
        for idx, (etype, payload) in enumerate(ns8_harness.events)
        if etype == "tasks.run" and isinstance(payload, dict) and payload.get("action") == "bind-user-domains"
    ]
    get_dom_indices = [
        idx
        for idx, (etype, payload) in enumerate(ns8_harness.events)
        if etype == "ldapproxy.get_domain" and payload == "ad.example.org"
    ]
    assert bind_indices, "sync-user-domain must call agent.bind_user_domains([domain])"
    if get_dom_indices:
        assert bind_indices[0] < get_dom_indices[0], (
            "agent.bind_user_domains([domain]) MUST be called BEFORE Ldapproxy().get_domain(domain)!"
        )

    # Disable realm sync -> removes realm cleanly
    res_disable = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": False,
            "default_realm": False,
        },
    )
    assert res_disable.exit_code == 0, f"sync-user-domain disable failed: {res_disable.stderr}"
    ns8_harness.assert_env_dumped()
    assert not any(d.get("realm") == realm_name for d in ns8_harness.pve_domains), (
        f"Expected realm {realm_name!r} to be removed from Proxmox /access/domains when enable=False"
    )
    assert ns8_harness.bound_user_domains == []


def test_sync_user_domain_unknown_domain_exits_2_without_binding(ns8_harness) -> None:
    """Unknown NS8 user domain must fail validation with exit code 2 without binding the bogus domain."""
    ns8_harness.seed_env(MODULE_ID="proxmox1", PVE_NODE_IP="10.254.239.1", PVE_HOSTNAME="pve-node1")

    res = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "nonexistent.example.org", "enable": True, "default_realm": False},
    )
    assert res.exit_code == 2, f"Expected exit code 2 for unknown domain, got {res.exit_code}"
    assert "validation-failed" in ns8_harness.status_history
    assert ns8_harness.bound_user_domains == [], "Unknown domain must NOT be bound via bind_user_domains!"


def test_ldapproxy_mock_rejects_unbound_get_domain(ns8_harness) -> None:
    """Self-test ensuring StrictNS8Module Ldapproxy.get_domain fails if domain was not bound first."""
    import agent
    import agent.ldapproxy

    with pytest.raises(AssertionError, match="BEFORE Ldapproxy\\(\\)\\.get_domain"):
        agent.ldapproxy.Ldapproxy().get_domain("ad.example.org")

    # Even if get_domains_list() was called on an older Ldapproxy instance before binding,
    # reusing that stale instance must fail while a fresh Ldapproxy() after binding succeeds:
    stale_lp = agent.ldapproxy.Ldapproxy()
    assert "ad.example.org" in stale_lp.get_domains_list()
    agent.bind_user_domains(["ad.example.org"])

    with pytest.raises(AssertionError, match="BEFORE Ldapproxy"):
        stale_lp.get_domain("ad.example.org")

    fresh_lp = agent.ldapproxy.Ldapproxy()
    dom = fresh_lp.get_domain("ad.example.org")
    assert isinstance(dom, dict) and dom["schema"] == "ad"


def test_pve_api_retries_transient_cfs_lock_pmxcfs_not_online(ns8_harness) -> None:
    """pve_api must retry with backoff when pvesh hits transient 'pve cluster filesystem not online'."""
    import pve_api

    attempts = {"count": 0}

    def flaky_create_domain(cmd: list[str]) -> tuple[int, str, str]:
        attempts["count"] += 1
        if attempts["count"] <= 2:
            return (
                2,
                "",
                "add auth server failed: cfs-lock 'file-domains_cfg' error: pve cluster filesystem not online.\n",
            )
        return 0, json.dumps({"realm": "ad.example.org", "type": "ad"}), ""

    ns8_harness.pvesh_custom[("create", "/access/domains")] = flaky_create_domain
    ns8_harness.sleep_calls.clear()

    result = pve_api.pvesh_create(
        "/access/domains",
        params={"realm": "ad.example.org", "type": "ad", "server1": "10.88.0.1", "domain": "ad.example.org"},
    )
    assert attempts["count"] == 3, f"Expected 3 attempts (2 retries + 1 success), got {attempts['count']}"
    assert len(ns8_harness.sleep_calls) >= 2, "Expected backoff sleep calls between cfs-lock retries"
    assert isinstance(result, dict) and result.get("realm") == "ad.example.org"

    # Persistent failure past max retries must still raise PveApiError
    ns8_harness.pvesh_custom[("create", "/access/domains")] = lambda _cmd: (
        2,
        "",
        "add auth server failed: cfs-lock 'file-domains_cfg' error: pve cluster filesystem not online.\n",
    )
    with pytest.raises(pve_api.PveApiError, match="pve cluster filesystem not online"):
        pve_api.pvesh_create(
            "/access/domains",
            params={"realm": "ad.example.org", "type": "ad", "server1": "10.88.0.1", "domain": "ad.example.org"},
        )


def test_restore_module_preserves_config_and_recomputes_node_identity(ns8_harness) -> None:
    """restore-module must copy restored configuration, flush dump_env(), and keep deterministic node IP."""
    # Simulate restoring onto NODE_ID=2 from a backup taken on node 1
    ns8_harness.seed_env(
        MODULE_ID="proxmox2",
        NODE_ID="2",
        TCP_PORT="20055",
    )
    # Provide previous backup environment in both common NS8 restore conventions:
    # 1) `original_environment` / `environment.bak` file or `environment` keys
    # 2) `ORIGINAL_*` / input JSON dict
    prev_env = {
        "FQDN": "pve-restored.example.org",
        "PVE_FQDN": "pve-restored.example.org",
        "TRAEFIK_HOST": "pve-restored.example.org",
        "LETS_ENCRYPT": "True",
        "HTTP2HTTPS": "True",
        "EMERGENCY_PORT_ENABLED": "False",
        "PVE_NODE_IP": "10.254.239.1",
        "PVE_HOSTNAME": "pve-node1",
    }
    (ns8_harness.state_dir / "environment.restore").write_text(
        "\n".join(f"{k}={v}" for k, v in prev_env.items()) + "\n",
        encoding="utf-8",
    )

    res = ns8_harness.run_action(
        "restore-module",
        input_data={
            "environment": prev_env,
            "original_environment": prev_env,
        },
    )
    assert res.exit_code == 0, f"restore-module failed: {res.stderr}"
    ns8_harness.assert_env_dumped()
    assert ns8_harness.disk_env.get("PVE_NODE_IP") == "10.254.239.2", (
        f"Restored module on NODE_ID=2 must use deterministic 10.254.239.2, got {ns8_harness.disk_env.get('PVE_NODE_IP')}"
    )
    assert ns8_harness.disk_env.get("PVE_HOSTNAME") == "pve-node2"


def test_clone_and_destroy_module_strict_ns8_core_compliance(ns8_harness) -> None:
    """clone-module and destroy-module must execute cleanly against strict upstream ns8-core agent APIs."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox3",
        NODE_ID="3",
        TCP_PORT="20088",
    )
    clone_res = ns8_harness.run_action("clone-module")
    assert clone_res.exit_code == 0, f"clone-module failed: {clone_res.stderr}"
    ns8_harness.assert_env_dumped()
    assert ns8_harness.disk_env.get("PVE_NODE_IP") == "10.254.239.3"

    ns8_harness.traefik_routes["proxmox3"] = {"instance": "proxmox3", "host": "pve3.example.org"}
    ns8_harness.bound_user_domains = ["ad.example.org"]

    destroy_res = ns8_harness.run_action("destroy-module")
    assert destroy_res.exit_code == 0, f"destroy-module failed: {destroy_res.stderr}"
    assert "proxmox3" not in ns8_harness.traefik_routes
    assert ns8_harness.bound_user_domains == []


def test_sync_user_domain_provisions_admin_users_groups_acls_and_ldapproxy_firewall(ns8_harness) -> None:
    """v1.0.3: sync-user-domain must open podman0->ldapproxy firewall, sync realm, and grant Administrator ACLs."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.simulated_ldap_synced_groups = ["admins"]

    res_on = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
            "admin_users": "genera, administrator",
            "admin_groups": "Domain Admins,admins",
        },
    )
    assert res_on.exit_code == 0, f"sync-user-domain (with admin_users/groups) failed: {res_on.stderr}"
    ns8_harness.assert_env_dumped()
    realm = res_on.json_output["realm"]

    # 1. Host firewall rich rule must allow rootful Podman (10.88.0.0/16) -> host ldapproxy port (20100/tcp)
    fw_evidence = " ".join(ns8_harness.rich_rules + [" ".join(c) for c in ns8_harness.firewall_calls])
    assert "10.88.0.0/16" in fw_evidence and "20100" in fw_evidence, (
        f"Expected firewall rule permitting 10.88.0.0/16 -> tcp/20100 ldapproxy, got rich_rules={ns8_harness.rich_rules}, "
        f"firewall_calls={ns8_harness.firewall_calls}"
    )

    # 2. Proxmox realm user/group sync must execute so /etc/pve/user.cfg is populated
    assert any(s.get("realm") == realm for s in ns8_harness.pve_realm_syncs), (
        f"Expected /access/domains/{realm}/sync (or pveum realm sync) execution, got {ns8_harness.pve_realm_syncs}"
    )

    # 3. Explicit admin_users must exist in /etc/pve/user.cfg and hold Administrator ACL on '/'
    user_ids = {u.get("userid") for u in ns8_harness.pve_users}
    for uname in ("genera", "administrator"):
        expected_uid = f"{uname}@{realm}"
        assert expected_uid in user_ids, f"Expected {expected_uid!r} in Proxmox /access/users, got {user_ids}"
        assert any(
            a.get("path") == "/" and a.get("ugid") == expected_uid and a.get("roleid") == "Administrator"
            for a in ns8_harness.pve_acls
        ), f"Expected Administrator ACL on '/' for {expected_uid!r}, got {ns8_harness.pve_acls}"

    # 4. Synced admin_groups matching 'admins' (valid PVE [A-Za-z0-9._-]+ group name) must hold Administrator ACL on '/'
    assert any(
        a.get("path") == "/"
        and a.get("type") == "group"
        and "admins" in str(a.get("ugid", "")).lower()
        and a.get("roleid") == "Administrator"
        for a in ns8_harness.pve_acls
    ), f"Expected Administrator group ACL on '/' for synced admins group, got {ns8_harness.pve_acls}"

    # 5. get-configuration must expose persisted admin_users and admin_groups
    cfg = ns8_harness.run_action("get-configuration").json_output
    assert "genera" in cfg.get("admin_users", "")
    assert "Domain Admins" in cfg.get("admin_groups", "")

    # 6. Disabling realm sync removes the podman0 -> ldapproxy firewall rich rule
    res_off = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "ad.example.org", "enable": False, "default_realm": False},
    )
    assert res_off.exit_code == 0, f"sync-user-domain disable failed: {res_off.stderr}"
    assert not any("20100" in r for r in ns8_harness.rich_rules), (
        f"Expected ldapproxy port 20100 rich rule removed on disable, remaining: {ns8_harness.rich_rules}"
    )


def test_configure_module_sets_root_pam_password_without_cleartext_env(ns8_harness) -> None:
    """v1.0.3: configure-module must apply optional root_password via chpasswd without storing cleartext in env."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    secret_pw = "S3cretRoot!Pass2026"

    res = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.example.org",
            "lets_encrypt": False,
            "http2https": True,
            "emergency_port_enabled": False,
            "root_password": secret_pw,
        },
    )
    assert res.exit_code == 0, f"configure-module with root_password failed: {res.stderr}"
    ns8_harness.assert_env_dumped()

    # Password must have been piped to chpasswd inside proxmox1-pve
    assert any(secret_pw in entry and "root" in entry for entry in ns8_harness.chpasswd_inputs), (
        f"Expected chpasswd inside proxmox1-pve to set root password, got chpasswd_inputs={ns8_harness.chpasswd_inputs}"
    )

    # Cleartext password MUST NEVER appear in state/environment or disk_env!
    env_file_text = ns8_harness.env_file.read_text(encoding="utf-8")
    assert secret_pw not in env_file_text, "SECURITY VIOLATION: cleartext root_password written to state/environment!"
    assert all(secret_pw not in str(v) for v in ns8_harness.disk_env.values()), (
        "SECURITY VIOLATION: cleartext root_password stored in agent environment!"
    )

    cfg = ns8_harness.run_action("get-configuration").json_output
    assert cfg.get("root_password_configured") is True


def test_update_module_20pull_images_cleans_stale_image_and_restarts_service(ns8_harness) -> None:
    """v1.1.0: update-module.d/20pull_images must read agent.env's 1.1.0 image even when os.environ had 1.0.3."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
        PROXMOX_VE_IMAGE="ghcr.io/bls-isp/proxmox-ve:1.0.3",
    )
    # Simulate NS8 core writing the updated v1.1.0 image tag into state/agent.env during update-module
    # while os.environ & state/environment still contain the old 1.0.3 tag!
    (ns8_harness.state_dir / "agent.env").write_text(
        "PROXMOX_VE_IMAGE=ghcr.io/bls-isp/proxmox-ve:1.1.0\n",
        encoding="utf-8",
    )

    pull_script = REPO_ROOT / "imageroot" / "update-module.d" / "20pull_images"
    res = ns8_harness.run_step(pull_script)
    assert res.exit_code == 0, f"20pull_images failed: {res.stderr}"
    ns8_harness.assert_env_dumped()

    # 1. Stale pinned 1.0.3 image must be deleted from state/environment so agent.env's 1.1.0 wins
    env_after = ns8_harness.env_file.read_text(encoding="utf-8")
    assert "proxmox-ve:1.0.3" not in env_after, (
        f"Stale pinned PROXMOX_VE_IMAGE=1.0.3 still present in state/environment:\n{env_after}"
    )

    # 2. podman pull must pull the updated 1.1.0 image from agent.env (never stale os.environ 1.0.3)
    podman_cmds = [" ".join(c) for c in ns8_harness.subprocess_calls if c and c[0] == "podman"]
    assert any("pull" in cmd and "ghcr.io/bls-isp/proxmox-ve:1.1.0" in cmd for cmd in podman_cmds), (
        f"Expected podman pull ghcr.io/bls-isp/proxmox-ve:1.1.0 from agent.env, got {podman_cmds}"
    )
    assert not any("pull" in cmd and "proxmox-ve:1.0.3" in cmd for cmd in podman_cmds), (
        f"20pull_images pulled stale 1.0.3 image from os.environ instead of agent.env: {podman_cmds}"
    )

    # 3. systemctl try-restart / restart must restart proxmox-ve.service onto the new image
    sys_cmds = [" ".join(c) for c in ns8_harness.systemctl_calls]
    assert any(("try-restart" in cmd or "restart" in cmd) and "proxmox-ve" in cmd for cmd in sys_cmds), (
        f"Expected systemctl try-restart/restart proxmox-ve.service in 20pull_images, got {sys_cmds}"
    )


def test_list_domain_principals_full_listing_search_limit_and_unknown_domain(ns8_harness) -> None:
    """v1.2.0: list-domain-principals must query NS8 directory users/groups, filter by search, and reject unknown domain."""
    # Ensure it works BEFORE bind_user_domains has ever been called!
    assert ns8_harness.bound_user_domains == []

    # 1. Full listing for ad.example.org
    res_all = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "ad.example.org", "search": "", "limit": 500},
    )
    assert res_all.exit_code == 0, f"list-domain-principals failed: {res_all.stderr}"
    out_all = res_all.json_output
    assert out_all["domain"] == "ad.example.org"
    assert out_all["schema"] == "ad"
    assert out_all["total_users"] == 4
    assert out_all["total_groups"] == 3
    users_by_name = {u["user"]: u for u in out_all["users"]}
    assert users_by_name["genera"]["display_name"] == "General Admin"
    assert users_by_name["jdoe"]["mail"] == "jane.doe@sales.example.org"
    assert users_by_name["disabled_svc"]["locked"] is True

    groups_by_name = {g["group"]: g for g in out_all["groups"]}
    assert groups_by_name["Domain Admins"]["member_count"] == 2
    assert "Designated administrators" in groups_by_name["Domain Admins"]["description"]

    # 2. Case-insensitive substring search across user mail / display_name and group description
    res_mail = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "ad.example.org", "search": "SALES.EXAMPLE", "limit": 500},
    )
    assert res_mail.exit_code == 0
    out_mail = res_mail.json_output
    assert [u["user"] for u in out_mail["users"]] == ["jdoe"]
    assert out_mail["groups"] == []

    res_grp = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "ad.example.org", "search": "designated", "limit": 500},
    )
    assert res_grp.exit_code == 0
    out_grp = res_grp.json_output
    assert [g["group"] for g in out_grp["groups"]] == ["Domain Admins"]

    # 3. Limit capping
    res_lim = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "ad.example.org", "search": "", "limit": 2},
    )
    assert res_lim.exit_code == 0
    assert len(res_lim.json_output["users"]) == 2

    # 4. OpenLDAP (rfc2307) domain listing works identically via LdapclientRfc2307
    res_ldap = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "ldap.example.org", "search": "", "limit": 500},
    )
    assert res_ldap.exit_code == 0, f"rfc2307 list-domain-principals failed: {res_ldap.stderr}"
    out_ldap = res_ldap.json_output
    assert out_ldap["schema"] == "rfc2307"
    assert out_ldap["users"][0]["user"] == "ladmin"
    assert out_ldap["users"][0]["mail"] == "ladmin@ldap.example.org"

    # 5. Unknown domain and empty domain exit 2 with validation-failed
    res_unknown = ns8_harness.run_action(
        "list-domain-principals",
        input_data={"domain": "unknown.example.org"},
    )
    assert res_unknown.exit_code == 2
    assert "validation-failed" in ns8_harness.status_history


def test_cluster_rbac_blocks_forbidden_cluster_tasks_and_enforces_ldapclient_signatures(ns8_harness) -> None:
    """v1.2.1: cluster:accountconsumer must 403 on cluster/list-* tasks and Ldapclient.__enter__ returns None."""
    import agent
    import agent.ldapclient
    import agent.ldapproxy
    import agent.tasks

    for forbidden_action in ("list-user-domains", "list-domain-users", "list-domain-groups"):
        with pytest.raises(RuntimeError, match="403 Forbidden"):
            agent.tasks.run(agent_id="cluster", action=forbidden_action, data={"domain": "ad.example.org"})

    agent.bind_user_domains(["ad.example.org"])
    dom_cfg = agent.ldapproxy.Ldapproxy().get_domain("ad.example.org")
    assert dom_cfg is not None

    lc = agent.ldapclient.Ldapclient.factory(**dom_cfg)
    with lc as entered_val:
        assert entered_val is None, "Upstream LdapclientBase.__enter__ returns None (not self)!"
        users_no_extra = lc.list_users(extra_info=False)
        assert "mail" not in users_no_extra[0]
        users_extra = lc.list_users(extra_info=True)
        assert users_extra[0]["mail"] == "genera@example.org"
        with pytest.raises(TypeError):
            lc.list_groups(True)  # type: ignore[call-arg]


def test_sync_user_domain_accepts_array_principals_and_custom_pve_role(ns8_harness) -> None:
    """v1.2.0: sync-user-domain must accept array admin_users/admin_groups and grant selected pve_role."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.simulated_ldap_synced_groups = ["VmOperators"]

    res = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
            "admin_users": ["jdoe"],
            "admin_groups": ["Domain Admins", "VmOperators"],
            "pve_role": "PVEVMAdmin",
        },
    )
    assert res.exit_code == 0, f"sync-user-domain array/pve_role failed: {res.stderr}"
    ns8_harness.assert_env_dumped()
    out = res.json_output
    realm = out["realm"]

    assert out["status"] == "ok"
    assert out["pve_role"] == "PVEVMAdmin"
    assert isinstance(out.get("synced_admins"), list) and f"jdoe@{realm}" in out["synced_admins"]
    # 'Domain Admins' members ('genera', 'administrator') resolved via Ldapclient.get_group must also be provisioned!
    assert f"genera@{realm}" in out["synced_admins"]
    assert isinstance(out.get("synced_groups"), list)

    # Verify PVEVMAdmin role (not hardcoded Administrator) granted on '/'
    assert any(
        a.get("path") == "/" and a.get("ugid") == f"jdoe@{realm}" and a.get("roleid") == "PVEVMAdmin"
        for a in ns8_harness.pve_acls
    ), f"Expected PVEVMAdmin user ACL for jdoe@{realm}, got {ns8_harness.pve_acls}"
    assert any(
        a.get("path") == "/"
        and a.get("type") == "group"
        and "vmoperators" in str(a.get("ugid", "")).lower()
        and a.get("roleid") == "PVEVMAdmin"
        for a in ns8_harness.pve_acls
    ), f"Expected PVEVMAdmin group ACL for VmOperators, got {ns8_harness.pve_acls}"

    # Verify get-configuration exposes admin_users_list, admin_groups_list, and pve_role
    cfg = ns8_harness.run_action("get-configuration").json_output
    assert cfg["pve_role"] == "PVEVMAdmin"
    assert cfg["admin_users_list"] == ["jdoe"]
    assert "Domain Admins" in cfg["admin_groups_list"] and "VmOperators" in cfg["admin_groups_list"]


def test_podman_network_reload_runs_after_firewall_changes_and_recovers_unreachable_port(ns8_harness) -> None:
    """v1.2.2: podman network reload must run after every fwadm/firewalld change to prevent 504 timeouts."""
    import pve_api

    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )

    # 1. configure-module (40firewall) must reload podman network after firewall rule changes
    ns8_harness.events.clear()
    res_cfg = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.example.org",
            "lets_encrypt": False,
            "http2https": True,
            "emergency_port_enabled": True,
        },
    )
    assert res_cfg.exit_code == 0, f"configure-module failed: {res_cfg.stderr}"
    fw_idx = max(
        idx
        for idx, (et, p) in enumerate(ns8_harness.events)
        if et == "tasks.run" and isinstance(p, dict) and p.get("action") == "add-public-service"
    )
    reload_indices = [idx for idx, (et, _) in enumerate(ns8_harness.events) if et == "podman.network.reload"]
    assert reload_indices and reload_indices[-1] > fw_idx, (
        f"Expected podman network reload AFTER add-public-service in 40firewall, events={ns8_harness.events}"
    )

    # 2. sync-user-domain (20sync_realm) must reload podman network after add-rich-rules & remove-rich-rules
    ns8_harness.events.clear()
    ns8_harness.podman_network_reloads.clear()
    res_sync = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "ad.example.org", "enable": True, "default_realm": True, "admin_users": ["genera"]},
    )
    assert res_sync.exit_code == 0, f"sync-user-domain failed: {res_sync.stderr}"
    rich_idx = max(
        idx
        for idx, (et, p) in enumerate(ns8_harness.events)
        if et == "tasks.run" and isinstance(p, dict) and p.get("action") == "add-rich-rules"
    )
    sync_reloads = [idx for idx, (et, _) in enumerate(ns8_harness.events) if et == "podman.network.reload"]
    assert sync_reloads and max(sync_reloads) > rich_idx, (
        "Expected podman network reload IMMEDIATELY AFTER add-rich-rules in 20sync_realm!"
    )

    # 3. Fallback recovery: if https://127.0.0.1:${TCP_PORT}/api2/json/version stays unreachable, restart service
    ns8_harness.pve_https_reachable = False
    ns8_harness.systemctl_calls.clear()
    pve_api.reload_container_network("proxmox1")
    sys_cmds = [" ".join(c) for c in ns8_harness.systemctl_calls]
    assert any("restart" in c and "proxmox-ve" in c for c in sys_cmds), (
        f"Expected reload_container_network to restart proxmox-ve.service when HTTPS port remains unreachable: {sys_cmds}"
    )


def test_sync_user_domain_migrates_legacy_ad_realm_to_ldap_samaccountname(ns8_harness) -> None:
    """v1.2.2: Samba AD realms must use PVE::Auth::LDAP (user_attr=sAMAccountName) and migrate existing type=ad realms."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    # Seed legacy v1.2.1 'type: ad' realm in Proxmox /access/domains
    ns8_harness.pve_domains.append(
        {"realm": "ad.example.org", "type": "ad", "domain": "ad.example.org", "server1": "10.88.0.1"}
    )

    res = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
            "admin_users": ["genera"],
            "admin_groups": ["Domain Admins", "admins"],
        },
    )
    assert res.exit_code == 0, f"AD->LDAP realm migration failed: {res.stderr}"
    realm = res.json_output["realm"]

    # Must have deleted the old type=ad realm first and recreated as type=ldap + user_attr=sAMAccountName
    assert any(v == "delete" and p == f"/access/domains/{realm}" for v, p, _ in ns8_harness.pvesh_calls), (
        f"Expected pvesh delete /access/domains/{realm} before recreating legacy type=ad as type=ldap"
    )
    migrated = next(d for d in ns8_harness.pve_domains if d.get("realm") == realm)
    assert migrated.get("type") == "ldap", f"Expected Samba AD realm to use search-then-bind type='ldap', got {migrated}"
    assert migrated.get("user_attr") == "sAMAccountName", (
        f"Expected user_attr='sAMAccountName' on Samba AD LDAP realm, got {migrated}"
    )
    assert "domain" not in migrated, f"PVE::Auth::LDAP rejects 'domain' property: {migrated}"
    assert migrated.get("base_dn") and migrated.get("bind_dn")
    assert any(u.get("userid") == f"genera@{realm}" for u in ns8_harness.pve_users)


def test_multinode_wg0_port_binding_and_remote_traefik_instance_routing(ns8_harness) -> None:
    """v1.2.2: Node 2 module must bind WG_PORT_ARGS on wg0 and support routing via Node 1's traefik1 over wg0."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="2",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.2",
        PVE_HOSTNAME="pve-node2",
    )
    ns8_harness.traefik_agent_id = "module/traefik2"
    ns8_harness.redis.kv["node/2/default_instance/traefik"] = "traefik2"
    ns8_harness.redis.hashes["node/2/vpn"] = {
        "ip_address": "10.5.4.2",
        "public_key": "mock-pub-node2",
        "endpoint": "10.24.30.252:55820",
    }
    for iface in ns8_harness.host_interfaces:
        if iface["ifname"] == "wg0":
            iface["addr_info"] = [{"family": "inet", "local": "10.5.4.2", "prefixlen": 24}]
    ns8_harness.traefik_providers = [
        {"module_id": "traefik1", "node": "1", "module_seq": 1, "transport": "http", "ui_name": "Public Ingress"},
        {"module_id": "traefik2", "node": "2", "module_seq": 2, "transport": "http", "ui_name": "Node 2 Traefik"},
    ]

    res = ns8_harness.run_action(
        "configure-module",
        input_data={
            "fqdn": "pve.bls-isp.net",
            "lets_encrypt": True,
            "http2https": True,
            "emergency_port_enabled": False,
            "traefik_instance": "traefik1",
        },
    )
    assert res.exit_code == 0, f"Multi-node traefik_instance configure-module failed: {res.stderr}"
    ns8_harness.assert_env_dumped()

    # 1. WG_PORT_ARGS must bind 10.5.4.2:20001:8006 on wg0
    wg_port_args = ns8_harness.disk_env.get("WG_PORT_ARGS", "")
    assert "10.5.4.2:" in wg_port_args and ":8006" in wg_port_args, (
        f"Expected WG_PORT_ARGS binding 10.5.4.2:${{TCP_PORT}}:8006 on wg0, got {wg_port_args!r}"
    )

    # 2. set-route must target module/traefik1 with backend URL https://10.5.4.2:20001 over wg0
    remote_route = ns8_harness.traefik_routes_by_agent.get(("module/traefik1", "proxmox1"))
    assert remote_route is not None, (
        f"Expected set-route on module/traefik1, got routes={ns8_harness.traefik_routes_by_agent}"
    )
    assert remote_route["url"] == "https://10.5.4.2:20001"
    assert remote_route["skip_cert_verify"] is True
    assert remote_route["host"] == "pve.bls-isp.net"

    # 3. get-configuration must expose traefik_instance and available_traefik_instances
    cfg = ns8_harness.run_action("get-configuration").json_output
    assert cfg["traefik_instance"] == "traefik1"
    by_inst = {item["instance"]: item for item in cfg["available_traefik_instances"]}
    assert by_inst["traefik1"]["node_id"] == 1 and by_inst["traefik1"]["is_local"] is False
    assert by_inst["traefik2"]["node_id"] == 2 and by_inst["traefik2"]["is_local"] is True


def test_default_realm_persisted_in_env_and_returned_by_get_configuration(ns8_harness) -> None:
    """v1.2.3: default_realm must default to True and persist across sync-user-domain + get-configuration."""
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )

    # Fresh module defaults default_realm to True so reloading Settings.vue never strips default=1
    cfg_initial = ns8_harness.run_action("get-configuration").json_output
    assert cfg_initial["default_realm"] is True

    # Explicit default_realm=False persists False
    res_false = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "ad.example.org", "enable": True, "default_realm": False, "admin_users": ["genera"]},
    )
    assert res_false.exit_code == 0, f"sync-user-domain (default_realm=False) failed: {res_false.stderr}"
    ns8_harness.assert_env_dumped()
    assert ns8_harness.run_action("get-configuration").json_output["default_realm"] is False

    # Re-enabling default_realm=True persists True and sets default=1 on the Proxmox realm
    res_true = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "ad.example.org", "enable": True, "default_realm": True, "admin_users": ["genera"]},
    )
    assert res_true.exit_code == 0
    ns8_harness.assert_env_dumped()
    assert ns8_harness.run_action("get-configuration").json_output["default_realm"] is True
    dom = next(d for d in ns8_harness.pve_domains if d.get("realm") == "ad.example.org")
    assert str(dom.get("default")) in ("1", "True", "true")


def test_sync_user_domain_deduplicates_case_variant_users_preventing_401_collision(ns8_harness) -> None:
    """v1.2.3: 20sync_realm must deduplicate Genera@... vs genera@... collisions so case-sensitive=0 login succeeds."""
    import pve_api

    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    # 1. Verify PVE 9.3's exact 401 failure when duplicate case-variants exist on a case-sensitive=0 realm
    ns8_harness.pve_domains.append(
        {
            "realm": "ad.example.org",
            "type": "ldap",
            "base_dn": "DC=ad,DC=example,DC=org",
            "user_attr": "sAMAccountName",
            "case-sensitive": "0",
        }
    )
    ns8_harness.pve_users.extend(
        [
            {"userid": "Genera@ad.example.org", "enable": 1},
            {"userid": "genera@ad.example.org", "enable": 1},
        ]
    )
    with pytest.raises(pve_api.PveApiError, match="ambiguous case insensitive match"):
        pve_api.pvesh_create(
            "/access/ticket",
            params={"username": "genera", "realm": "ad.example.org", "password": "secret"},
        )

    # 2. Simulate AD returning mixed-case 'Genera' on /sync while admin_users passes lowercase 'genera'
    ns8_harness.simulated_ldap_synced_users = ["Genera"]
    res = ns8_harness.run_action(
        "sync-user-domain",
        input_data={
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
            "admin_users": ["genera"],
            "admin_groups": [],
        },
    )
    assert res.exit_code == 0, f"sync-user-domain case-dedup failed: {res.stderr}"

    # Must have cleaned up duplicate so strictly 1 case-insensitive entry remains in /access/users!
    matching_users = [
        u["userid"] for u in ns8_harness.pve_users if str(u.get("userid", "")).lower() == "genera@ad.example.org"
    ]
    assert len(matching_users) == 1, f"Expected strictly 1 canonical user entry after dedup, got {matching_users}"
    canonical_uid = matching_users[0]

    # Both lowercase 'genera' and mixed-case 'Genera' ticket logins MUST now succeed 200 OK!
    for login_name in ("genera", "Genera"):
        ticket_resp = pve_api.pvesh_create(
            "/access/ticket",
            params={"username": login_name, "realm": "ad.example.org", "password": "secret"},
        )
        assert ticket_resp["username"] == canonical_uid
        assert ticket_resp["ticket"].startswith(f"PVE:{canonical_uid}:")


def test_upgrade_repairs_missing_firewalld_trusted_source_even_when_rich_rule_matches(ns8_harness) -> None:
    """v1.2.3: _apply_ldapproxy_firewall_rule must repair missing --zone=trusted 10.88.0.0/16 on upgraded nodes."""
    existing_rule = "rule family=ipv4 source address=10.88.0.0/16 port port=20100 protocol=tcp accept"
    ns8_harness.seed_env(
        MODULE_ID="proxmox1",
        NODE_ID="1",
        TCP_PORT="20001",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
        LDAPPROXY_RICH_RULE=existing_rule,
    )
    ns8_harness.rich_rules.append(existing_rule)
    # Simulate upgraded v1.2.1 node where rich_rule already existed in public zone,
    # BUT trusted_sources is still missing 10.88.0.0/16!
    ns8_harness.trusted_sources.clear()
    ns8_harness.podman_network_reloads.clear()

    res = ns8_harness.run_action(
        "sync-user-domain",
        input_data={"domain": "ad.example.org", "enable": True, "default_realm": True, "admin_users": ["genera"]},
    )
    assert res.exit_code == 0, f"sync-user-domain trusted-zone repair failed: {res.stderr}"
    assert "10.88.0.0/16" in ns8_harness.trusted_sources, (
        f"Expected 10.88.0.0/16 added to firewalld trusted zone even when LDAPPROXY_RICH_RULE matched, "
        f"firewall_calls={ns8_harness.firewall_calls}"
    )
    fw_joined = [" ".join(c) for c in ns8_harness.firewall_calls]
    assert any("--permanent" in c and "--zone=trusted" in c and "10.88.0.0/16" in c for c in fw_joined), (
        f"Expected --permanent --zone=trusted --add-source=10.88.0.0/16 in firewall_calls: {fw_joined}"
    )
    assert ns8_harness.podman_network_reloads, (
        "Expected podman network reload after repairing missing firewalld trusted source!"
    )
