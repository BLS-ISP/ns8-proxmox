# SPEC: Core Proxmox VE Runtime, Traefik Ingress & NS8 Lifecycle

**Capability Domain:** Core Runtime & Module Packaging  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decisions #1, #2, #6)

---

## 1. Objective

Provide a 1-click installable, privileged (`org.nethserver.rootfull="1"`) NethServer 8 module that runs genuine Proxmox VE 8 inside a Debian 12 systemd Podman container directly on the NS8 host kernel (`/dev/kvm`), with deterministic node addressing for `pmxcfs` quorum stability, Traefik HTTPS + WebSocket reverse proxying, and an optional firewall-gated emergency port `8006/tcp`.

---

## 2. Container Runtime Architecture (`pve-container/`)

### 2.1 Base Image & Packages (`pve-container/Containerfile`)
- **Base:** `docker.io/library/debian:bookworm` configured for rootful Podman systemd execution (`STOPSIGNAL SIGRTMIN+3`, `ENTRYPOINT ["/sbin/init"]`).
- **Repository:** Official Proxmox VE 8 Bookworm `pve-no-subscription` repository signed with `/etc/apt/trusted.gpg.d/proxmox-release-bookworm.gpg`. Enterprise Nag/repo files (`/etc/apt/sources.list.d/pve-enterprise.list`, `ceph.list`) are removed during image build so `apt-get update` works cleanly out of the box.
- **Installed Userspace Stack (no nested kernel image):**
  - `pve-manager`, `qemu-server`, `pve-container`, `pve-cluster`, `corosync`, `pve-firewall`, `proxmox-backup-client`, `novnc-pve`, `pve-xtermjs`, `zfsutils-linux` (userspace client tools), `lxc-pve`, `lxcfs`, `vzdump`, `iproute2`, `iptables`, `nftables`, `bridge-utils`, `sqlite3`, `jq`, `curl`, `socat`.

### 2.2 Pre-Init Stabilization (`ns8-pve-preinit.service` / `ns8-pve-preinit.sh`)
- **Ordering:** `Before=pve-cluster.service corosync.service pvedaemon.service pveproxy.service` and `RequiredBy=pve-cluster.service`.
- **Responsibilities:**
  1. **Environment Extraction:** Reads `PVE_NODE_IP`, `PVE_HOSTNAME`, and `NODE_ID` from environment or `/proc/1/environ` (persisting `/etc/default/ns8-pve`), defaulting to `10.254.239.<NODE_ID>` and `pve-node<NODE_ID>`.
  2. **Deterministic `pmxcfs` Hostname Mapping:** Writes `/etc/hostname`, binds `${PVE_NODE_IP}/32` to `lo` if not already assigned to an overlay interface, and rewrites `/etc/hosts` so `${PVE_NODE_IP}` deterministically resolves `${PVE_HOSTNAME}.proxmox.internal ${PVE_HOSTNAME}` (stripping ephemeral Podman/127.0.1.1 mappings for `${PVE_HOSTNAME}`). This guarantees `/etc/pve` (`pmxcfs` FUSE mount) never loses quorum when the container restarts.
  3. **Default NAT Bridge (`vmbr0`):** Creates internal bridge `vmbr0` (`10.254.240.1/24`) if absent, writes `/etc/network/interfaces` so Proxmox UI displays `vmbr0`, enables `net.ipv4.ip_forward=1`, and installs an idempotent `iptables` / `nftables` `MASQUERADE` rule for `10.254.240.0/24`.
  4. **Rocky Linux 9 SELinux LXC Compatibility:** Writes `/usr/share/lxc/config/common.conf.d/99-ns8-unconfined.conf` setting `lxc.apparmor.profile = unconfined` so LXC guests start cleanly on SELinux hosts that lack kernel AppArmor.

### 2.3 API Token & Default Storage Bootstrap (`ns8-pve-apitoken.service` / `ns8-pve-apitoken.sh`)
- **Ordering:** `After=pve-cluster.service pvedaemon.service pveproxy.service`.
- **Responsibilities:**
  1. Waits until `/etc/pve` is mounted and `pvesh get /version` responds.
  2. Idempotently creates user `ns8-agent@pam`, assigns role `Administrator` on `/`, creates non-privilege-separated API token `ns8-agent@pam!ns8` (`--privsep 0`), and writes `ns8-agent@pam!ns8=<secret>` to `/var/lib/pve-cluster/ns8-api.token` with `chmod 600`.
  3. Ensures directory storage `local-qcow2` (`/var/lib/vz`) exists with content types `images,iso,vztmpl,backup` so admins can immediately create snapshot-capable `qcow2` VMs and LXC containers without ZFS.

