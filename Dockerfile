FROM python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

LABEL org.opencontainers.image.source="https://github.com/cgazeredo/gondor-relay-multicast" \
      org.opencontainers.image.description="mDNS and SSDP relay across VLANs, without root" \
      org.opencontainers.image.licenses="GPL-3.0-only"

COPY gondor_relay_multicast.py /

# Plain UDP on high ports: no root and no capabilities needed.
USER 65534:65534

ENTRYPOINT ["python3", "-I", "-B", "-u", "/gondor_relay_multicast.py"]
