# SPEC: 2-Stage Safe VM Networking & Host-LAN-Bridge Auto-Rollback

**Capability Domain:** Host & VM Networking  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decision #4)

---

## 1. Objective

Deliver zero-risk initial installation via an internal NAT bridge (`vmbr0`) while offering a guided, UI-controlled switch to a **real Linux Host-LAN-Bridge** (`br-pve0` -> `vmbr1`) with a **60-second dead-man's-switch automatic rollback** so administrators never permanently lock themselves out of a remote NS8 server, and guest VMs can both obtain real corporate LAN IPs and communicate directly with local NS8 services (such as NS8 Samba AD on the same physical host).

---

## 2. Two-Stage Networking Model

### Stage 1: Internal NAT Bridge (`mode: "nat"`, 1-Click Default)
- Provisioned inside the PVE container (`vmbr0`, `10.254.240.1/24` with outbound MASQUERADE).
- Zero modifications to host NetworkManager profiles or physical NIC MAC addresses.
- Completely safe on bare-metal cloud hosts with strict port/MAC security (e.g., Hetzner, OVH).

### Stage 2: Real Linux Host-LAN-Bridge (`mode: "lan-bridge"`)
- Why a real Linux bridge instead of `macvlan`? Kernel `macvlan` isolates child interfaces from the parent host NIC, preventing a Windows VM on the same host from reaching the local NS8 Samba AD Domain Controller (`192.168.x.y`). A real Linux bridge (`br-pve0`) moves the host IP/routes onto `br-pve0` and enslaves `host_nic`, enabling full L2 bidirectional connectivity between external LAN clients, guest VMs, and local NS8 host services.
- `br-pve0` is bridged into the running PVE container namespace as `vmbr1` so VMs can select either `vmbr0` (NAT) or `vmbr1` (corporate LAN).

---

## 3. Dead-Man's-Switch Rollback Mechanism

1. Before touching `host_nic`, `configure-lan-bridge/20apply_bridge` snapshots the active NetworkManager connection configuration (`nmcli` backup archive / state file).
2. It schedules a transient systemd timer via `systemd-run`:
   - Unit base: `ns8-pve-bridge-rollback-${MODULE_ID}` (`--on-active=${rollback_timeout_sec}s`, default `60s`) invoking `imageroot/bin/ns8-pve-bridge-rollback.sh`.
3. It applies `br-pve0` enslaving `host_nic`, sets `ROLLBACK_PENDING=True` and `ROLLBACK_DEADLINE_EPOCH`, calls `agent.dump_env()`, and returns immediately with `status: "pending_confirmation"`.
4. In `Networking.vue`, the administrator sees a live countdown banner and clicks **"Confirm Connection"**, which invokes `confirm-lan-bridge`:
   - Stops/cancels `ns8-pve-bridge-rollback-${MODULE_ID}.timer` and `.service`.
   - Sets `ROLLBACK_PENDING=False`, calls `agent.dump_env()`, and permanently commits the bridge.
5. If connectivity was lost and `confirm-lan-bridge` is **not** called before `rollback_deadline_epoch`, `ns8-pve-bridge-rollback.sh` fires automatically, tears down `br-pve0`, restores the backed-up `nmcli` profile on `host_nic`, and resets module state to `mode: "nat"`.

---

## 4. Action Contracts

### 4.1 `get-network-config`
- **Output (`validate-output.json`):**
  ```json
  {
    "mode": "nat",
    "bridge_name": "",
    "bridged_nic": "",
    "rollback_pending": false,
    "rollback_deadline_epoch": 0,
    "interfaces": [
      {
        "name": "eno1",
        "mac": "00:11:22:33:44:55",
        "ipv4": "192.168.10.5/24",
        "is_default_gw": true,
        "operstate": "up"
      }
    ]
  }
  ```

### 4.2 `configure-lan-bridge`
- **Input (`validate-input.json`):**
  ```json
  {
    "enabled": true,
    "host_nic": "eno1",
    "rollback_timeout_sec": 60
  }
  ```
- **Output (`validate-output.json`):**
  ```json
  {
    "status": "pending_confirmation",
    "bridge_name": "br-pve0",
    "rollback_deadline_epoch": 1796486520
  }
  ```
  *(When `enabled == false`, tears down `br-pve0`, restores original NIC profile, and returns `{ "status": "nat_restored", "bridge_name": "", "rollback_deadline_epoch": 0 }`.)*

### 4.3 `confirm-lan-bridge`
- **Output (`validate-output.json`):**
  ```json
  {
    "status": "confirmed",
    "bridge_name": "br-pve0"
  }
  ```
