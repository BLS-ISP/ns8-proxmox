#!/usr/bin/env bash
# build-images.sh
# Builds both the Proxmox VE 9 runtime container image (`proxmox-ve`) and the
# root NethServer 8 module image (`proxmox`).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

REPOBASE="${REPOBASE:-ghcr.io/${GITHUB_REPOSITORY_OWNER:-bls-isp}}"
REPOBASE="$(printf '%s' "${REPOBASE}" | tr '[:upper:]' '[:lower:]')"
IMAGETAG="${IMAGETAG:-latest}"
PVE_IMAGE_NAME="${PVE_IMAGE_NAME:-proxmox-ve}"
MODULE_IMAGE_NAME="${MODULE_IMAGE_NAME:-proxmox}"
PUBLISH_IMAGES="${PUBLISH_IMAGES:-0}"
TAG_LATEST="${TAG_LATEST:-0}"
FORCE_UI_BUILD="${FORCE_UI_BUILD:-0}"

PVE_RUNTIME_IMAGE="${REPOBASE}/${PVE_IMAGE_NAME}:${IMAGETAG}"
MODULE_IMAGE="${REPOBASE}/${MODULE_IMAGE_NAME}:${IMAGETAG}"

if [[ -n "${CONTAINER_ENGINE:-}" ]]; then
    if ! command -v "${CONTAINER_ENGINE}" >/dev/null 2>&1; then
        echo "ERROR: Requested CONTAINER_ENGINE '${CONTAINER_ENGINE}' not found in PATH." >&2
        exit 1
    fi
elif command -v podman >/dev/null 2>&1; then
    CONTAINER_ENGINE="podman"
elif command -v docker >/dev/null 2>&1; then
    CONTAINER_ENGINE="docker"
else
    echo "ERROR: Neither podman nor docker was found in PATH." >&2
    exit 1
fi

echo "==> Using container engine: ${CONTAINER_ENGINE}"

# 1. Ensure Cockpit UI bundle (ui/dist) is built before packaging the NS8 module image
if [[ "${FORCE_UI_BUILD}" == "1" || ! -f "ui/dist/index.html" ]]; then
    echo "==> Building NS8 Cockpit UI (ui/dist)..."
    if command -v npm >/dev/null 2>&1; then
        (cd ui && npm ci && npm run build)
    else
        "${CONTAINER_ENGINE}" run --rm \
            -v "${SCRIPT_DIR}/ui:/ui:Z" \
            -w /ui \
            docker.io/library/node:20-alpine \
            sh -ec "npm ci && npm run build"
    fi
fi

# 2. Build the Proxmox VE 9 userspace runtime container image (pve-container/)
echo "==> Building Proxmox VE runtime container image: ${PVE_RUNTIME_IMAGE}"
"${CONTAINER_ENGINE}" build \
    --force-rm \
    -f pve-container/Containerfile \
    -t "${PVE_RUNTIME_IMAGE}" \
    pve-container

# 3. Build the root NS8 module image (FROM scratch with /imageroot and /ui)
echo "==> Building NethServer 8 module image: ${MODULE_IMAGE}"
"${CONTAINER_ENGINE}" build \
    --force-rm \
    -f Containerfile \
    --label "org.nethserver.images=${PVE_RUNTIME_IMAGE}" \
    -t "${MODULE_IMAGE}" \
    .

images=("${PVE_RUNTIME_IMAGE}" "${MODULE_IMAGE}")

if [[ "${TAG_LATEST}" == "1" && "${IMAGETAG}" != "latest" ]]; then
    PVE_LATEST="${REPOBASE}/${PVE_IMAGE_NAME}:latest"
    MODULE_LATEST="${REPOBASE}/${MODULE_IMAGE_NAME}:latest"

    echo "==> Tagging latest Proxmox VE runtime image: ${PVE_LATEST}"
    "${CONTAINER_ENGINE}" tag "${PVE_RUNTIME_IMAGE}" "${PVE_LATEST}"

    echo "==> Building latest NethServer 8 module image: ${MODULE_LATEST}"
    "${CONTAINER_ENGINE}" build \
        --force-rm \
        -f Containerfile \
        --label "org.nethserver.images=${PVE_LATEST}" \
        -t "${MODULE_LATEST}" \
        .

    images+=("${PVE_LATEST}" "${MODULE_LATEST}")
fi

# 4. Optionally publish images to registry
if [[ "${PUBLISH_IMAGES}" == "1" ]]; then
    for img in "${images[@]}"; do
        echo "==> Pushing ${img}..."
        "${CONTAINER_ENGINE}" push "${img}"
    done
fi

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf 'images=%s,%s\n' "${PVE_RUNTIME_IMAGE}" "${MODULE_IMAGE}" >> "${GITHUB_OUTPUT}"
    printf 'pve_image=%s\n' "${PVE_RUNTIME_IMAGE}" >> "${GITHUB_OUTPUT}"
    printf 'module_image=%s\n' "${MODULE_IMAGE}" >> "${GITHUB_OUTPUT}"
fi

echo "==> Successfully built images:"
for img in "${images[@]}"; do
    echo "    - ${img}"
done
