# SPEC: Optional Host-ZFS Storage & UEFI Secure Boot Guard

**Capability Domain:** Host Storage & ZFS Passthrough  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decision #2)

---

## 1. Objective

Keep `ns8-proxmox` 1-click installable on every Rocky Linux 9 and Debian 12 server using snapshot-capable `local-qcow2` directory storage (`/var/lib/vz`), while allowing administrators on dedicated bare-metal servers to optionally install OpenZFS on the NS8 host, pass `/dev/zfs` into the Proxmox container, and manage ZFS pools — guarded by an explicit **UEFI Secure Boot pre-check** so unsigned kernel modules never fail silently.

---

## 2. Host OS & UEFI Secure Boot Detection (`imageroot/bin/host_ops.py`)

1. **OS Detection:** Parses `/etc/os-release` (`ID`, `ID_LIKE`, `VERSION_ID`) supporting:
   - Enterprise Linux 9 (`rocky`, `almalinux`, `rhel`, `centos` 9.x): OpenZFS EL9 repository + `kmod-zfs` / `zfs` packages.
   - Debian 12 (`debian` Bookworm): `contrib` component + `linux-headers-$(uname -r)` + `zfsutils-linux` / `zfs-dkms`.
2. **UEFI Secure Boot Guard:**
   - Inspects `mokutil --sb-state` (`SecureBoot enabled`) and `/sys/firmware/efi/efivars/SecureBoot-*` last byte (`\x01`).
   - If `install_zfs == true` and `secure_boot_enabled == true` while `zfs` kernel module is not already signed/loaded (`zfs_module_loaded == false`), `configure-zfs/20install_zfs` **must not** attempt unsigned DKMS/kmod loading; instead it calls `agent.set_status("validation-failed")`, emits a structured NS8 validation error JSON (`parameter: "install_zfs"`, `error: "secure_boot_enabled"`), and exits with `sys.exit(2)`.

---

## 3. Container Passthrough & Pool Registration

- Once `modprobe zfs` succeeds and `/dev/zfs` exists on the host:
  - When `enable_passthrough == true`, `configure-zfs` sets `ZFS_DEVICE_ARGS=--device=/dev/zfs` via `agent.set_env` + `agent.dump_env()` and restarts `proxmox-ve.service` so `zfsutils-linux` inside the Proxmox container communicates directly with the host kernel's `/dev/zfs`.
  - Optionally imports an existing pool (`zpool import <pool>`) or creates a new pool (`zpool create -f -o ashift=12 <pool> <disk_device>`) when `import_or_create_pool` is specified.
  - When `register_in_pve == true`, registers the pool in Proxmox storage configuration via `pvesh create /storage --storage <pool> --type zfspool --pool <pool> --content images,rootdir --sparse 1`.

---

## 4. Action Contracts

### 4.1 `get-zfs-status`
- **Output (`validate-output.json`):**
  ```json
  {
    "os_id": "rocky",
    "secure_boot_enabled": false,
    "zfs_installed": true,
    "zfs_module_loaded": true,
    "dev_zfs_present": true,
    "zfs_passthrough_enabled": true,
    "pools": [
      {
        "name": "tank",
        "size": "1.81T",
        "free": "1.62T",
        "health": "ONLINE",
        "pve_registered": true
      }
    ],
    "available_disks": [
      {
        "device": "/dev/sdb",
        "size": "2.0T",
        "model": "SAMSUNG MZQL21T9HCJR"
      }
    ]
  }
  ```

### 4.2 `configure-zfs`
- **Input (`validate-input.json`):**
  ```json
  {
    "install_zfs": true,
    "enable_passthrough": true,
    "import_or_create_pool": "tank",
    "disk_device": "/dev/sdb",
    "register_in_pve": true
  }
  ```
- **Output (`validate-output.json`):**
  ```json
  {
    "status": "ok",
    "zfs_module_loaded": true,
    "pool": "tank"
  }
  ```
