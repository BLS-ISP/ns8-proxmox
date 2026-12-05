# SPEC: 2-Stage Multi-Node Mesh over NS8 WireGuard (`wg0`)

**Capability Domain:** Multi-Node Clustering & WAN Federation  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decision #3)

---

## 1. Objective

Leverage NethServer 8's existing cluster WireGuard VPN (`wg0`, `10.5.4.0/24`) as a zero-extra-hardware multi-node transport for Proxmox VE using deterministic node overlay IPs (`10.254.239.<NODE_ID>`), while enforcing latency-aware clustering rules so administrators never accidentally build a fragile Corosync cluster across high-latency WAN links.

---

## 2. Deterministic Overlay Addressing & Routing

- Every NS8 node has an immutable integer `NODE_ID` (`1`, `2`, `3`, ...).
- `ns8-proxmox` deterministically assigns `PVE_NODE_IP = 10.254.239.<NODE_ID>` and `PVE_HOSTNAME = pve-node<NODE_ID>`.
- When multi-node mesh (`corosync-lan` or `wan-federation`) is enabled, `configure-multinode/20setup_mesh` establishes host/container overlay routing (VXLAN / static host routes over `wg0`) so `10.254.239.<PEER_NODE_ID>` on remote NS8 cluster nodes is directly reachable over encrypted NS8 WireGuard (`wg0`).

---

## 3. Latency-Guarded Two-Stage Multi-Node Modes

### Peer Discovery & RTT Probing (`get-multinode-status`)
- Queries NS8 cluster node peers on `wg0` (`ip -j addr` / `wg show wg0` / NS8 Redis cluster endpoints) and measures live ICMP RTT (`ping -c 3 -W 1 <wg_ip>`).
- Computes per-peer recommendation:
  - `rtt_ms < 10.0`: `recommended_mode = "corosync-lan"`
  - `rtt_ms >= 10.0`: `recommended_mode = "wan-federation"`

### Mode A: `standalone` (Default)
- Single autonomous Proxmox node; no cross-node cluster traffic.

### Mode B: `corosync-lan` (Same Site / Low-Latency LAN `< 10.0 ms`)
- **WAN Safety Guard:** If the target peer's measured `rtt_ms >= 10.0` (or unreachable) and `allow_high_latency_override` is `false`, `configure-multinode` rejects `corosync-lan` with NS8 validation error exit code `2` explaining that Corosync (`kronosnet`/`pmxcfs`) requires `< 10 ms` latency and recommending `wan-federation`.
- Creates (`pvecm create <cluster_name> --link0 ${PVE_NODE_IP}`) or joins (`pvecm add <target_peer_pve_ip> --link0 ${PVE_NODE_IP} --fingerprint <join_fingerprint>`) a native Proxmox VE Corosync cluster.

### Mode C: `wan-federation` (Multi-Site / WAN `>= 10.0 ms`)
- Keeps each NS8 node's `pmxcfs` quorum completely autonomous so branch offices continue booting and managing local VMs even during a complete internet/WAN outage.
- Enables routed `10.254.239.0/24` connectivity over `wg0`, configures cross-node API token trust for native `qm remote-migrate` / `pct remote-migrate` and Proxmox Backup Server / ZFS replication (`pve-zsync`), and stores optional Proxmox Datacenter Manager URL (`pdm_url`).

---

## 4. Action Contracts

### 4.1 `get-multinode-status`
- **Output (`validate-output.json`):**
  ```json
  {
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
        "reachable": true
      },
      {
        "node_id": 3,
        "wg_ip": "10.5.4.3",
        "pve_overlay_ip": "10.254.239.3",
        "rtt_ms": 28.6,
        "recommended_mode": "wan-federation",
        "reachable": true
      }
    ]
  }
  ```

### 4.2 `configure-multinode`
- **Input (`validate-input.json`):**
  ```json
  {
    "mode": "wan-federation",
    "cluster_name": "",
    "target_peer_pve_ip": "10.254.239.3",
    "join_fingerprint": "",
    "join_token_or_password": "",
    "pdm_url": "https://pdm.example.org:8443",
    "allow_high_latency_override": false
  }
  ```
- **Output (`validate-output.json`):**
  ```json
  {
    "status": "ok",
    "mode": "wan-federation",
    "overlay_active": true
  }
  ```
