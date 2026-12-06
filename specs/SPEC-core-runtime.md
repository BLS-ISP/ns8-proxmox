# SPEC: Core Proxmox VE Runtime, Traefik Ingress & NS8 Lifecycle

**Capability Domain:** Core Runtime & Module Packaging  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decisions #1, #2, #6)

---

## 1. Objective

Provide a 1-click installable, privileged (`org.nethserver.rootfull="1"`) NethServer 8 module that runs genuine Proxmox VE 9 inside a Debian 13 (Trixie) systemd Podman container directly on the NS8 host kernel (`/dev/kvm`), with deterministic node addressing for `pmxcfs` quorum stability, Traefik HTTPS + WebSocket reverse proxying, and an optional firewall-gated emergency port `8006/tcp`.

---

## 2. Container Runtime Architecture (`pve-container/`)

### 2.1 Base Image & Packages (`pve-container/Containerfile`)
- **Base:** `docker.io/library/debian:trixie` configured for rootful Podman systemd 257 execution (`STOPSIGNAL SIGRTMIN+3`, `ENTRYPOINT ["/sbin/init"]`).
- **Repository:** Official Proxmox VE 9 (Debian 13 Trixie) DEB822 `pve-no-subscription` repository (`/etc/apt/sources.list.d/proxmox.sources`) signed with `/usr/share/keyrings/proxmox-archive-keyring.gpg` (`proxmox-archive-keyring-trixie.gpg`), with Proxmox's `ifupdown2` pinned via `/etc/apt/preferences.d/proxmox-ifupdown2`. Enterprise repo files (`pve-enterprise.sources`, `pve-enterprise.list`, `ceph.sources`, `ceph.list`) and any stray `/etc/corosync/corosync.conf` are removed during image build, and `/etc/pve` is sanitized to an empty `0750 root:www-data` directory so `pmxcfs` FUSE mounts cleanly on first boot.
- **Container Systemd Hygiene:** Masks host-only units that block `network.target` or `local-fs.target` in containers (`ifupdown2-pre.service` `udevadm settle`, `systemd-udevd*`, `systemd-firstboot.service`, `systemd-tpm2-setup*`, `zfs-import-*`, `zfs-mount.service`, `systemd-sysctl.service`) and provides container-safe overrides for `networking.service`, `pve-cluster.service`, and `lxcfs.service`.
- **Installed Userspace Stack (no nested kernel image):**
  - `pve-manager` (9.3.x, providing `vzdump`), `qemu-server`, `pve-container`, `pve-cluster`, `corosync`, `pve-firewall`, `proxmox-backup-client`, `novnc-pve`, `pve-xtermjs`, `zfsutils-linux` (userspace client tools), `lxc-pve`, `lxcfs`, `ifupdown2`, `iproute2`, `iptables`, `nftables`, `bridge-utils`, `sqlite3`, `jq`, `curl`, `socat`, `fuse3`.

### 2.2 Pre-Init Stabilization (`ns8-pve-preinit.service` / `ns8-pve-preinit.sh`)
- **Ordering:** `Before=network-pre.target network.target networking.service pve-cluster.service corosync.service pvedaemon.service pveproxy.service` and `RequiredBy=pve-cluster.service`.
- **Responsibilities:**
  1. **Environment Extraction:** Reads `PVE_NODE_IP`, `PVE_HOSTNAME`, and `NODE_ID` from environment or `/proc/1/environ` (persisting `/etc/default/ns8-pve`), defaulting to `10.254.239.<NODE_ID>` and `pve-node<NODE_ID>`.
  2. **Deterministic Non-Loopback `pmxcfs` Identity & Pre-Mount Hygiene:** Writes `/etc/hostname`, binds `${PVE_NODE_IP}/32` onto a dedicated non-loopback virtual interface `ns8pve0` (never `lo`, satisfying `pmxcfs` and Corosync non-loopback checks), rewrites `/etc/hosts` so `${PVE_NODE_IP}` exclusively resolves `${PVE_HOSTNAME}.proxmox.internal ${PVE_HOSTNAME}` while preserving `host.containers.internal`, and guarantees `/etc/pve` is empty (`0750 root:www-data`) prior to `pmxcfs` mounting.
  3. **Default NAT Bridge (`vmbr0`):** Creates internal bridge `vmbr0` (`10.254.240.1/24`) if absent, writes `/etc/network/interfaces` so Proxmox UI displays `vmbr0`, enables `net.ipv4.ip_forward=1`, and installs an idempotent `iptables` / `nftables` `MASQUERADE` rule for `10.254.240.0/24`.
  4. **Rocky Linux 9 SELinux LXC Compatibility:** Writes `/usr/share/lxc/config/common.conf.d/99-ns8-unconfined.conf` setting `lxc.apparmor.profile = unconfined` so LXC guests start cleanly on SELinux hosts that lack kernel AppArmor.

### 2.3 API Token & Default Storage Bootstrap (`ns8-pve-apitoken.service` / `ns8-pve-apitoken.sh`)
- **Ordering:** `After=pve-cluster.service pvedaemon.service pveproxy.service`.
- **Responsibilities:**
  1. Waits until `/etc/pve` FUSE (`mountpoint -q /etc/pve` and `/etc/pve/.version`) is online and `pvesh get /version` responds, then ensures node certs via `pvecm updatecerts --silent`.
  2. Idempotently creates user `ns8-agent@pam`, assigns role `Administrator` on `/`, creates non-privilege-separated API token `ns8-agent@pam!ns8` (`--privsep 0`), and writes `ns8-agent@pam!ns8=<secret>` to `/var/lib/pve-cluster/ns8-api.token` with `chmod 600`.
  3. Ensures directory storage `local-qcow2` (`/var/lib/vz`) exists with content types `images,iso,vztmpl,backup` so admins can immediately create snapshot-capable `qcow2` VMs and LXC containers without ZFS.

