#!/usr/bin/env bash
# ns8-pve-preinit.sh
# Runs inside the Proxmox VE container BEFORE pve-cluster.service starts:
# 1. Extracts deterministic PVE_NODE_IP (10.254.239.<NODE_ID>) & PVE_HOSTNAME (pve-node<NODE_ID>),
#    assigns PVE_NODE_IP to dedicated non-loopback interface `ns8pve0`, and sanitizes /etc/hosts
#    and /etc/pve so pmxcfs (/etc/pve FUSE mount) always mounts online and quorate.
# 2. Configures default internal NAT bridge vmbr0 (10.254.240.1/24 + MASQUERADE) if absent.
# 3. Ensures LXC AppArmor unconfined snippet is present for Rocky Linux 9 SELinux hosts.

set -eu

log() {
    echo "[ns8-pve-preinit] $*"
}

# Import container environment variables passed to PID 1 (/sbin/init) by Podman/Docker
if [[ -r /proc/1/environ ]]; then
    while IFS='=' read -r -d '' key val; do
        case "${key}" in
            NODE_ID|PVE_NODE_IP|PVE_HOSTNAME|PVE_DOMAIN|PVE_NAT_ADDR|PVE_NAT_SUBNET)
                if [[ -z "${!key:-}" && -n "${val}" ]]; then
                    export "${key}=${val}"
                fi
                ;;
        esac
    done < /proc/1/environ || true
fi

NODE_ID="${NODE_ID:-1}"
PVE_NODE_IP="${PVE_NODE_IP:-10.254.239.${NODE_ID}}"
PVE_HOSTNAME="${PVE_HOSTNAME:-pve-node${NODE_ID}}"
PVE_DOMAIN="${PVE_DOMAIN:-proxmox.internal}"
PVE_FQDN="${PVE_HOSTNAME}.${PVE_DOMAIN}"
PVE_OVERLAY_IFACE="ns8pve0"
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
printf '%s\n' "${PVE_HOSTNAME}" > /etc/hostname 2>/dev/null || true
hostname "${PVE_HOSTNAME}" 2>/dev/null || true

# Bind deterministic PVE_NODE_IP to dedicated non-loopback virtual interface `ns8pve0`
# (never `lo`, because pmxcfs and Corosync/kronosnet require a non-loopback interface).
ip addr del "${PVE_NODE_IP}/32" dev lo 2>/dev/null || true
if ! ip link show dev "${PVE_OVERLAY_IFACE}" >/dev/null 2>&1; then
    log "Creating non-loopback deterministic node interface ${PVE_OVERLAY_IFACE}"
    ip link add name "${PVE_OVERLAY_IFACE}" type dummy 2>/dev/null || \
        ip link add name "${PVE_OVERLAY_IFACE}" type bridge
fi
ip link set dev "${PVE_OVERLAY_IFACE}" up
addr_dump="$(ip -4 -o addr show)"
if [[ "${addr_dump}" != *" ${PVE_NODE_IP}/"* ]]; then
    log "Assigning deterministic overlay IP ${PVE_NODE_IP}/32 to ${PVE_OVERLAY_IFACE}"
    ip addr add "${PVE_NODE_IP}/32" dev "${PVE_OVERLAY_IFACE}"
fi

# Update /etc/hosts in-place (preserving bind-mount inode to avoid EBUSY on mv):
# - Strip any Podman/Docker auto-injected IPv4/IPv6 mapping for PVE_HOSTNAME or 127.0.1.1
# - Preserve localhost, IPv6 loopback, and host.containers.internal / host.docker.internal
# - Map PVE_NODE_IP deterministically to PVE_FQDN and PVE_HOSTNAME
HOSTS_TMP="$(mktemp /tmp/ns8-hosts.XXXXXX)"
if [[ -f /etc/hosts ]]; then
    awk -v hn="${PVE_HOSTNAME}" -v fqdn="${PVE_FQDN}" -v nip="${PVE_NODE_IP}" '
        /^[[:space:]]*#/ || NF == 0 { print; next }
        $1 == "127.0.1.1" || $1 == nip { next }
        {
            out = ""
            kept = 0
            for (i = 2; i <= NF; i++) {
                if ($i == hn || $i == fqdn) continue
                out = out " " $i
                kept++
            }
            if (kept > 0) {
                print $1 out
            }
        }
    ' /etc/hosts > "${HOSTS_TMP}"
