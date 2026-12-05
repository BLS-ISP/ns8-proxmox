"""Tests for optional Host-ZFS installer, UEFI Secure Boot guard, and /dev/zfs passthrough.

Covers:
1. UEFI Secure Boot guard: blocks unsigned OpenZFS kernel module installation with exit code 2
   when `secure_boot_enabled` is True and `zfs` module is not already signed/loaded.
2. Rocky Linux 9 (EL9) Host-ZFS installation, `modprobe zfs`, `ZFS_DEVICE_ARGS=--device=/dev/zfs`
   persistence via `agent.dump_env()`, ZFS pool creation, and Proxmox `zfspool` registration.
3. Debian 12 (Bookworm) Host-ZFS installation + `/dev/zfs` passthrough.
"""

from __future__ import annotations


def test_get_zfs_status_reflects_host_os_and_secure_boot(ns8_harness) -> None:
    """get-zfs-status must accurately report OS ID, UEFI Secure Boot state, and unused disks."""
    ns8_harness.set_os_release("rocky", "9.4")
    ns8_harness.set_secure_boot(True, zfs_signed=False)
    ns8_harness.set_zfs_state(installed=False, loaded=False, dev_zfs=False)

    res = ns8_harness.run_action("get-zfs-status")
    assert res.exit_code == 0, f"get-zfs-status failed: {res.stderr}"
    out = res.json_output

    assert out["os_id"] == "rocky"
    assert out["secure_boot_enabled"] is True
    assert out["zfs_installed"] is False
    assert out["zfs_module_loaded"] is False
    assert out["dev_zfs_present"] is False
    assert out["zfs_passthrough_enabled"] is False
    assert isinstance(out["available_disks"], list) and len(out["available_disks"]) >= 1


def test_uefi_secure_boot_blocks_unsigned_zfs_install_with_exit_code_2(ns8_harness) -> None:
    """configure-zfs must exit with code 2 when UEFI Secure Boot is enabled and ZFS is unsigned/unloaded."""
    ns8_harness.set_os_release("rocky", "9.4")
    ns8_harness.set_secure_boot(True, zfs_signed=False)
    ns8_harness.set_zfs_state(installed=False, loaded=False, dev_zfs=False)

    res = ns8_harness.run_action(
        "configure-zfs",
        input_data={
            "install_zfs": True,
            "enable_passthrough": True,
            "import_or_create_pool": "",
            "disk_device": "",
            "register_in_pve": False,
        },
    )

    assert res.exit_code == 2, (
        f"Expected exit code 2 when UEFI Secure Boot blocks unsigned ZFS, got {res.exit_code} "
        f"(stdout={res.stdout!r}, stderr={res.stderr!r})"
    )
    combined_msg = (res.stdout + " " + res.stderr).lower()
    assert "secure" in combined_msg or "zfs" in combined_msg
    assert not ns8_harness.package_manager_calls, (
        "Package manager must NOT install unsigned ZFS packages when UEFI Secure Boot guard triggers!"
    )


def test_rocky_9_zfs_install_pool_creation_and_dev_zfs_passthrough(ns8_harness) -> None:
    """On Rocky Linux 9 (Secure Boot disabled), configure-zfs must install ZFS, load module, and pass /dev/zfs."""
    ns8_harness.set_os_release("rocky", "9.4")
    ns8_harness.set_secure_boot(False)
    ns8_harness.set_zfs_state(installed=False, loaded=False, dev_zfs=False)

    res = ns8_harness.run_action(
        "configure-zfs",
        input_data={
            "install_zfs": True,
            "enable_passthrough": True,
            "import_or_create_pool": "tank",
            "disk_device": "/dev/sdb",
            "register_in_pve": True,
        },
    )

    assert res.exit_code == 0, f"Rocky 9 configure-zfs failed: {res.stderr} / {res.stdout}"
    ns8_harness.assert_env_dumped()

    out = res.json_output
    assert out["status"] == "ok"
    assert out["zfs_module_loaded"] is True
    assert out["pool"] == "tank"

    # Verify EL9 package manager (dnf/yum) was invoked
    pkg_cmds = " ".join(" ".join(c) for c in ns8_harness.package_manager_calls)
    assert "dnf" in pkg_cmds or "yum" in pkg_cmds, (
        f"Expected dnf/yum OpenZFS installation on Rocky 9, got {ns8_harness.package_manager_calls}"
    )

    # Verify modprobe zfs and /dev/zfs passthrough env var
    all_cmds = " ".join(" ".join(c) for c in ns8_harness.subprocess_calls)
    assert "modprobe" in all_cmds and "zfs" in all_cmds
    assert "--device=/dev/zfs" in ns8_harness.disk_env.get("ZFS_DEVICE_ARGS", ""), (
        f"Expected ZFS_DEVICE_ARGS='--device=/dev/zfs' in disk environment, got {ns8_harness.disk_env}"
    )

    # Verify pool creation and PVE storage registration
    assert any(p["name"] == "tank" for p in ns8_harness.zfs_pools), (
        f"Expected ZFS pool 'tank' to be created, pools={ns8_harness.zfs_pools}"
    )
    assert any(s.get("type") == "zfspool" for s in ns8_harness.pve_storages), (
        f"Expected zfspool storage registered in PVE, storages={ns8_harness.pve_storages}"
    )


def test_debian_12_zfs_install_and_dev_zfs_passthrough(ns8_harness) -> None:
    """On Debian 12 (Secure Boot disabled), configure-zfs must install ZFS via apt and enable /dev/zfs."""
    ns8_harness.set_os_release("debian", "12")
    ns8_harness.set_secure_boot(False)
    ns8_harness.set_zfs_state(installed=False, loaded=False, dev_zfs=False)

    res = ns8_harness.run_action(
        "configure-zfs",
        input_data={
            "install_zfs": True,
            "enable_passthrough": True,
            "import_or_create_pool": "",
            "disk_device": "",
            "register_in_pve": False,
        },
    )

    assert res.exit_code == 0, f"Debian 12 configure-zfs failed: {res.stderr} / {res.stdout}"
    ns8_harness.assert_env_dumped()

    out = res.json_output
    assert out["status"] == "ok"
    assert out["zfs_module_loaded"] is True

    pkg_cmds = " ".join(" ".join(c) for c in ns8_harness.package_manager_calls)
    assert "apt" in pkg_cmds, (
        f"Expected apt/apt-get OpenZFS installation on Debian 12, got {ns8_harness.package_manager_calls}"
    )
    assert "--device=/dev/zfs" in ns8_harness.disk_env.get("ZFS_DEVICE_ARGS", "")
