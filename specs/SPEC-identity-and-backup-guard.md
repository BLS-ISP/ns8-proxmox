# SPEC: NS8 Identity Integration & VM-Backup Separation Guard

**Capability Domain:** Identity & Backup Safety  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decisions #5, #6)

---

## 1. Objective

1. Allow KMU administrators to bind an existing NethServer 8 user domain (Samba Active Directory or OpenLDAP) into Proxmox VE as an authentication realm with 1 click while preserving `root@pam` fallback access.
2. Guarantee NethServer 8 Restic cluster backups remain fast and consistent by backing up **only** Proxmox configuration (`config.db`, keys, module env) and **never** multi-gigabyte open VM disks (`/var/lib/vz`), while actively warning admins in Cockpit (`VM-Backup-Warnampel`) until native Proxmox VM backup jobs (`vzdump` or Proxmox Backup Server) are configured.

---

## 2. Internal PVE Control Plane Helper (`imageroot/bin/pve_api.py`)

- Executes `podman exec ${MODULE_ID}-pve pvesh <get|create|set|delete> <path> ... --output-format json` (or uses `/var/lib/pve-cluster/ns8-api.token` `ns8-agent@pam!ns8`).
- Handles container warm-up, non-running states, and unit-test mock environments gracefully without unhandled tracebacks.

---

## 3. NS8 User-Domain Realm Synchronization (`sync-user-domain`)

### 3.1 Input Contract (`imageroot/actions/sync-user-domain/validate-input.json`)
```json
{
  "domain": "corp.example.org",
  "enable": true,
  "default_realm": false
}
```

### 3.2 Behavior (`20sync_realm`)
- Uses `agent.ldapproxy.Ldapclient` / NS8 `cluster:accountconsumer` domain discovery to retrieve LDAP/AD connection endpoints, base DN, bind DN/credentials, schema (`ad` vs. `rfc2307` / `ldap`), and TLS settings.
- When `enable == true`:
  - Creates or updates the corresponding realm in Proxmox `/access/domains` (`type: "ad"` or `type: "ldap"`, setting `user_attr` to `sAMAccountName` for AD or `uid` for OpenLDAP, `default: 1` if `default_realm` is true).
  - Grants default administrative/audit group mappings or prepares realm sync parameters and persists `USER_DOMAIN` and `AD_SYNC_ENABLED=True` via `agent.set_env` + `agent.dump_env()`.
- When `enable == false`:
  - Removes the managed NS8 realm from Proxmox `/access/domains/{realm}` (never touching built-in `pam` or `pve` realms), sets `AD_SYNC_ENABLED=False`, and calls `agent.dump_env()`.

### 3.3 Output Contract (`validate-output.json`)
```json
{
  "status": "ok",
  "realm": "corp.example.org",
  "type": "ad"
}
```

---

## 4. Restic Backup Separation (`state-include.conf` & `module-dump-state`)

### 4.1 Included State ONLY
- `imageroot/bin/module-dump-state` creates an atomic online SQLite backup (`sqlite3 /var/lib/pve-cluster/config.db ".backup ..."`) of Proxmox's `pmxcfs` backing database plus SSH/SSL cluster metadata and NS8 `environment` state into a staging dump folder, cleaned up after backup by `imageroot/bin/module-cleanup-state`.
- `imageroot/etc/state-include.conf` lists **only** module configuration files and the `config.db` state dump.
- **Hard Invariant:** `/var/lib/vz`, `${VM_STORAGE_PATH}`, `.qcow2`, `.raw`, `.vma`, and ZFS zvols are **strictly forbidden** in `state-include.conf` and `module-dump-state`.

### 4.2 Restore & Clone (`restore-module` / `clone-module`)
- `restore-module/06copyenv` & `50configure`: Restores module environment (remapping deterministic `PVE_NODE_IP=10.254.239.<NODE_ID>` and `PVE_HOSTNAME=pve-node<NODE_ID>` to the target node's `NODE_ID`), restores `config.db` prior to starting `proxmox-ve.service`, calls `agent.dump_env()`, and re-registers Traefik/firewall rules.

---

## 5. VM-Backup-Warnampel (`get-configuration` -> `Status.vue`)

- During `get-configuration/20read`, the backend queries `pve_api.py` `get /cluster/backup`:
  - `job_count = len([job for job in jobs if job.get("enabled", 1)])`
  - `has_backup_jobs = job_count > 0`
  - `warning_active = not has_backup_jobs`
- In `ui/src/views/Status.vue`, whenever `backup_status.warning_active === true`, a prominent `<NsInlineNotification kind="warning">` banner warns the administrator that NS8 Restic backs up Proxmox configuration only and directs them to configure `vzdump` (SMB/NFS) or Proxmox Backup Server in the Proxmox WebUI.
