"""JSON Schema validation tests for all validate-input.json & validate-output.json files.

Validates:
1. Every expected action schema in `imageroot/actions/*` exists and is a
   syntactically & structurally valid JSON Schema.
2. Canonical valid sample payloads PASS validation and malformed payloads FAIL
   validation for every input and output schema.
3. Live JSON outputs produced by running the actual action scripts under
   `ns8_harness` strictly conform to their `validate-output.json` schemas.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import jsonschema
import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ACTIONS_DIR = REPO_ROOT / "imageroot" / "actions"

EXPECTED_INPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "configure-module": {
        "valid": {
            "fqdn": "pve.example.org",
            "lets_encrypt": True,
            "http2https": True,
            "emergency_port_enabled": False,
            "root_password": "",
            "traefik_instance": "traefik1",
        },
        "invalid": {
            "fqdn": 12345,
            "lets_encrypt": "not-a-bool",
        },
    },
    "list-domain-principals": {
        "valid": {
            "domain": "ad.example.org",
            "search": "genera",
            "limit": 500,
        },
        "invalid": {
            "domain": 123,
            "limit": "five-hundred",
        },
    },
    "sync-user-domain": {
        "valid": {
            "domain": "ad.example.org",
            "enable": True,
            "default_realm": True,
            "admin_users": ["genera", "administrator"],
            "admin_groups": ["Domain Admins", "admins"],
            "pve_role": "Administrator",
        },
        "invalid": {
            "domain": 999,
            "enable": "yes",
        },
    },
    "configure-lan-bridge": {
        "valid": {
            "enabled": True,
            "host_nic": "eth0",
            "rollback_timeout_sec": 60,
        },
        "invalid": {
            "enabled": "true",
            "rollback_timeout_sec": "sixty",
        },
    },
    "configure-zfs": {
        "valid": {
            "install_zfs": True,
            "enable_passthrough": True,
            "import_or_create_pool": "tank",
            "disk_device": "/dev/sdb",
            "register_in_pve": True,
        },
        "invalid": {
            "install_zfs": "yes",
            "enable_passthrough": 123,
        },
    },
    "configure-multinode": {
        "valid": {
            "mode": "corosync-lan",
            "cluster_name": "ns8-pve",
            "target_peer_pve_ip": "10.254.239.2",
            "join_fingerprint": "AA:BB:CC:DD",
            "join_token_or_password": "secret",
            "pdm_url": "https://pdm.example.org:8443",
            "allow_high_latency_override": False,
        },
        "invalid": {
            "mode": "invalid-cluster-mode-xyz",
            "allow_high_latency_override": "no",
        },
    },
}

EXPECTED_OUTPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "get-configuration": {
        "valid": {
            "fqdn": "pve.example.org",
            "lets_encrypt": True,
            "http2https": True,
            "emergency_port_enabled": False,
            "tcp_port": 20001,
            "pve_node_ip": "10.254.239.1",
            "pve_hostname": "pve-node1",
            "pve_url": "https://pve.example.org",
            "kvm_available": True,
            "pve_running": True,
            "user_domain": "ad.example.org",
            "ad_sync_enabled": True,
            "default_realm": True,
            "admin_users": "genera",
            "admin_groups": "Domain Admins,admins,administrators",
            "admin_users_list": ["genera"],
            "admin_groups_list": ["Domain Admins", "admins", "administrators"],
            "pve_role": "Administrator",
            "root_password_configured": True,
            "traefik_instance": "traefik1",
            "available_traefik_instances": [
                {
                    "instance": "traefik1",
                    "node_id": 1,
                    "is_local": True,
                }
            ],
            "backup_status": {
                "has_backup_jobs": False,
                "job_count": 0,
                "warning_active": True,
            },
        },
        "invalid": {
            "tcp_port": "not-an-int",
            "backup_status": "invalid",
        },
    },
    "list-domain-principals": {
        "valid": {
            "domain": "ad.example.org",
            "schema": "ad",
            "total_users": 2,
            "total_groups": 1,
            "users": [
                {
                    "user": "genera",
                    "display_name": "General Admin",
                    "mail": "genera@example.org",
                    "locked": False,
                }
            ],
            "groups": [
                {
                    "group": "Domain Admins",
                    "description": "Designated administrators of the domain",
                    "member_count": 2,
                }
            ],
        },
        "invalid": {
            "domain": 123,
            "users": "not-a-list",
        },
    },
    "sync-user-domain": {
        "valid": {
            "status": "ok",
            "realm": "ad.example.org",
            "type": "ad",
            "pve_role": "Administrator",
            "synced_admins": ["genera@ad.example.org"],
            "synced_groups": ["admins-ad.example.org"],
        },
        "invalid": {
            "status": 123,
            "realm": None,
        },
    },
    "get-network-config": {
        "valid": {
            "mode": "nat",
            "bridge_name": "",
            "bridged_nic": "",
            "rollback_pending": False,
            "rollback_deadline_epoch": 0,
            "interfaces": [
                {
                    "name": "eth0",
                    "mac": "52:54:00:12:34:56",
                    "ipv4": "192.168.10.15/24",
                    "is_default_gw": True,
                    "operstate": "UP",
                }
            ],
        },
        "invalid": {
            "mode": "unknown-mode",
            "rollback_pending": "false",
        },
    },
    "configure-lan-bridge": {
        "valid": {
            "status": "pending_confirmation",
            "bridge_name": "br-pve0",
            "rollback_deadline_epoch": 1700000060,
        },
        "invalid": {
            "status": 999,
            "rollback_deadline_epoch": "soon",
        },
    },
    "confirm-lan-bridge": {
        "valid": {
            "status": "confirmed",
            "bridge_name": "br-pve0",
        },
        "invalid": {
            "status": [],
        },
    },
    "get-zfs-status": {
        "valid": {
            "os_id": "rocky",
            "secure_boot_enabled": False,
            "zfs_installed": True,
            "zfs_module_loaded": True,
            "dev_zfs_present": True,
            "zfs_passthrough_enabled": True,
            "pools": [
                {
                    "name": "tank",
                    "size": "1T",
                    "free": "990G",
                    "health": "ONLINE",
                    "pve_registered": True,
                }
            ],
            "available_disks": [
                {
                    "device": "/dev/sdb",
                    "size": "500G",
                    "model": "QEMU HARDDISK",
                }
            ],
        },
        "invalid": {
            "secure_boot_enabled": "nope",
            "pools": "none",
        },
    },
    "configure-zfs": {
        "valid": {
            "status": "ok",
            "zfs_module_loaded": True,
            "pool": "tank",
        },
        "invalid": {
            "zfs_module_loaded": "yes",
        },
    },
    "get-multinode-status": {
        "valid": {
            "local_node_id": 1,
            "local_pve_ip": "10.254.239.1",
            "local_wg_ip": "10.5.4.1",
            "mode": "standalone",
            "cluster_name": "",
            "pdm_url": "",
            "peers": [
                {
                    "node_id": 2,
                    "wg_ip": "10.5.4.2",
                    "pve_overlay_ip": "10.254.239.2",
                    "rtt_ms": 1.4,
                    "recommended_mode": "corosync-lan",
                    "reachable": True,
                }
            ],
        },
        "invalid": {
            "local_node_id": "one",
            "mode": "bogus-mode",
        },
    },
    "configure-multinode": {
        "valid": {
            "status": "ok",
            "mode": "wan-federation",
            "overlay_active": True,
        },
        "invalid": {
            "overlay_active": "true",
        },
    },
}


def _load_and_check_schema(schema_path: pathlib.Path) -> dict[str, Any]:
    assert schema_path.is_file(), f"Missing JSON schema file: {schema_path.relative_to(REPO_ROOT)}"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)
    return schema


def test_all_discovered_schemas_are_valid_json_schema() -> None:
    """Every validate-input.json and validate-output.json in imageroot/actions must be valid JSON Schema."""
    assert ACTIONS_DIR.is_dir(), "Missing imageroot/actions/"
    schema_files = sorted(ACTIONS_DIR.glob("*/validate-*.json"))
    assert schema_files, "No validate-*.json schema files found under imageroot/actions/"

    for sf in schema_files:
        _load_and_check_schema(sf)


@pytest.mark.parametrize("action_name", sorted(EXPECTED_INPUT_SCHEMAS.keys()))
def test_validate_input_schemas(action_name: str) -> None:
    """Validate sample valid and invalid inputs against every expected validate-input.json."""
    schema_path = ACTIONS_DIR / action_name / "validate-input.json"
    schema = _load_and_check_schema(schema_path)
    cases = EXPECTED_INPUT_SCHEMAS[action_name]

    jsonschema.validate(instance=cases["valid"], schema=schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=cases["invalid"], schema=schema)


@pytest.mark.parametrize("action_name", sorted(EXPECTED_OUTPUT_SCHEMAS.keys()))
def test_validate_output_schemas(action_name: str) -> None:
    """Validate sample valid and invalid outputs against every expected validate-output.json."""
    schema_path = ACTIONS_DIR / action_name / "validate-output.json"
    schema = _load_and_check_schema(schema_path)
    cases = EXPECTED_OUTPUT_SCHEMAS[action_name]

    jsonschema.validate(instance=cases["valid"], schema=schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=cases["invalid"], schema=schema)


@pytest.mark.parametrize(
    "read_action",
    [
        "get-configuration",
        "get-network-config",
        "get-zfs-status",
        "get-multinode-status",
    ],
)
def test_live_read_action_outputs_match_validate_output_schema(ns8_harness, read_action: str) -> None:
    """Execute read actions under ns8_harness and validate their real JSON output against validate-output.json."""
    ns8_harness.seed_env(
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
        PVE_FQDN="pve.example.org",
        TRAEFIK_HOST="pve.example.org",
        FQDN="pve.example.org",
        LETS_ENCRYPT="True",
        HTTP2HTTPS="True",
        EMERGENCY_PORT_ENABLED="False",
    )
    res = ns8_harness.run_action(read_action)
    assert res.exit_code == 0, f"{read_action} failed with stderr: {res.stderr}"
    payload = res.json_output
    assert isinstance(payload, dict), f"{read_action} did not emit a JSON object: {res.stdout!r}"

    schema = _load_and_check_schema(ACTIONS_DIR / read_action / "validate-output.json")
    jsonschema.validate(instance=payload, schema=schema)


@pytest.mark.parametrize(
    "write_action,input_payload",
    [
        ("list-domain-principals", {"domain": "ad.example.org", "search": "", "limit": 500}),
        (
            "sync-user-domain",
            {
                "domain": "ad.example.org",
                "enable": True,
                "default_realm": True,
                "admin_users": ["genera"],
                "admin_groups": ["Domain Admins", "admins"],
                "pve_role": "Administrator",
            },
        ),
        ("configure-lan-bridge", {"enabled": True, "host_nic": "eth0", "rollback_timeout_sec": 60}),
        ("confirm-lan-bridge", {}),
        (
            "configure-zfs",
            {
                "install_zfs": True,
                "enable_passthrough": True,
                "import_or_create_pool": "tank",
                "disk_device": "/dev/sdb",
                "register_in_pve": True,
            },
        ),
        (
            "configure-multinode",
            {
                "mode": "wan-federation",
                "cluster_name": "",
                "target_peer_pve_ip": "10.254.239.2",
                "join_fingerprint": "",
                "join_token_or_password": "token",
                "pdm_url": "https://pdm.example.org:8443",
                "allow_high_latency_override": False,
            },
        ),
    ],
)
def test_live_write_action_outputs_match_validate_output_schema(
    ns8_harness, write_action: str, input_payload: dict[str, Any]
) -> None:
    """Execute mutating actions under ns8_harness and validate their real JSON output against validate-output.json."""
    ns8_harness.seed_env(
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.set_secure_boot(False)
    res = ns8_harness.run_action(write_action, input_data=input_payload)
    assert res.exit_code == 0, f"{write_action} failed with stderr: {res.stderr} / stdout: {res.stdout}"
    payload = res.json_output
    assert isinstance(payload, dict), f"{write_action} did not emit a JSON object: {res.stdout!r}"

    schema = _load_and_check_schema(ACTIONS_DIR / write_action / "validate-output.json")
    jsonschema.validate(instance=payload, schema=schema)
