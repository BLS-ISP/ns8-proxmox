# `ns8-proxmox` — Proxmox VE 9 Module for NethServer 8

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![NethServer 8](https://img.shields.io/badge/NethServer-8-0072CE)](https://www.nethserver.org/)
[![Proxmox VE 9](https://img.shields.io/badge/Proxmox%20VE-9.3%20(Trixie)-E57000)](https://www.proxmox.com/)

> **Sprache / Language:** [Deutsch](#deutsch--administrations--architektur-handbuch) | [English](#english--administration--architecture-guide)

---

## Deutsch — Administrations- & Architektur-Handbuch

### 1. Überblick & Kernnutzen

`ns8-proxmox` rüstet ein vollwertiges **Proxmox Virtual Environment 9 (PVE 9.3, Debian 13 Trixie)** per **1-Klick** als privilegiertes (`org.nethserver.rootfull="1"`) Modul auf bestehenden **NethServer-8-Hosts** (Rocky Linux 9 & Debian 12) nach — **ohne** Nested-Hypervisor-Zwischen-VM.

QEMU/KVM-Gastmaschinen und LXC-Container laufen direkt auf dem `/dev/kvm`-Kernel des NS8-Hosts bei nativer Bare-Metal-Performance und minimalem Leerlauf-Speicherbedarf. Während 100 % der täglichen VM-/LXC-Verwaltung (Erstellen, Start/Stopp, noVNC-Konsole, Snapshots, Backups) in der originalen **Proxmox-WebUI** verbleiben, dient die **NS8-Cockpit-Oberfläche** als sichere **Infrastruktur-Schaltzentrale** für Host-Netzwerk, Storage/ZFS, NS8-AD/LDAP-Anbindung, Backup-Überwachung und Multi-Node-Kopplung.

### 2. Architektur auf einen Blick

```mermaid
flowchart TB
    Admin["Administrator Browser"]
    Traefik["NS8 Traefik Proxy<br/>HTTPS + WSS (noVNC / xterm.js)"]
    Cockpit["NS8 Cockpit UI<br/>Infrastruktur-Schaltzentrale"]
    Agent["NS8 Rootful Module Agent<br/>(imageroot actions)"]
    Pod["Rootful Podman Systemd Container<br/>proxmox-ve.service (Debian 13 + PVE 9)"]
    KVM["NS8 Host Kernel<br/>/dev/kvm, /dev/vhost-net, /dev/zfs"]
    NAT["Stufe 1: vmbr0 (Internes NAT)<br/>10.254.240.1/24"]
    Bridge["Stufe 2: br-pve0 -> vmbr1<br/>Echte Linux-Host-LAN-Bridge (60s Rollback)"]
    WG["NS8 WireGuard Mesh (wg0)<br/>Deterministisches Overlay 10.254.239.&lt;NODE_ID&gt;"]

    Admin --> Cockpit
    Admin --> Traefik
    Cockpit --> Agent
    Traefik -->|"127.0.0.1:${TCP_PORT} -> :8006"| Pod
    Agent -->|"pvesh / nmcli / zpool"| Pod
    Pod --> KVM
    Pod --> NAT
    Pod --> Bridge
    Pod --> WG
```

### 3. Systemvoraussetzungen

- **Betriebssystem:** Rocky Linux 9 / AlmaLinux 9 / RHEL 9 oder Debian 12 (Bookworm) mit installiertem NethServer 8.
- **CPU-Virtualisierung:** Intel VT-x oder AMD-V im BIOS/UEFI aktiviert (`/dev/kvm` vorhanden).
- **Maximal 1 Instanz pro NS8-Node** (`org.nethserver.max-per-node="1"`).

### 4. Installation (1-Klick / CLI)

Über das NS8 Software Center oder per CLI auf dem Leader-Node:

```bash
add-module ghcr.io/bls-isp/proxmox:latest 1
```

Nach der Installation in der NS8-Cockpit-UI unter **Proxmox VE -> Einstellungen**:
1. **FQDN & Traefik-Instanz** vergeben (z. B. `pve.firma.lan` mit Let's Encrypt; bei Multi-Node-Clustern mit nur einer öffentlichen WAN-IP auf Node 1 kann direkt `traefik1` über das `wg0`-VPN ausgewählt werden) — Traefik richtet automatisch HTTPS inklusive WebSocket-Durchleitung für **noVNC** und **xterm.js** ein.
2. Optional den lokalen **Notfall-Port `8006/tcp`** aktivieren, um Proxmox auch bei Wartungsarbeiten an Traefik direkt per `https://<HOST-IP>:8006` zu erreichen.

### 5. Die 5 Infrastruktur-Säulen im Detail

#### A. Deterministische Node-Identität (`pmxcfs`-Quorum-Schutz)
Jeder NS8-Node erhält automatisch die feste Overlay-IP `10.254.239.<NODE_ID>` und den Hostnamen `pve-node<NODE_ID>`. `ns8-pve-preinit.service` setzt diese Zuordnung **vor** dem Start von `pve-cluster.service` in `/etc/hosts` und auf dem dedizierten Nicht-Loopback-Interface `ns8pve0`, sodass das Proxmox-Cluster-Dateisystem (`/etc/pve` FUSE) bei Podman- oder Server-Neustarts niemals das Quorum verliert.

#### B. NS8-Benutzerdomänen (Samba AD / OpenLDAP) mit Live-Verzeichnissuche & Rollenwahl
Unter **Einstellungen** lässt sich eine vorhandene NS8-Benutzerdomäne per 1-Klick als Authentifizierungs-Realm in Proxmox einbinden (`sync-user-domain`):
- **Live-Benutzer- & Gruppensuche (`list-domain-principals`):** Durchsucht NS8 Samba AD / OpenLDAP in Echtzeit nach Benutzernamen, Anzeigenamen, E-Mail-Adressen und Gruppenbeschreibungen mit komfortabler Multi-Select-Chip-Auswahl.
- **Proxmox-Rollenwahl (`pve_role`) & UPN-unabhängiges Search-then-Bind:** Nutzt DN-Auflösung über `sAMAccountName`/`uid`, weist ausgewählten Benutzern und Gruppen (inkl. automatischer Auflösung von AD-Gruppen wie `"Domain Admins"`) wahlweise `Administrator` (Standard), `PVEAdmin`, `PVEVMAdmin`, `PVEVMUser` oder `PVEAuditor` auf `/` zu und lädt Podman-Portregeln nach Firewall-Änderungen unterbrechungsfrei nach (`podman network reload`).
- **Anmelde-Hinweis im Proxmox-WebUI:** Geben Sie im Proxmox-Anmeldefenster nur den kurzen Benutzernamen ohne `@domain` ein (z. B. `genera` statt `genera@ad.firma.lan`) und achten Sie darauf, dass Ihr AD/LDAP-Realm als Standard-Realm ausgewählt ist.
- Optional kann zusätzlich ein Notfall-Passwort für den lokalen `root@pam`-Zugang gesetzt werden.

#### C. Zweistufiges VM-Netzwerk mit 60-Sekunden-Auto-Rollback
- **Stufe 1 — Internes NAT (`vmbr0`, Standard):** Risikofreier Sofortstart (`10.254.240.1/24` mit MASQUERADE). Verändert keine aktive Host-Netzwerkkarte und ist zu 100 % kompatibel mit strengen MAC-Filtern bei Cloud-/Dedicated-Providern (z. B. Hetzner, OVH).
- **Stufe 2 — Echte Linux-Host-LAN-Bridge (`br-pve0` -> `vmbr1`):** Bindet eine physische Netzwerkkarte geführt über NetworkManager (`nmcli`) in eine echte Linux-Bridge ein.
  - **Vorteil gegenüber `macvlan`:** Gast-VMs erhalten echte Firmen-LAN-IPs **und** erreichen lokale NS8-Dienste auf demselben Blech (z. B. einen lokalen NS8 Samba Active Directory Domain Controller).
  - **Dead-Man's-Switch:** Beim Aktivieren startet ein transienter 60-Sekunden-Systemd-Timer (`ns8-pve-bridge-rollback`). Bestätigt der Administrator die Verbindung im UI nicht rechtzeitig per Klick auf **„Verbindung bestätigen"**, stellt der Host das ursprüngliche NIC-Profil vollautomatisch wieder her.

#### D. Storage: `local-qcow2` (Standard) & Optionales Host-ZFS
- **Standard (`local-qcow2`):** Sofort nutzbarer Directory-Storage unter `/var/lib/nethserver/<MODULE_ID>/vz` mit `qcow2`-Snapshot-Unterstützung für VMs sowie ISO- und LXC-Template-Ablage.
- **Optionales Host-ZFS:** Über **Storage & ZFS** kann OpenZFS auf Rocky 9 oder Debian 12 nachinstalliert und `/dev/zfs` in den Container durchgereicht werden. Ist **UEFI Secure Boot** aktiv und kein signiertes `zfs`-Kernelmodul geladen, blockiert das Modul die Installation sauber mit einer verständlichen Validierungsmeldung statt in einen defekten Treiberzustand zu laufen.

#### E. Zweistufiges Multi-Node über NS8-WireGuard (`wg0`)
`ns8-proxmox` nutzt das bestehende NS8-WireGuard-VPN (`wg0`) und misst live die Paketlaufzeit (RTT) zu allen Cluster-Nodes:
- **Gleicher Standort / LAN (`< 10 ms` RTT) -> `corosync-lan`:** Empfiehlt einen klassischen Proxmox-Corosync-Cluster (`pvecm`).
- **Außenstandorte / WAN (`>= 10 ms` RTT) -> `wan-federation`:** Schützt vor gefährlichem Corosync-Quorumverlust über das Internet! Jeder Standort bleibt im `pmxcfs`-Quorum autark (überlebt Internetausfälle) und koppelt sich über das NS8-VPN für **Remote-Live-Migration** (`qm remote-migrate`), **PBS-/ZFS-Replikation** und optionalen **Proxmox Datacenter Manager (PDM)**.

#### F. Saubere Backup-Trennung & VM-Backup-Warnampel
- **NS8-Restic-Backup:** Sichert konsistent **ausschließlich** die Proxmox-Konfiguration (`config.db` SQLite-Online-Dump, Schlüssel, Modul-Umgebung) — **niemals** offene Multi-GB-VM-Disks unter `/var/lib/vz`.
- **VM-Backup-Warnampel:** Solange in Proxmox kein nativer Backup-Job (`vzdump` auf NAS/SMB/NFS oder **Proxmox Backup Server**) eingerichtet ist, zeigt `Status.vue` eine deutliche gelbe Warnmeldung an.

---

## English — Administration & Architecture Guide

### 1. Overview & Value Proposition

`ns8-proxmox` adds a genuine **Proxmox Virtual Environment 9 (PVE 9.3, Debian 13 Trixie)** stack via **1-click** as a privileged (`org.nethserver.rootfull="1"`) NethServer 8 community module on standard **Rocky Linux 9** and **Debian 12** hosts — **without** a nested hypervisor VM.

QEMU/KVM virtual machines and LXC containers execute directly against the NS8 host kernel (`/dev/kvm`) for native hardware performance and minimal idle RAM overhead. All day-to-day VM and LXC lifecycle operations stay 100% inside the native **Proxmox WebUI**, while the **NS8 Cockpit UI** serves strictly as the **Infrastructure Control Center** for Traefik ingress, NS8 AD/LDAP authentication, safe host LAN bridging, optional Host-ZFS provisioning, backup safety, and WireGuard multi-node networking.

### 2. Quick Installation

Install from the NS8 Software Center or run on the NS8 leader node:

```bash
add-module ghcr.io/bls-isp/proxmox:latest 1
```

Then open **Proxmox VE -> Settings** in NS8 Cockpit to assign a Traefik **FQDN** (HTTPS + WebSockets for noVNC/xterm.js work out of the box), optionally set an emergency `root@pam` password, and bind your NS8 Samba AD / OpenLDAP domain using the **live AD/LDAP user & group search pickers** (`list-domain-principals`) and Proxmox role selector (`Administrator`, `PVEAdmin`, `PVEVMAdmin`, `PVEVMUser`, `PVEAuditor`). When logging into the Proxmox VE WebUI, enter only the short username (e.g. `genera`, without `@domain`) with the AD/LDAP realm selected.

### 3. Key Architectural Safeguards

| Feature | Behavior & Safety Guarantee |
| :--- | :--- |
| **Deterministic `pmxcfs` Identity** | `ns8-pve-preinit.service` assigns `10.254.239.<NODE_ID>` and `pve-node<NODE_ID>` before `pve-cluster.service` starts, preventing `/etc/pve` FUSE quorum loss across restarts. |
| **Rocky 9 SELinux LXC Support** | Automatically configures `lxc.apparmor.profile = unconfined` so LXC guests boot cleanly on Enterprise Linux 9 hosts without kernel AppArmor. |
| **2-Stage VM Networking** | Starts on safe internal NAT (`vmbr0`, `10.254.240.1/24` — safe on Hetzner/OVH MAC-filtered hosts). Switching to a real Linux host bridge (`br-pve0` -> `vmbr1`) enables real LAN IPs + local NS8 Samba AD reachability, guarded by a **60-second automatic rollback timer**. |
| **Host-ZFS + Secure Boot Check** | Ships with snapshot-ready `local-qcow2` storage by default. Optional OpenZFS installation checks `mokutil`/EFI Secure Boot first and exits cleanly if unsigned kernel modules would be blocked. |
| **Latency-Aware Multi-Node (`wg0`)** | Probes live RTT across NS8's `wg0` mesh: recommends Corosync (`corosync-lan`) below `10 ms`, and blocks accidental WAN Corosync at `>= 10 ms` in favor of autonomous `wan-federation` (`qm remote-migrate`, PBS/ZFS sync, Proxmox Datacenter Manager). |
| **Restic Config-Only + Warnampel** | NS8 Restic backs up `pmxcfs` `config.db` and module config only (never raw `/var/lib/vz` disks). Cockpit displays an active warning banner until at least one `vzdump`/PBS backup job exists in Proxmox. |

---

## Repository Structure & Developer Commands

```text
ns8-proxmox/
├── CAPABILITY_MAP.md          # Capability & boundary mapping
├── Containerfile              # Root NS8 module image (FROM scratch)
├── build-images.sh            # Builds both proxmox-ve runtime & NS8 module images
├── docs/intent/ns8-proxmox.md # Confirmed Statement of Intent
├── specs/                     # Detailed technical specifications (SPEC-*.md)
├── pve-container/             # Debian 13 (Trixie) + Proxmox VE 9 systemd runtime container
├── imageroot/                 # NS8 rootfull systemd unit, actions, Restic hooks & helpers
├── ui/                        # NS8 Cockpit Vue 2 / Carbon Infrastructure Control Center
└── tests/                     # Zero-daemon pytest & NS8 architectural audit suite
```

### Run Automated Tests & Audits
```bash
python3 -m pytest tests/ -v
```

### Build Cockpit UI
```bash
cd ui
npm install
npm run build
```

### Build Container Images
```bash
REPOBASE=ghcr.io/bls-isp IMAGETAG=latest bash build-images.sh
```

---

## License

Licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)** — see [LICENSE](LICENSE).
