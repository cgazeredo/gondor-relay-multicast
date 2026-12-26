FROM python:3.15-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b

LABEL org.opencontainers.image.source="https://github.com/cgazeredo/gondor-relay-multicast" \
      org.opencontainers.image.description="mDNS and SSDP relay across VLANs, without root" \
      org.opencontainers.image.licenses="GPL-3.0-only"

COPY gondor_relay_multicast.py /

# Plain UDP on high ports: no root and no capabilities needed.
USER 65534:65534

ENTRYPOINT ["python3", "-I", "-B", "-u", "/gondor_relay_multicast.py"]
