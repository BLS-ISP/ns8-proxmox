# NethServer 8 Module Image for ns8-proxmox
# Multi-stage build stripping CRLF line endings and enforcing executable permissions

FROM docker.io/library/alpine:3.20 AS builder

COPY imageroot /imageroot
COPY ui/dist /ui

RUN find /imageroot -name "__pycache__" -type d -exec rm -rf {} + && \
    find /imageroot -name "*.pyc" -delete && \
    find /imageroot -type f -exec sed -i 's/\r$//' {} + && \
    chmod +x /imageroot/actions/*/[0-9]* /imageroot/update-module.d/* /imageroot/bin/*

FROM scratch

COPY --from=builder /imageroot /imageroot
COPY --from=builder /ui /ui

LABEL org.opencontainers.image.source="https://github.com/BLS-ISP/ns8-proxmox" \
      org.opencontainers.image.title="NethServer 8 Proxmox VE 9 Module" \
      org.opencontainers.image.description="1-click privileged Proxmox VE 9 virtualization module for NethServer 8" \
      org.opencontainers.image.vendor="BLS-ISP" \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.nethserver.name="proxmox" \
      org.nethserver.description="1-click privileged Proxmox VE 9 virtualization module for NethServer 8" \
      org.nethserver.min-core="3.0.0" \
      org.nethserver.rootfull="1" \
      org.nethserver.max-per-node="1" \
      org.nethserver.tcp-ports-demand="1" \
      org.nethserver.authorizations="traefik@node:routeadm node:fwadm cluster:accountconsumer" \
      org.nethserver.images="ghcr.io/bls-isp/proxmox-ve:latest"

ENTRYPOINT ["/"]
