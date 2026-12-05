# Capability Map: `ns8-proxmox`

**Status:** Approved (2026-12-05)  
**Intent Source:** [`docs/intent/ns8-proxmox.md`](docs/intent/ns8-proxmox.md)  
**Module Type:** Privileged NethServer 8 Community Module (`org.nethserver.rootfull="1"`)

---

## 1. Architectural Boundaries

### In Scope
1. **1-Click Proxmox VE 9 Runtime on NS8:** Rootful systemd Podman container (`pve-container/`, Debian 13 Trixie) running genuine Proxmox VE 9 userspace (`pve-manager`, `qemu-server`, `pve-container`, `pve-cluster`, `corosync`, `pve-firewall`, `novnc-pve`, `pve-xtermjs`, `proxmox-backup-client`, `zfsutils-linux`) directly against the NS8 host kernel (`/dev/kvm`, `/dev/vhost-net`, `/dev/net/tun`, `/dev/fuse`) on Rocky Linux 9 and Debian 12 hosts.
2. **Deterministic Node Identity (`pmxcfs` Quorum Stability):** Deterministic overlay IP `10.254.239.<NODE_ID>` and hostname `pve-node<NODE_ID>` injected before `pve-cluster.service` starts so `/etc/pve` FUSE (`pmxcfs`) never loses quorum across Podman restarts.
3. **Traefik Ingress & Emergency Console Access:** Dedicated HTTPS Traefik route (`https://127.0.0.1:${TCP_PORT}`, `skip_cert_verify: True`) supporting WebSockets for noVNC and xterm.js, plus an optional firewall-gated host port `8006/tcp` (`emergency_port_enabled`).
4. **NS8 User-Domain Sync & Backup Separation Guard:**
   - Dedicated internal API token (`ns8-agent@pam!ns8`) stored in `/var/lib/pve-cluster/ns8-api.token` (`0600`).
   - 1-click synchronization of NS8 Samba AD / OpenLDAP user domains into Proxmox `/access/domains`, with live AD/LDAP user & group search pickers (`list-domain-principals`) and Proxmox role assignment (`pve_role`).
   - Strict Restic separation: NS8 Restic backs up **only** Proxmox cluster/node configuration (`config.db`, keys, module environment); raw VM/LXC disks in `/var/lib/vz` are excluded.
   - **VM-Backup-Warnampel:** Active UI warning whenever Proxmox `/cluster/backup` has zero scheduled `vzdump`/PBS backup jobs.
5. **2-Stage Safe VM Networking:**
   - **Stage 1 (Default):** Internal container NAT bridge `vmbr0` (`10.254.240.1/24` with MASQUERADE) — zero changes to host NICs, safe on MAC-filtered cloud providers (Hetzner/OVH).
   - **Stage 2 (UI-Switched):** Guided real Linux host bridge `br-pve0` enslaving a selected host NIC via NetworkManager (`nmcli`) and bridged into PVE as `vmbr1`, protected by a **60-second dead-man's-switch auto-rollback** timer (`systemd-run`). Enables real LAN IPs for VMs **and** direct host-to-VM reachability (e.g., NS8 Samba AD on the same physical host, which pure `macvlan` blocks).
6. **Optional Host-ZFS Storage with Secure Boot Guard:** Optional OpenZFS installation and `/dev/zfs` passthrough on Rocky 9 / Debian 12 with mandatory UEFI Secure Boot pre-check (clean NS8 validation error exit code `2` if Secure Boot blocks unsigned `zfs.ko`), plus safe `local-qcow2` directory storage default.
7. **2-Stage Multi-Node Mesh over NS8 WireGuard (`wg0`):**
   - Peer discovery and live RTT probing across NS8's existing `wg0` mesh.
   - **LAN (`< 10.0 ms` RTT):** Native Proxmox Corosync cluster (`pvecm` / `corosync-lan`) over the deterministic `10.254.239.0/24` overlay.
   - **WAN (`>= 10.0 ms` RTT):** Blocks accidental Corosync over high-latency WAN (unless explicitly overridden) and configures autonomous WAN federation (`wan-federation`) for `qm remote-migrate`, PBS/ZFS sync, and optional Proxmox Datacenter Manager (`pdm_url`).

