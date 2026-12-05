#!/usr/bin/env bash
#
# Copyright (C) 2026 NethServer Community
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Dead-man's-switch auto-rollback script for Host-LAN-Bridge (br-pve0).
# Invoked by transient systemd timer ns8-pve-bridge-rollback-${MODULE_ID}.timer
# if the administrator does not confirm connectivity within the timeout window.

set -uo pipefail

MODULE_ID="${1:-proxmox1}"
HOST_NIC="${2:-}"
ORIG_CON="${3:-}"
BRIDGE_NAME="br-pve0"
PVE_BRIDGE="vmbr1"
STATE_DIR="/var/lib/nethserver/${MODULE_ID}/state"
ENV_FILE="${STATE_DIR}/environment"

log_msg() {
    logger -t "ns8-pve-bridge-rollback" "[${MODULE_ID}] $*" 2>/dev/null || true
    echo "[ns8-pve-bridge-rollback][${MODULE_ID}] $*" >&2
}

read_env_var() {
    local key="$1"
    grep -E "^${key}=" "${ENV_FILE}" 2>/dev/null | tail -n 1 | cut -d'=' -f2- || true
}

if [[ -f "${ENV_FILE}" ]]; then
    PENDING_VAL="$(read_env_var "BRIDGE_ROLLBACK_PENDING")"
    if [[ "${PENDING_VAL:-True}" == "False" || "${PENDING_VAL:-true}" == "false" ]]; then
        log_msg "Bridge already confirmed; skipping rollback."
        exit 0
    fi
    if [[ -z "${HOST_NIC}" ]]; then
        HOST_NIC="$(read_env_var "BRIDGED_NIC")"
    fi
    if [[ -z "${ORIG_CON}" ]]; then
        ORIG_CON="$(read_env_var "ORIG_NM_CONNECTION")"
    fi
fi

log_msg "Dead-man's-switch timer expired! Rolling back ${BRIDGE_NAME} and restoring ${HOST_NIC}."

# 1. Detach container veth / vmbr1 best-effort
SHORT_ID="$(echo "${MODULE_ID}" | tr -cd 'a-zA-Z0-9' | cut -c1-8)"
HOST_VETH="vpveh${SHORT_ID:-pve}"
ip link del "${HOST_VETH}" 2>/dev/null || true
podman exec "${MODULE_ID}-pve" ip link del "${PVE_BRIDGE}" 2>/dev/null || true

# 2. Tear down NetworkManager bridge & bridge-slave connections
if command -v nmcli >/dev/null 2>&1; then
    if [[ -n "${HOST_NIC}" ]]; then
        SLAVE_CON="${BRIDGE_NAME}-slave-${HOST_NIC}"
        nmcli connection down "${SLAVE_CON}" 2>/dev/null || true
        nmcli connection delete "${SLAVE_CON}" 2>/dev/null || true
    fi
    nmcli connection down "${BRIDGE_NAME}" 2>/dev/null || true
    nmcli connection delete "${BRIDGE_NAME}" 2>/dev/null || true

    if [[ -n "${ORIG_CON}" ]]; then
        nmcli connection modify "${ORIG_CON}" connection.autoconnect yes 2>/dev/null || true
        nmcli connection up "${ORIG_CON}" 2>/dev/null || true
    elif [[ -n "${HOST_NIC}" ]]; then
        nmcli device connect "${HOST_NIC}" 2>/dev/null || true
    fi
fi

# 3. Ensure kernel bridge is cleaned up if created outside NetworkManager
if [[ -n "${HOST_NIC}" ]]; then
    ip link set dev "${HOST_NIC}" nomaster 2>/dev/null || true
    ip link set dev "${HOST_NIC}" up 2>/dev/null || true
fi
ip link del "${BRIDGE_NAME}" 2>/dev/null || true

# 4. Update NS8 module state environment to reflect NAT restoration
if [[ -f "${ENV_FILE}" ]]; then
    sed -i \
        -e '/^NETWORK_MODE=/d' \
        -e '/^BRIDGE_NAME=/d' \
        -e '/^BRIDGED_NIC=/d' \
        -e '/^BRIDGE_ROLLBACK_PENDING=/d' \
        -e '/^BRIDGE_ROLLBACK_DEADLINE=/d' \
        "${ENV_FILE}"
    {
        echo "NETWORK_MODE=nat"
        echo "BRIDGE_NAME="
        echo "BRIDGED_NIC="
        echo "BRIDGE_ROLLBACK_PENDING=False"
        echo "BRIDGE_ROLLBACK_DEADLINE=0"
    } >> "${ENV_FILE}"
fi

log_msg "Host NIC ${HOST_NIC} restored to standalone NAT mode."
exit 0
