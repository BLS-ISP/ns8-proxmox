# SPEC: NS8 Identity Integration & VM-Backup Separation Guard

**Capability Domain:** Identity & Backup Safety  
**Related Intent:** [`docs/intent/ns8-proxmox.md`](../docs/intent/ns8-proxmox.md) (Decisions #5, #6)

---

## 1. Objective

1. Allow KMU administrators to bind an existing NethServer 8 user domain (Samba Active Directory or OpenLDAP) into Proxmox VE as an authentication realm with 1 click — featuring **live AD/LDAP directory search & multi-select pickers** (`list-domain-principals`), selectable Proxmox role (`pve_role`), automatic user/group synchronization, automatic ACL provisioning on `/`, and host firewall access from `podman0` (`10.88.0.0/16`) to `ns8-ldapproxy` — while also supporting an optional emergency `root@pam` password (`chpasswd` without cleartext persistence).
2. Guarantee NethServer 8 Restic cluster backups remain fast and consistent by backing up **only** Proxmox configuration (`config.db`, keys, module env) and **never** multi-gigabyte open VM disks (`/var/lib/vz`), while actively warning admins in Cockpit (`VM-Backup-Warnampel`) until native Proxmox VM backup jobs (`vzdump` or Proxmox Backup Server) are configured.

---

## 2. Internal PVE Control Plane Helper (`imageroot/bin/pve_api.py`)

- Executes `podman exec ${MODULE_ID}-pve pvesh <get|create|set|delete> <path> ... --output-format json` (or uses `/var/lib/pve-cluster/ns8-api.token` `ns8-agent@pam!ns8`).
- Retries transient `pve cluster filesystem not online` / `cfs-lock` / `ipcc_send_rec` errors with bounded backoff during container startup and handles unit-test mock environments cleanly.

---

## 3. Live Directory Discovery (`list-domain-principals`)

### 3.1 Input Contract (`imageroot/actions/list-domain-principals/validate-input.json`)
```json
{
  "domain": "corp.example.org",
  "search": "gen",
  "limit": 500
}
```

### 3.2 Behavior (`20read`)
- Validates `domain` is non-empty and exists in NS8 user domains (`domain_required` / `domain_not_found`, exiting `2` with `validation-failed` on invalid input).
- Queries `cluster` actions `list-domain-users` and `list-domain-groups` via `cluster:accountconsumer` authorization (working even before `bind_user_domains` has been called), with `agent.ldapclient.Ldapclient` fallback.
- Applies case-insensitive substring filtering across `user`, `display_name`, and `mail` (for users) and `group` and `description` (for groups), capping returned arrays to `limit`.
- Powers the debounced live user & group search and removable `<cv-tag>` multi-select pickers in `ui/src/views/Settings.vue`.

### 3.3 Output Contract (`validate-output.json`)
```json
{
  "domain": "corp.example.org",
  "schema": "ad",
  "total_users": 42,
  "total_groups": 12,
  "users": [
    {
      "user": "genera",
      "display_name": "Genera Admin",
      "mail": "genera@corp.example.org",
      "locked": false
    }
  ],
  "groups": [
    {
      "group": "Domain Admins",
      "description": "Designated administrators of the domain",
      "member_count": 2
    }
  ]
}
```

---

## 4. NS8 User-Domain Realm Synchronization (`sync-user-domain`)

### 4.1 Input Contract (`imageroot/actions/sync-user-domain/validate-input.json`)
- Accepts `admin_users` and `admin_groups` as either string arrays (from the live multi-select UI) or comma-separated strings (backward-compatible), plus `pve_role` (`"Administrator"` default, `"PVEAdmin"`, `"PVEVMAdmin"`, `"PVEVMUser"`, `"PVEAuditor"`):
```json
{
  "domain": "corp.example.org",
  "enable": true,
  "default_realm": true,
  "admin_users": ["genera", "administrator"],
  "admin_groups": ["Domain Admins", "admins", "administrators"],
  "pve_role": "Administrator"
}
```

### 4.2 Behavior (`20sync_realm`)
- Validates `domain` existence first, binds the domain via `agent.bind_user_domains([domain])`, and instantiates a fresh `agent.ldapproxy.Ldapproxy().get_domain(domain)`.
- **Host Firewall Rule (`podman0 -> ldapproxy`) & Podman Netfilter Reload:** Unconditionally verifies `firewalld` `--zone=trusted` source rules (`10.88.0.0/16` and container subnet, both runtime and `--permanent`) alongside `LDAPPROXY_RICH_RULE`, probes live TCP reachability from inside `${MODULE_ID}-pve`, and immediately runs `podman network reload ${MODULE_ID}-pve` whenever firewall state changes so rootful Podman DNAT/FORWARD chains (`127.0.0.1:${TCP_PORT} -> :8006`) remain intact.
- When `enable == true`:
  - Configures the realm in Proxmox `/access/domains` using `PVE::Auth::LDAP` (`type: "ldap"`, setting `user_attr: "sAMAccountName"` for Samba AD or `"uid"` for OpenLDAP, `base_dn`, `bind_dn`, `password`, `mode: "ldap"`, `case-sensitive: 0`, `sync-defaults-options: "scope=both,enable-new=1"`, `check-connection: 1` when reachable, and `default: 1` if `default_realm` is true). Using search-then-bind (`type: "ldap"` + `sAMAccountName`) resolves each user's exact Distinguished Name via `bind_dn` so Samba AD accounts authenticate reliably even when `userPrincipalName` differs from the AD realm; existing `type: "ad"` realms are migrated cleanly.
  - Runs `pvesh create /access/domains/{realm}/sync --scope both --enable-new 1` to populate `/etc/pve/user.cfg`.
  - **Case-Insensitive User Deduplication:** Deduplicates any pre-existing case-variant entries in `/etc/pve/user.cfg` (e.g. `Genera@realm` vs `genera@realm`) and resolves canonical user IDs case-insensitively before updating users or granting ACLs, preventing Proxmox `PVE::AccessControl::lookup_username` (`case-sensitive=0`) `ambiguous case insensitive match` `401` errors.
  - Resolves group members (including space-containing AD groups such as `"Domain Admins"` via `agent.ldapclient.Ldapclient`), provisions every `<user>@{realm}`, and grants `pve_role` on `/` (`propagate: True`) to both selected users and synced `<group>-{realm}` groups.
  - Persists `USER_DOMAIN`, `AD_SYNC_ENABLED=True`, `DEFAULT_REALM`, `AD_ADMIN_USERS`, `AD_ADMIN_GROUPS`, and `PVE_ROLE` via `agent.set_env` + `agent.dump_env()` (exposed in `get-configuration` as `default_realm`, `admin_users_list`, `admin_groups_list`, `admin_users`, `admin_groups`, and `pve_role`).
- When `enable == false`:
  - Removes the managed NS8 realm from Proxmox `/access/domains/{realm}` (never touching built-in `pam` or `pve` realms), calls `agent.bind_user_domains([])`, removes the `ldapproxy` firewall rich rule, sets `AD_SYNC_ENABLED=False`, and calls `agent.dump_env()`.

### 4.3 Output Contract (`validate-output.json`)
```json
{
  "status": "ok",
  "realm": "corp.example.org",
  "type": "ldap",
  "pve_role": "Administrator",
  "synced_admins": ["genera@corp.example.org", "administrator@corp.example.org"],
  "synced_groups": ["admins-corp.example.org"]
}
```

---

## 5. Restic Backup Separation (`state-include.conf` & `module-dump-state`)

### 5.1 Included State ONLY
- `imageroot/bin/module-dump-state` creates an atomic online SQLite backup (`sqlite3 /var/lib/pve-cluster/config.db ".backup ..."`) of Proxmox's `pmxcfs` backing database plus SSH/SSL cluster metadata and NS8 `environment` state into a staging dump folder, cleaned up after backup by `imageroot/bin/module-cleanup-state`.
- `imageroot/etc/state-include.conf` lists **only** module configuration files and the `config.db` state dump.
- **Hard Invariant:** `/var/lib/vz`, `${VM_STORAGE_PATH}`, `.qcow2`, `.raw`, `.vma`, and ZFS zvols are **strictly forbidden** in `state-include.conf` and `module-dump-state`.

### 5.2 Restore & Clone (`restore-module` / `clone-module`)
- `restore-module/06copyenv` & `50configure`: Restores module environment (remapping deterministic `PVE_NODE_IP=10.254.239.<NODE_ID>` and `PVE_HOSTNAME=pve-node<NODE_ID>` to the target node's `NODE_ID` without overwriting updated `PROXMOX_VE_IMAGE`), restores `config.db` prior to starting `proxmox-ve.service`, calls `agent.dump_env()`, and re-registers Traefik/firewall rules.

---

## 6. VM-Backup-Warnampel (`get-configuration` -> `Status.vue`)

- During `get-configuration/20read`, the backend queries `pve_api.py` `get /cluster/backup`:
  - `job_count = len([job for job in jobs if job.get("enabled", 1)])`
  - `has_backup_jobs = job_count > 0`
  - `warning_active = not has_backup_jobs`
- In `ui/src/views/Status.vue`, whenever `backup_status.warning_active === true`, a prominent `<NsInlineNotification kind="warning">` banner warns the administrator that NS8 Restic backs up Proxmox configuration only and directs them to configure `vzdump` (SMB/NFS) or Proxmox Backup Server in the Proxmox WebUI.