### Out of Scope (Explicit Non-Goals)
- **No VM/LXC CRUD in NS8 Cockpit UI:** Creating, starting, stopping, migrating, or snapshotting VMs/containers happens 100% inside the native Proxmox VE WebUI. NS8 Cockpit strictly acts as the **NS8 Infrastructure Control Center**.
- **No Nested Proxmox Kernel VM:** No intermediate hypervisor VM layer; QEMU/KVM runs directly on the NS8 host kernel.
- **No Raw VM Disks in NS8 Restic Backups:** `/var/lib/vz` and ZFS zvols are never included in `imageroot/etc/state-include.conf` or `module-dump-state`.
- **No Unprotected WAN Corosync:** High-latency (`>= 10 ms`) WireGuard links default to autonomous nodes (`wan-federation`) so branch offices survive WAN outages without losing `pmxcfs` quorum.

---

## 2. Capability-to-Artifact Mapping

| Capability Domain | Specification | Container / Backend Artifacts | Cockpit UI View | Automated Tests |
| :--- | :--- | :--- | :--- | :--- |
| **Core Runtime, Traefik & Lifecycle** | [`specs/SPEC-core-runtime.md`](specs/SPEC-core-runtime.md) | `pve-container/*`, `Containerfile`, `imageroot/systemd/system/proxmox-ve.service`, `imageroot/actions/{create-module,configure-module,get-configuration,restore-module,clone-module,destroy-module}` | `Status.vue`, `Settings.vue`, `About.vue` | `tests/test_ns8_rules_audit.py`, `tests/test_core_actions.py`, `tests/test_json_schemas.py` |
| **Identity Sync & VM-Backup-Guard** | [`specs/SPEC-identity-and-backup-guard.md`](specs/SPEC-identity-and-backup-guard.md) | `pve-container/ns8-pve-apitoken.*`, `imageroot/bin/pve_api.py`, `imageroot/etc/state-include.conf`, `imageroot/bin/module-dump-state`, `imageroot/actions/{list-domain-principals,sync-user-domain}` | `Status.vue` (Warnampel), `Settings.vue` (AD/LDAP Search & Role) | `tests/test_core_actions.py`, `tests/test_ns8_rules_audit.py` |
| **2-Stage Host-LAN-Bridge & Rollback** | [`specs/SPEC-host-lan-bridge.md`](specs/SPEC-host-lan-bridge.md) | `imageroot/bin/host_ops.py`, `imageroot/bin/ns8-pve-bridge-rollback.sh`, `imageroot/actions/{get-network-config,configure-lan-bridge,confirm-lan-bridge}` | `Networking.vue`, `Status.vue` | `tests/test_host_lan_bridge.py`, `tests/test_json_schemas.py` |
| **Host-ZFS Storage & Secure Boot Guard** | [`specs/SPEC-host-zfs-storage.md`](specs/SPEC-host-zfs-storage.md) | `imageroot/bin/host_ops.py`, `imageroot/actions/{get-zfs-status,configure-zfs}` | `StorageZfs.vue`, `Status.vue` | `tests/test_host_zfs.py`, `tests/test_json_schemas.py` |
| **2-Stage Multi-Node WireGuard Mesh** | [`specs/SPEC-multi-node-mesh.md`](specs/SPEC-multi-node-mesh.md) | `imageroot/bin/host_ops.py`, `imageroot/actions/{get-multinode-status,configure-multinode}` | `MultiNode.vue`, `Status.vue` | `tests/test_multinode_mesh.py`, `tests/test_json_schemas.py` |

---

## 3. Verification & Build Commands

```bash
# 1. Run automated unit, contract, and NS8 architectural audit tests
python3 -m pytest tests/ -v

# 2. Build NS8 Cockpit UI bundle
cd ui && npm install && npm run build

# 3. Build both Proxmox VE runtime container and NS8 module OCI images
bash build-images.sh
```
