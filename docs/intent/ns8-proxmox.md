# Statement of Intent: `ns8-proxmox`

**Status:** Bestätigt (2026-12-05)

## Kern-Zielbild

- **Outcome:** Ein per **1-Klick** installierbares, privilegiertes (`org.nethserver.rootfull: 1`) NethServer-8-Community-Modul mit echtem **Proxmox VE** direkt auf `/dev/kvm` (VMs + LXC, optionales Host-ZFS per UI-Schalter) und einer schlanken **NS8-Infrastruktur-Schaltzentrale**.
- **User:** KMU-Admins und NS8-Community-Nutzer auf Bare-Metal-Hosts (Rocky Linux 9 & Debian 12), denen für 90 % der Workloads normale NS8-Module reichen, die aber einzelne nicht-containerisierbare Hersteller-Software (z. B. Windows-Applikationen/Appliances) als klassische VM betreiben wollen.
- **Why now:** VM-Virtualisierung lässt sich bei Bedarf per **1-Klick** auf bestehenden NS8-Servern nachrüsten (statt jeden Server vorab mit Proxmox unter NS8 aufzusetzen) und nutzt bei mehreren Servern direkt das vorhandene **NS8-WireGuard-Mesh** als Multi-Node-Unterbau.
- **Success:** Risikofreier Erststart (NAT-Bridge, Traefik inkl. noVNC-WebSockets, optionaler Notfall-Port `8006`, automatischer NS8-AD/LDAP-Realm) sowie geführte NS8-UI-Steuerung für **echte Host-LAN-Bridge** (mit Rollback & lokaler NS8-AD-Erreichbarkeit), **Host-ZFS** (mit Secure-Boot-Check), **2-stufiges Multi-Node** (Corosync <10 ms im LAN; autarke Nodes mit Remote-Migration/Sync/PDM über WAN) und **VM-Backup-Warnampel**.
- **Constraint:** Läuft auf Standard-Rocky-9 und Debian-12 mit deterministischer Overlay-IP pro Node (`pmxcfs`-Stabilität), ohne beim Installieren aktive Host-Netzwerkkarten abzuschneiden oder das NS8-Restic-Backup (sichert nur PVE-Config) mit offenen VM-Disks zu korrumpieren.
- **Out of scope:** Kein Nachbau der VM-/LXC-Steuerung im NS8-Cockpit-UI (bleibt zu 100 % im originalen Proxmox-WebUI), kein Nested-PVE-Kernel in einer Zwischen-VM, kein Corosync-Cluster über hochlatente WAN-Strecken und keine rohen VM-Disks im NS8-Restic-Backup.

---

## Getroffene Architektur-Entscheidungen (Interview-Protokoll)

1. **Echtes Proxmox VE statt Minimal-KVM:** Volles Proxmox-Ökosystem (UI, noVNC, Snapshots, `vzdump`/PBS, LXC, ZFS, Multi-Node) statt eigenem Libvirt-Wrapper.
2. **Direkter Podman-Systemd-Container + optionaler Host-ZFS-Installer:** Proxmox läuft ohne Nested-VM direkt auf dem NS8-Host-Kernel (`/dev/kvm`-Passthrough für native VM-Performance, geringer Leerlauf-RAM). ZFS-/Kernel-Pakete können über das `rootfull`-Modul optional auf Rocky 9 / Debian 12 nachinstalliert werden (inkl. vorherigem UEFI-Secure-Boot-Check); Standard-Fallback ist Directory/QCOW2. LXC läuft container-kompatibel (`unconfined`).
3. **Zweistufiges Multi-Node über das NS8-WireGuard-VPN (`wg0`):**
   - Deterministische Overlay-IPs pro NS8-Node verhindern `pmxcfs`-Quorumverlust bei Container-Neustarts.
   - **Gleicher Standort / LAN (< 10 ms):** Klassischer PVE-Corosync-Cluster (`pvecm`).
   - **Standortübergreifend / WAN (> 10 ms):** Autarke Proxmox-Nodes/Standort-Cluster, gekoppelt über das NS8-VPN für Remote-Live-Migration (`qm remote-migrate`), ZFS-/PBS-Sync und optionalen Proxmox Datacenter Manager (PDM) – damit Außenstandorte bei Internetausfall überlebensfähig bleiben.
4. **Sicherer 2-Stufen-Modus für VM-Netzwerke:**
   - **Stufe 1 (1-Klick-Default):** Interne NAT-Bridge (`vmbr0`) ohne Eingriff in aktive Host-NICs (Cloud-/Hetzner-MAC-Filter-sicher).
   - **Stufe 2 (Schaltbar im NS8-UI):** Geführte Einrichtung einer echten Linux-Host-Bridge (`br0` -> `vmbr1`) auf einer primären oder sekundären NIC mit automatischem Rollback bei Verbindungsverlust – ermöglicht echte Firmen-LAN-IPs für Gast-VMs **und** direkte Erreichbarkeit lokaler NS8-Dienste (z. B. NS8 Samba AD auf demselben Host, was bei reinem `macvlan` blockiert wäre).
5. **Saubere Backup-Trennung + Warnampel:**
   - NS8-Restic sichert konsistent ausschließlich die Proxmox-Konfiguration (`pmxcfs` `config.db`, Modul-/Netzwerk-State).
   - Große VM-/LXC-Disks werden nativ über Proxmox (`vzdump` auf NAS/SMB/NFS oder Proxmox Backup Server) gesichert.
   - Die NS8-Modul-UI prüft per PVE-API aktiv, ob Backup-Jobs in Proxmox eingerichtet sind, und zeigt andernfalls eine deutliche Warnung.
6. **UI, Traefik & NS8-Auth:**
   - Eigene Traefik-Route mit TLS-Backend (`insecureSkipVerify`) und WebSocket-Support für noVNC/xterm.js + optional schaltbarer lokaler Notfall-Port `8006`.
   - Automatische Synchronisation/Einbindung einer vorhandenen NS8-User-Domain (Samba AD / OpenLDAP) als Proxmox-Auth-Realm (zusätzlich zu `root@pam`).
   - Schlanke NS8-Cockpit-UI als reine Infrastruktur-Schaltzentrale; sämtliche VM-/LXC-Operationen verbleiben im originalen Proxmox-WebUI.
