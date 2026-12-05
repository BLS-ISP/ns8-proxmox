#!/usr/bin/env bash
# ns8-pve-preinit.sh
# Runs inside the Proxmox VE container BEFORE pve-cluster.service starts:
# 1. Extracts deterministic PVE_NODE_IP (10.254.239.<NODE_ID>) & PVE_HOSTNAME (pve-node<NODE_ID>)
#    so pmxcfs (/etc/pve FUSE mount) never loses quorum across Podman restarts.
# 2. Configures default internal NAT bridge vmbr0 (10.254.240.1/24 + MASQUERADE) if absent.
# 3. Ensures LXC AppArmor unconfined snippet is present for Rocky Linux 9 SELinux hosts.

set -euo pipefail

log() {
    echo "[ns8-pve-preinit] $*"
}

# Import container environment variables passed to PID 1 (/sbin/init) by Podman
if [[ -r /proc/1/environ ]]; then
    while IFS='=' read -r -d '' key val; do
        case "${key}" in
            NODE_ID|PVE_NODE_IP|PVE_HOSTNAME|PVE_DOMAIN|PVE_NAT_ADDR|PVE_NAT_SUBNET)
                if [[ -z "${!key:-}" && -n "${val}" ]]; then
                    export "${key}=${val}"
                fi
                ;;
        esac
    done < /proc/1/environ
fi

NODE_ID="${NODE_ID:-1}"
PVE_NODE_IP="${PVE_NODE_IP:-10.254.239.${NODE_ID}}"
PVE_HOSTNAME="${PVE_HOSTNAME:-pve-node${NODE_ID}}"
PVE_DOMAIN="${PVE_DOMAIN:-proxmox.internal}"
PVE_NAT_ADDR="${PVE_NAT_ADDR:-10.254.240.1/24}"
PVE_NAT_GW="${PVE_NAT_ADDR%/*}"
PVE_NAT_MASK="${PVE_NAT_ADDR#*/}"
PVE_NAT_SUBNET="${PVE_NAT_SUBNET:-10.254.240.0/24}"

log "Initializing node identity: PVE_HOSTNAME=${PVE_HOSTNAME} PVE_NODE_IP=${PVE_NODE_IP}"

# Persist environment for downstream systemd units inside the container
umask 0077
cat > /etc/default/ns8-pve <<EOF
NODE_ID=${NODE_ID}
PVE_NODE_IP=${PVE_NODE_IP}
PVE_HOSTNAME=${PVE_HOSTNAME}
PVE_DOMAIN=${PVE_DOMAIN}
PVE_NAT_ADDR=${PVE_NAT_ADDR}
PVE_NAT_SUBNET=${PVE_NAT_SUBNET}
EOF
umask 0022

# 1. Ensure /etc/hostname and live kernel hostname match PVE_HOSTNAME
printf '%s\n' "${PVE_HOSTNAME}" > /etc/hostname
hostname "${PVE_HOSTNAME}" 2>/dev/null || true

# Bind deterministic PVE_NODE_IP on loopback if no overlay interface already owns it,
# allowing pmxcfs and pveproxy/corosync to bind to PVE_NODE_IP reliably at boot.
if ! ip -4 -o addr show | grep -qE "[[:space:]]${PVE_NODE_IP}/"; then
    log "Assigning deterministic overlay IP ${PVE_NODE_IP}/32 to lo"
    ip addr add "${PVE_NODE_IP}/32" dev lo
fi

# Update /etc/hosts in-place (preserving Podman bind-mount inode to avoid EBUSY on mv)
HOSTS_TMP="$(mktemp /tmp/ns8-hosts.XXXXXX)"
if [[ -f /etc/hosts ]]; then
    grep -vE "(^127\.0\.1\.1[[:space:]]|^${PVE_NODE_IP//./\\.}[[:space:]]|[[:space:]]${PVE_HOSTNAME}([[:space:]]|$|\.))" /etc/hosts > "${HOSTS_TMP}" || true
fi
if ! grep -qE '^127\.0\.0\.1[[:space:]]' "${HOSTS_TMP}"; then
    printf '127.0.0.1\tlocalhost\n' >> "${HOSTS_TMP}"
