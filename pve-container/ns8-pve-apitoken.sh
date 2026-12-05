#!/usr/bin/env bash
# ns8-pve-apitoken.sh
# Runs inside the Proxmox VE container AFTER pve-cluster.service and pvedaemon.service:
# 1. Waits for pmxcfs FUSE (/etc/pve + /etc/pve/.version) and pvedaemon API readiness.
# 2. Ensures node TLS certificates & auth keys are initialized (`pvecm updatecerts`).
# 3. Idempotently provisions dedicated API user & token `ns8-agent@pam!ns8` with
#    `Administrator` role on `/` and writes secret to `/var/lib/pve-cluster/ns8-api.token` (0600).
# 4. Ensures default `local-qcow2` directory storage (`/var/lib/vz`) supporting
#    `images,iso,vztmpl,backup` for snapshot-capable qcow2 VMs and LXC templates.

set -eu

API_USER="ns8-agent@pam"
API_TOKEN_NAME="ns8"
API_FULL_TOKENID="${API_USER}!${API_TOKEN_NAME}"
TOKEN_FILE="/var/lib/pve-cluster/ns8-api.token"
DEFAULT_STORAGE_ID="local-qcow2"
DEFAULT_STORAGE_PATH="/var/lib/vz"
DEFAULT_STORAGE_CONTENT="images,iso,vztmpl,backup"

log() {
    echo "[ns8-pve-apitoken] $*"
}

# 1. Wait for pmxcfs FUSE mount (/etc/pve/.version) and Proxmox API readiness
MAX_WAIT=90
elapsed=0
until mountpoint -q /etc/pve 2>/dev/null \
      && [[ -f /etc/pve/.version ]] \
      && [[ -d /etc/pve/nodes ]] \
      && pvesh get /version --output-format json >/dev/null 2>&1; do
    if (( elapsed >= MAX_WAIT )); then
        log "ERROR: Timed out after ${MAX_WAIT}s waiting for pmxcfs (/etc/pve) and pvedaemon."
        exit 1
    fi
    sleep 2
    elapsed=$(( elapsed + 2 ))
done

log "pmxcfs (/etc/pve) and Proxmox API online; ensuring certificates, token, and default storage."
pvecm updatecerts --silent >/dev/null 2>&1 || true

# 2. Ensure dedicated API user `ns8-agent@pam` exists and holds Administrator on `/`
if ! pvesh get "/access/users/${API_USER}" --output-format json >/dev/null 2>&1; then
    log "Creating dedicated Proxmox API user ${API_USER}"
    pveum user add "${API_USER}" --comment "NethServer 8 Infrastructure Control Agent"
fi

pveum acl modify / -user "${API_USER}" -role Administrator

# 3. Idempotently ensure API token `ns8-agent@pam!ns8` and `/var/lib/pve-cluster/ns8-api.token`
token_exists_in_pve=false
if pvesh get "/access/users/${API_USER}/token/${API_TOKEN_NAME}" --output-format json >/dev/null 2>&1; then
    token_exists_in_pve=true
fi

if [[ "${token_exists_in_pve}" == "true" && -s "${TOKEN_FILE}" ]]; then
    chmod 0600 "${TOKEN_FILE}"
    chown root:root "${TOKEN_FILE}"
    log "Existing API token ${API_FULL_TOKENID} and ${TOKEN_FILE} verified."
else
    if [[ "${token_exists_in_pve}" == "true" ]]; then
        log "Token ${API_FULL_TOKENID} exists in PVE without local secret file; rotating token."
        pvesh delete "/access/users/${API_USER}/token/${API_TOKEN_NAME}" >/dev/null 2>&1 || true
    fi

    log "Generating API token ${API_FULL_TOKENID}"
    token_json="$(pvesh create "/access/users/${API_USER}/token/${API_TOKEN_NAME}" \
        --privsep 0 \
        --comment "NethServer 8 Module Automation Token" \
        --output-format json)"
    token_secret="$(printf '%s' "${token_json}" | jq -r '.value // empty')"

    if [[ -z "${token_secret}" ]]; then
        log "ERROR: Failed to extract secret value when creating ${API_FULL_TOKENID}"
        exit 1
    fi

    mkdir -p "$(dirname "${TOKEN_FILE}")"
    umask 0077
    printf '%s=%s\n' "${API_FULL_TOKENID}" "${token_secret}" > "${TOKEN_FILE}"
    chmod 0600 "${TOKEN_FILE}"
    chown root:root "${TOKEN_FILE}"
    umask 0022
    log "Wrote API token credentials to ${TOKEN_FILE} (mode 0600)"
fi

pveum acl modify / -token "${API_FULL_TOKENID}" -role Administrator 2>/dev/null || true

# 4. Ensure default `local-qcow2` directory storage (/var/lib/vz) supporting qcow2 snapshots
mkdir -p \
    "${DEFAULT_STORAGE_PATH}/images" \
    "${DEFAULT_STORAGE_PATH}/template/iso" \
    "${DEFAULT_STORAGE_PATH}/template/cache" \
    "${DEFAULT_STORAGE_PATH}/dump"

if ! pvesh get "/storage/${DEFAULT_STORAGE_ID}" --output-format json >/dev/null 2>&1; then
    log "Creating default directory storage '${DEFAULT_STORAGE_ID}' (${DEFAULT_STORAGE_PATH}) with content ${DEFAULT_STORAGE_CONTENT}"
    pvesh create /storage \
        --storage "${DEFAULT_STORAGE_ID}" \
        --type dir \
        --path "${DEFAULT_STORAGE_PATH}" \
        --content "${DEFAULT_STORAGE_CONTENT}" \
        --shared 0
else
    pvesh set "/storage/${DEFAULT_STORAGE_ID}" \
        --content "${DEFAULT_STORAGE_CONTENT}" >/dev/null 2>&1 || true
    log "Verified default directory storage '${DEFAULT_STORAGE_ID}'."
fi

log "API token and storage bootstrap completed."
