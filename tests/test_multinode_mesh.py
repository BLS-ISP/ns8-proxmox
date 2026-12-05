"""Tests for 2-stage NS8 WireGuard (`wg0`) Multi-Node Mesh & WAN Latency Guard.

Covers:
1. `get-multinode-status`: Discovers NS8 WireGuard peers, measures ping RTT, recommends
   `corosync-lan` when RTT `< 10.0 ms` and `wan-federation` when RTT `>= 10.0 ms`.
2. `configure-multinode` (`corosync-lan` with `< 10 ms` LAN peer): configures overlay &
   Corosync cluster (`pvecm`) and flushes `agent.dump_env()`.
3. `configure-multinode` (`corosync-lan` with `>= 10 ms` WAN peer & `allow_high_latency_override=False`):
   BLOCKS accidental Corosync over WAN (non-zero validation exit, no `pvecm` cluster join).
4. `configure-multinode` (`wan-federation` over `>= 10 ms` WAN peer, and explicit override):
   configures autonomous WAN node federation + optional PDM URL cleanly.
"""

from __future__ import annotations


def test_get_multinode_status_classifies_lan_vs_wan_rtt(ns8_harness) -> None:
    """Peers < 10 ms must recommend 'corosync-lan'; peers >= 10 ms must recommend 'wan-federation'."""
    ns8_harness.seed_env(
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.set_wg_peers(
        [
            {"node_id": 2, "wg_ip": "10.5.4.2", "rtt_ms": 1.4},
            {"node_id": 3, "wg_ip": "10.5.4.3", "rtt_ms": 38.7},
        ]
    )

    res = ns8_harness.run_action("get-multinode-status")
    assert res.exit_code == 0, f"get-multinode-status failed: {res.stderr}"
    out = res.json_output

    assert out["local_node_id"] == 1
    assert out["local_pve_ip"] == "10.254.239.1"
    assert out["local_wg_ip"] == "10.5.4.1"

    peers_by_id = {p["node_id"]: p for p in out["peers"]}
    assert 2 in peers_by_id and 3 in peers_by_id, f"Expected peers 2 and 3, got {out['peers']}"

    lan_peer = peers_by_id[2]
    assert lan_peer["pve_overlay_ip"] == "10.254.239.2"
    assert lan_peer["reachable"] is True
    assert lan_peer["rtt_ms"] < 10.0
    assert lan_peer["recommended_mode"] == "corosync-lan"

    wan_peer = peers_by_id[3]
    assert wan_peer["pve_overlay_ip"] == "10.254.239.3"
    assert wan_peer["reachable"] is True
    assert wan_peer["rtt_ms"] >= 10.0
    assert wan_peer["recommended_mode"] == "wan-federation"


def test_configure_multinode_allows_corosync_on_low_latency_lan(ns8_harness) -> None:
    """corosync-lan mode must succeed when target peer RTT is < 10 ms."""
    ns8_harness.seed_env(
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.set_wg_peers([{"node_id": 2, "wg_ip": "10.5.4.2", "rtt_ms": 1.4}])

    res = ns8_harness.run_action(
        "configure-multinode",
        input_data={
            "mode": "corosync-lan",
            "cluster_name": "ns8-lan-cluster",
            "target_peer_pve_ip": "10.254.239.2",
            "join_fingerprint": "AA:BB:CC:DD:EE:FF",
            "join_token_or_password": "lan-secret",
            "pdm_url": "",
            "allow_high_latency_override": False,
        },
    )

    assert res.exit_code == 0, f"Low-latency corosync-lan setup failed: {res.stderr} / {res.stdout}"
    ns8_harness.assert_env_dumped()

    out = res.json_output
    assert out["status"] == "ok"
    assert out["mode"] == "corosync-lan"
    assert out["overlay_active"] is True


def test_configure_multinode_blocks_corosync_over_high_latency_wan_without_override(ns8_harness) -> None:
    """corosync-lan MUST be rejected when peer RTT >= 10 ms and allow_high_latency_override is False."""
    ns8_harness.seed_env(
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.set_wg_peers([{"node_id": 3, "wg_ip": "10.5.4.3", "rtt_ms": 42.5}])

    res = ns8_harness.run_action(
        "configure-multinode",
        input_data={
            "mode": "corosync-lan",
            "cluster_name": "accidental-wan-corosync",
            "target_peer_pve_ip": "10.254.239.3",
            "join_fingerprint": "11:22:33:44",
            "join_token_or_password": "secret",
            "pdm_url": "",
            "allow_high_latency_override": False,
        },
    )

    assert res.exit_code == 2, (
        f"Expected exit code 2 blocking Corosync over >=10ms WAN link without override, "
        f"got {res.exit_code} (stdout={res.stdout!r}, stderr={res.stderr!r})"
    )
    assert not ns8_harness.pvecm_calls, (
        "pvecm must NOT execute when high-latency WAN guard blocks corosync-lan!"
    )


def test_configure_multinode_wan_federation_and_explicit_override(ns8_harness) -> None:
    """wan-federation must succeed over >= 10 ms WAN links, and explicit override permits corosync-lan."""
    ns8_harness.seed_env(
        NODE_ID="1",
        PVE_NODE_IP="10.254.239.1",
        PVE_HOSTNAME="pve-node1",
    )
    ns8_harness.set_wg_peers([{"node_id": 3, "wg_ip": "10.5.4.3", "rtt_ms": 42.5}])

    # 1. Recommended WAN Federation over 42.5 ms WireGuard peer
    res_wan = ns8_harness.run_action(
        "configure-multinode",
        input_data={
            "mode": "wan-federation",
            "cluster_name": "",
            "target_peer_pve_ip": "10.254.239.3",
            "join_fingerprint": "",
            "join_token_or_password": "api-token-secret",
            "pdm_url": "https://pdm.example.org:8443",
            "allow_high_latency_override": False,
        },
    )
    assert res_wan.exit_code == 0, f"wan-federation setup failed: {res_wan.stderr} / {res_wan.stdout}"
    ns8_harness.assert_env_dumped()
    out_wan = res_wan.json_output
    assert out_wan["status"] == "ok"
    assert out_wan["mode"] == "wan-federation"
    assert out_wan["overlay_active"] is True

    # 2. Explicit allow_high_latency_override=True permits corosync-lan
    res_override = ns8_harness.run_action(
        "configure-multinode",
        input_data={
            "mode": "corosync-lan",
            "cluster_name": "override-cluster",
            "target_peer_pve_ip": "10.254.239.3",
            "join_fingerprint": "11:22:33:44",
            "join_token_or_password": "secret",
            "pdm_url": "",
            "allow_high_latency_override": True,
        },
    )
    assert res_override.exit_code == 0, f"corosync-lan with explicit override failed: {res_override.stderr}"
    ns8_harness.assert_env_dumped()
    assert res_override.json_output["mode"] == "corosync-lan"