---

## 3. Rootful NS8 Systemd Unit (`imageroot/systemd/system/proxmox-ve.service`)

- Pre-loads `fuse` and `tun` kernel modules via `ExecStartPre=-/usr/sbin/modprobe fuse` and `ExecStartPre=-/usr/sbin/modprobe tun`.
- Runs Podman with:
  - `--privileged`, `--security-opt label=disable` (for Rocky 9 SELinux compatibility), `--systemd=always`
  - `--pull=missing` (**never** `--pull=always`, preventing systemd `TimeoutStartSec` failures; image updates run in `imageroot/update-module.d/20pull_images`)
  - `--hostname=${PVE_HOSTNAME}`, `-e PVE_NODE_IP=${PVE_NODE_IP}`, `-e PVE_HOSTNAME=${PVE_HOSTNAME}`
  - `--device=/dev/fuse`, `--device=/dev/net/tun`, conditional `/dev/kvm` and `/dev/vhost-net`, plus `${ZFS_DEVICE_ARGS}` (`--device=/dev/zfs` when Host-ZFS passthrough is enabled)
  - Strict localhost Traefik backend binding `-p 127.0.0.1:${TCP_PORT}:8006`, WireGuard cluster ingress binding `WG_PORT_ARGS` (`-p ${WG_IP}:${TCP_PORT}:8006` so a remote NS8 node's public Traefik instance can proxy over `wg0`), plus conditional `${EMERGENCY_PORT_ARGS}` (`-p 8006:8006` when `emergency_port_enabled` is true)
  - Persistent volumes for `/var/lib/pve-cluster` and `${VM_STORAGE_PATH}:/var/lib/vz`

---

## 4. NS8 Lifecycle & Action Contracts

> **Mandatory NS8 Rules:**
> - `imageroot/actions/get-status` **must never exist** (NS8 core provides `get-status`).
> - Action inputs are read from `sys.stdin` JSON (`NethServer/ns8-core` `agent` API).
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
    "emergency_port_enabled": false,
    "root_password": "",
    "traefik_instance": ""
  }
  ```
- **Steps:**
  - `01hostname-validation`: Checks `agent.http_route_in_use(domain=fqdn)` when `fqdn` changes; on collision calls `agent.set_status("validation-failed")`, prints validation error JSON, and exits with code `2`.
  - `20configure`: Persists module environment variables (`WG_PORT_ARGS`, `TRAEFIK_INSTANCE`, and `ROOT_PASSWORD_SET=True` when a non-empty `root_password` is supplied; cleartext password is **never** written to `environment`) and calls `agent.dump_env()`.
  - `30traefik`: Calls the selected `traefik_instance` (`traefik@node` by default, or a peer node's `traefik` via `traefik@any:routeadm` pointing to `https://${WG_IP}:${TCP_PORT}` over `wg0`) `set-route` with `skip_cert_verify: true` (enabling HTTPS + WSS WebSockets for noVNC/xterm.js).
  - `40firewall`: Opens or closes host TCP port `8006/tcp` via NS8 `node:fwadm` (`add-public-service` / `remove-public-service`) matching `emergency_port_enabled`, followed immediately by `podman network reload` so `firewall-cmd --reload` never drops Podman port-forwarding chains.
  - `80start_services`: Restarts `proxmox-ve.service`, waits for `/etc/pve/.version` readiness, and applies `chpasswd` inside `${MODULE_ID}-pve` if `root_password` was provided.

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
    "root_password_configured": false,
    "user_domain": "ad.example.org",
    "ad_sync_enabled": true,
    "default_realm": true,
    "admin_users": "genera",
    "admin_groups": "Domain Admins,admins,administrators",
    "admin_users_list": ["genera"],
    "admin_groups_list": ["Domain Admins", "admins", "administrators"],
    "pve_role": "Administrator",
    "backup_status": {
      "has_backup_jobs": false,
      "job_count": 0,
      "warning_active": true
    }
  }
  ```

---

## 5. Root NS8 Packaging & Live-Boot CI Gate (`Containerfile`, `.github/workflows/build-images.yml`)

- Multi-stage build (`alpine` builder -> `FROM scratch`) copying `/imageroot` and `/ui` (`ui/dist`), stripping `\r` (`sed -i 's/\r$//'`), and setting executable bits on `/imageroot/actions/*/[0-9]*`, `/imageroot/update-module.d/*`, and `/imageroot/bin/*`.
- Mandatory labels:
  - `org.nethserver.rootfull="1"`
  - `org.nethserver.max-per-node="1"`
  - `org.nethserver.tcp-ports-demand="1"`
  - `org.nethserver.authorizations="traefik@any:routeadm node:fwadm cluster:accountconsumer"`
  - `org.nethserver.images="ghcr.io/bls-isp/proxmox-ve:latest"`
- **Live-Boot CI Smoke Gate:** Before publishing OCI images to GHCR, `.github/workflows/build-images.yml` boots `proxmox-ve` in rootful Podman (`--privileged --systemd=always --device=/dev/fuse --device=/dev/net/tun`) and asserts `mountpoint -q /etc/pve`, `test -f /etc/pve/.version`, `pvesh get /version` (`startswith("9.")`), `pvesh create /access/domains` + `Administrator` ACL, `POST /api2/json/access/ticket`, container restart persistence (`podman restart`), and HTTP 200 on `https://127.0.0.1:8006/`.