fi
if ! grep -E '^[[:space:]]*127\.0\.0\.1[[:space:]]' "${HOSTS_TMP}" >/dev/null 2>&1; then
    printf '127.0.0.1\tlocalhost\n' >> "${HOSTS_TMP}"
fi
printf '%s\t%s %s\n' "${PVE_NODE_IP}" "${PVE_FQDN}" "${PVE_HOSTNAME}" >> "${HOSTS_TMP}"
cat "${HOSTS_TMP}" > /etc/hosts
rm -f "${HOSTS_TMP}"

# 2. Prepare pmxcfs (/var/lib/pve-cluster & /etc/pve), rrdcached, and storage directories
mkdir -p \
    /var/lib/pve-cluster \
    /var/lib/pve-cluster/backup \
    /var/lib/rrdcached/db \
    /var/lib/rrdcached/journal \
    /run/pve-cluster \
    /var/lib/vz/images \
    /var/lib/vz/template/iso \
    /var/lib/vz/template/cache \
    /var/lib/vz/dump \
    /var/lib/vz/snippets \
    /etc/network/interfaces.d

chmod 0750 /var/lib/pve-cluster
chmod 0700 /var/lib/pve-cluster/backup
chown root:www-data /run/pve-cluster 2>/dev/null || true
chmod 0750 /run/pve-cluster

# On fresh standalone initialization (no config.db yet), ensure no stray /etc/corosync/corosync.conf
# forces pmxcfs out of standalone quorate local mode.
if [[ ! -f /var/lib/pve-cluster/config.db ]]; then
    rm -f /etc/corosync/corosync.conf
fi

# libfuse2 (used by pmxcfs) refuses to mount onto /etc/pve if the directory is non-empty!
# If /etc/pve is not yet a FUSE mountpoint, stash any stray files and ensure an empty 0750 mountpoint.
if ! mountpoint -q /etc/pve 2>/dev/null; then
    if [[ -d /etc/pve ]] && [[ -n "$(ls -A /etc/pve 2>/dev/null || true)" ]]; then
        log "Stashing stray pre-mount files from /etc/pve before starting pmxcfs"
        stash_dir="/var/lib/pve-cluster/premount-stash"
        rm -rf "${stash_dir}"
        mkdir -p "${stash_dir}"
        cp -a /etc/pve/. "${stash_dir}/" 2>/dev/null || true
        find /etc/pve -mindepth 1 -delete
    fi
    mkdir -p /etc/pve
    chown root:www-data /etc/pve 2>/dev/null || true
    chmod 0750 /etc/pve
fi

if [[ ! -f /etc/fuse.conf ]] || ! grep -E '^user_allow_other' /etc/fuse.conf >/dev/null 2>&1; then
    printf 'user_allow_other\n' >> /etc/fuse.conf
fi

if [[ ! -f /etc/ssh/ssh_host_rsa_key ]]; then
    ssh-keygen -A >/dev/null 2>&1 || true
fi

# 3. Configure default internal NAT bridge vmbr0 (10.254.240.1/24) if not already defined
if [[ ! -f /etc/network/interfaces ]] || ! grep -E '^[[:space:]]*iface[[:space:]]+vmbr0[[:space:]]' /etc/network/interfaces >/dev/null 2>&1; then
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
vmbr0_addrs="$(ip -4 -o addr show dev vmbr0)"
if [[ "${vmbr0_addrs}" != *" ${PVE_NAT_ADDR} "* ]]; then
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
    nft_rules="$(nft list chain ip ns8_pve_nat postrouting 2>/dev/null || true)"
    if [[ "${nft_rules}" != *"${PVE_NAT_SUBNET}"* ]]; then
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

log "Pre-initialization completed successfully (hostname=$(hostname), ip=${PVE_NODE_IP})."
