"""Tests for 2-stage safe VM networking: NAT default & Host-LAN-Bridge with auto-rollback.

Covers:
1. Default 1-click NAT mode (`get-network-config` -> `mode == "nat"`, `rollback_pending == False`)
   with safe host physical NIC enumeration.
2. `configure-lan-bridge` (`enabled=True`): schedules transient 60s systemd rollback timer via
   `systemd-run`, creates Linux bridge `br-pve0` enslaving host NIC (enabling local NS8 Samba AD
   reachability), flushes `agent.dump_env()`, and reports `pending_confirmation`.
3. `confirm-lan-bridge`: cancels transient systemd rollback timer, marks `rollback_pending=False`,
   flushes `agent.dump_env()`, and returns `confirmed`.
4. `configure-lan-bridge` (`enabled=False`): restores NAT networking cleanly.
"""

from __future__ import annotations

import time


def test_default_network_mode_is_safe_nat(ns8_harness) -> None:
    """Freshly installed module must default to safe internal NAT mode without touching host NICs."""
    res = ns8_harness.run_action("get-network-config")
    assert res.exit_code == 0, f"get-network-config failed: {res.stderr}"

    data = res.json_output
    assert data["mode"] == "nat"
    assert data["rollback_pending"] is False
    assert data["rollback_deadline_epoch"] == 0

    ifaces = {iface["name"]: iface for iface in data["interfaces"]}
    assert "eth0" in ifaces, f"Expected physical NIC eth0 in interfaces list, got {ifaces}"
    assert ifaces["eth0"]["is_default_gw"] is True
    assert "192.168.10.15" in ifaces["eth0"]["ipv4"]


def test_configure_lan_bridge_schedules_rollback_timer_and_creates_bridge(ns8_harness) -> None:
    """Enabling Host-LAN-Bridge must schedule transient systemd rollback timer before/during bridge switch."""
    now = int(time.time())
    res = ns8_harness.run_action(
        "configure-lan-bridge",
        input_data={
            "enabled": True,
            "host_nic": "eth0",
            "rollback_timeout_sec": 60,
        },
    )
    assert res.exit_code == 0, f"configure-lan-bridge failed: {res.stderr}"
    ns8_harness.assert_env_dumped()

    out = res.json_output
    assert out["status"] == "pending_confirmation"
    assert out["bridge_name"] == "br-pve0"
    assert out["rollback_deadline_epoch"] >= now + 30

    # Verify systemd-run scheduled the transient dead-man's-switch timer
    assert ns8_harness.transient_timers, (
        f"Expected systemd-run transient rollback timer to be scheduled, subprocess_calls={ns8_harness.subprocess_calls}"
    )
    timer_names = " ".join(ns8_harness.transient_timers.keys())
    assert "rollback" in timer_names

    # Verify real Linux bridge br-pve0 creation via nmcli or ip link
    net_cmds = " ".join(" ".join(c) for c in ns8_harness.subprocess_calls)
    assert "br-pve0" in net_cmds, f"Expected br-pve0 creation command in {net_cmds}"

    # Verify get-network-config reflects pending rollback confirmation
    status_res = ns8_harness.run_action("get-network-config")
    assert status_res.exit_code == 0
    status = status_res.json_output
    assert status["mode"] == "lan-bridge"
    assert status["bridge_name"] == "br-pve0"
    assert status["bridged_nic"] == "eth0"
    assert status["rollback_pending"] is True
    assert status["rollback_deadline_epoch"] >= now + 30


def test_confirm_lan_bridge_cancels_rollback_timer(ns8_harness) -> None:
    """confirm-lan-bridge must cancel the transient rollback timer and persist confirmed state."""
    # First enter pending_confirmation state
    apply_res = ns8_harness.run_action(
        "configure-lan-bridge",
        input_data={
            "enabled": True,
            "host_nic": "eth0",
            "rollback_timeout_sec": 60,
        },
    )
    assert apply_res.exit_code == 0
    assert ns8_harness.transient_timers, "Rollback timer must be active before confirmation"

    # Admin confirms connectivity in Cockpit UI
    confirm_res = ns8_harness.run_action("confirm-lan-bridge", input_data={})
    assert confirm_res.exit_code == 0, f"confirm-lan-bridge failed: {confirm_res.stderr}"
    ns8_harness.assert_env_dumped()

    out = confirm_res.json_output
    assert out["status"] == "confirmed"
    assert out["bridge_name"] == "br-pve0"
    assert ns8_harness.cancelled_timers, (
        f"Expected systemctl stop/cancel on transient rollback timer, systemctl_calls={ns8_harness.systemctl_calls}"
    )
    assert not ns8_harness.transient_timers, "Active transient rollback timers should be empty after confirmation"

    # Subsequent get-network-config must report rollback_pending == False
    status_res = ns8_harness.run_action("get-network-config")
    assert status_res.exit_code == 0
    status = status_res.json_output
    assert status["mode"] == "lan-bridge"
    assert status["rollback_pending"] is False


def test_disable_lan_bridge_restores_nat_mode(ns8_harness) -> None:
    """Setting enabled=False in configure-lan-bridge must restore NAT mode cleanly."""
    ns8_harness.run_action(
        "configure-lan-bridge",
        input_data={"enabled": True, "host_nic": "eth0", "rollback_timeout_sec": 60},
    )

    revert_res = ns8_harness.run_action(
        "configure-lan-bridge",
        input_data={"enabled": False, "host_nic": "eth0", "rollback_timeout_sec": 60},
    )
    assert revert_res.exit_code == 0, f"Disabling LAN bridge failed: {revert_res.stderr}"
    ns8_harness.assert_env_dumped()

    out = revert_res.json_output
    assert out["status"] == "nat_restored"
    assert out["bridge_name"] == ""
    assert out["rollback_deadline_epoch"] == 0

    status = ns8_harness.run_action("get-network-config").json_output
    assert status["mode"] == "nat"
    assert status["rollback_pending"] is False