fi
printf '%s\t%s.%s %s\n' "${PVE_NODE_IP}" "${PVE_HOSTNAME}" "${PVE_DOMAIN}" "${PVE_HOSTNAME}" >> "${HOSTS_TMP}"
cat "${HOSTS_TMP}" > /etc/hosts
rm -f "${HOSTS_TMP}"

# 2. Ensure storage & cluster backing directories exist
mkdir -p \
    /var/lib/pve-cluster \
    /var/lib/vz/images \
    /var/lib/vz/template/iso \
    /var/lib/vz/template/cache \
    /var/lib/vz/dump \
    /var/lib/vz/snippets \
    /etc/network/interfaces.d

if [[ ! -f /etc/ssh/ssh_host_rsa_key ]]; then
    ssh-keygen -A >/dev/null 2>&1 || true
fi

# 3. Configure default internal NAT bridge vmbr0 (10.254.240.1/24) if not already defined
if [[ ! -f /etc/network/interfaces ]] || ! grep -qE '^[[:space:]]*iface[[:space:]]+vmbr0[[:space:]]' /etc/network/interfaces; then
    log "Writing default NAT bridge vmbr0 (${PVE_NAT_ADDR}) to /etc/network/interfaces"
    cat > /etc/network/interfaces <<EOF
auto lo
iface lo inet loopback

auto vmbr0
iface vmbr0 inet static
	address ${PVE_NAT_GW}/${PVE_NAT_MASK}
	bridge-ports none
	bridge-stp off
	bridge-fd 0
	# NS8 Default Internal VM NAT Bridge

source /etc/network/interfaces.d/*
EOF
fi

if ! ip link show dev vmbr0 >/dev/null 2>&1; then
    log "Creating internal NAT bridge vmbr0"
    ip link add name vmbr0 type bridge
fi
ip link set dev vmbr0 up
if ! ip -4 -o addr show dev vmbr0 | grep -qF " ${PVE_NAT_ADDR} "; then
    ip addr add "${PVE_NAT_ADDR}" dev vmbr0 2>/dev/null || true
fi

# Enable IPv4 forwarding and outbound NAT MASQUERADE for guest VMs/LXCs on vmbr0
sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true

if command -v iptables >/dev/null 2>&1 && \
   (iptables -t nat -C POSTROUTING -s "${PVE_NAT_SUBNET}" ! -d "${PVE_NAT_SUBNET}" -j MASQUERADE 2>/dev/null || \
    iptables -t nat -A POSTROUTING -s "${PVE_NAT_SUBNET}" ! -d "${PVE_NAT_SUBNET}" -j MASQUERADE 2>/dev/null); then
    log "Configured iptables MASQUERADE for ${PVE_NAT_SUBNET}"
elif command -v nft >/dev/null 2>&1; then
    nft add table ip ns8_pve_nat 2>/dev/null || true
    nft 'add chain ip ns8_pve_nat postrouting { type nat hook postrouting priority 100 ; }' 2>/dev/null || true
    if ! nft list chain ip ns8_pve_nat postrouting 2>/dev/null | grep -qF "${PVE_NAT_SUBNET}"; then
        nft add rule ip ns8_pve_nat postrouting ip saddr "${PVE_NAT_SUBNET}" ip daddr != "${PVE_NAT_SUBNET}" masquerade
    fi
    log "Configured nftables MASQUERADE for ${PVE_NAT_SUBNET}"
fi

# 4. Configure LXC AppArmor compatibility snippet for Rocky Linux 9 / SELinux hosts
mkdir -p /usr/share/lxc/config/common.conf.d
cat > /usr/share/lxc/config/common.conf.d/99-ns8-unconfined.conf <<'EOF'
# Managed by ns8-pve-preinit: Rocky Linux 9 (SELinux) hosts do not load kernel AppArmor.
# Running LXC guests with unconfined AppArmor profile prevents container startup failures.
lxc.apparmor.profile = unconfined
EOF

log "Pre-initialization completed successfully."