---

## 3. Rootful NS8 Systemd Unit (`imageroot/systemd/system/proxmox-ve.service`)

- Runs Podman with:
  - `--privileged`, `--security-opt label=disable` (for Rocky 9 SELinux compatibility), `--systemd=always`
  - `--pull=missing` (**never** `--pull=always`, preventing systemd `TimeoutStartSec` failures; image updates run in `imageroot/update-module.d/20pull_images`)
  - `--hostname=${PVE_HOSTNAME}`, `-e PVE_NODE_IP=${PVE_NODE_IP}`, `-e PVE_HOSTNAME=${PVE_HOSTNAME}`
  - `--device=/dev/fuse`, `--device=/dev/net/tun`, conditional `/dev/kvm` and `/dev/vhost-net`, plus `${ZFS_DEVICE_ARGS}` (`--device=/dev/zfs` when Host-ZFS passthrough is enabled)
  - Strict localhost Traefik backend binding `-p 127.0.0.1:${TCP_PORT}:8006` plus conditional `${EMERGENCY_PORT_ARGS}` (`-p 8006:8006` when `emergency_port_enabled` is true)
  - Persistent volumes for `/var/lib/pve-cluster` and `${VM_STORAGE_PATH}:/var/lib/vz`

---

## 4. NS8 Lifecycle & Action Contracts

> **Mandatory NS8 Rules:**
> - `imageroot/actions/get-status` **must never exist** (NS8 core provides `get-status`).
> - Every Python step calling `agent.set_env(...)` **must** call `agent.dump_env()` before exiting or restarting services.

### 4.1 `create-module`
- Reads `NODE_ID` (default `1`), sets:
  - `PVE_NODE_IP=10.254.239.<NODE_ID>`
  - `PVE_HOSTNAME=pve-node<NODE_ID>`
  - `VM_STORAGE_PATH=/var/lib/nethserver/${MODULE_ID}/vz`
  - `EMERGENCY_PORT_ENABLED=False`
- Calls `agent.dump_env()` and enables `proxmox-ve.service`.

### 4.2 `configure-module`
- **Input (`validate-input.json`):**
  ```json
  {
    "fqdn": "pve.example.org",
    "lets_encrypt": true,
    "http2https": true,
    "emergency_port_enabled": false
  }
  ```
- **Steps:**
  - `01hostname-validation`: Checks `agent.http_route_in_use(domain=fqdn)` when `fqdn` changes; on collision calls `agent.set_status("validation-failed")`, prints validation error JSON, and exits with code `2`.
  - `20configure`: Persists module environment variables and calls `agent.dump_env()`.
  - `30traefik`: Calls `traefik@node` `set-route` with `url: "https://127.0.0.1:${TCP_PORT}"` and `skip_cert_verify: true` (enabling HTTPS + WSS WebSockets for noVNC/xterm.js).
  - `40firewall`: Opens or closes host TCP port `8006/tcp` via NS8 `node:fwadm` (`add-public-service` / `remove-public-service`) matching `emergency_port_enabled`.
  - `80start_services`: Restarts `proxmox-ve.service`.

### 4.3 `get-configuration`
- **Output (`validate-output.json`):**
  ```json
  {
    "fqdn": "pve.example.org",
    "lets_encrypt": true,
    "http2https": true,
    "emergency_port_enabled": false,
    "tcp_port": 20014,
    "pve_node_ip": "10.254.239.1",
    "pve_hostname": "pve-node1",
    "pve_url": "https://pve.example.org",
    "kvm_available": true,
    "pve_running": true,
    "user_domain": "ad.example.org",
    "ad_sync_enabled": true,
    "backup_status": {
      "has_backup_jobs": false,
      "job_count": 0,
      "warning_active": true
    }
  }
  ```

---

## 5. Root NS8 Packaging (`Containerfile`)

- Multi-stage build (`alpine` builder -> `FROM scratch`) copying `/imageroot` and `/ui` (`ui/dist`), stripping `\r` (`sed -i 's/\r$//'`), and setting executable bits on `/imageroot/actions/*/[0-9]*`, `/imageroot/update-module.d/*`, and `/imageroot/bin/*`.
- Mandatory labels:
  - `org.nethserver.rootfull="1"`
  - `org.nethserver.max-per-node="1"`
  - `org.nethserver.tcp-ports-demand="1"`
  - `org.nethserver.authorizations="traefik@node:routeadm node:fwadm cluster:accountconsumer"`
  - `org.nethserver.images="ghcr.io/bls-isp/proxmox-ve:latest"`
