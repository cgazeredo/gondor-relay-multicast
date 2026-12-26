FROM python:3.15-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS build

# Collect only what the relay needs: Python, its standard library and libc.
# The final image has no shell, no package manager and no other programs.
RUN set -eu; \
    lib=$(python3 -c 'import sysconfig; print(sysconfig.get_path("stdlib"))'); \
    mkdir -p "/out$lib" /out/usr/local/bin /out/lib; \
    cp -a "$lib/." "/out$lib/"; \
    cp -L /usr/local/bin/python3 /out/usr/local/bin/; \
    cp -a /usr/local/lib/libpython3*.so* /out/usr/local/lib/; \
    cp -a /lib/ld-musl-*.so.1 /out/lib/; \
    cd "/out$lib"; \
    rm -rf ensurepip idlelib pydoc_data site-packages sqlite3 test tkinter turtledemo config-*; \
    for module in lib-dynload/*.so; do \
        # drop the modules that need other libraries (SQLite, OpenSSL and so on)
        if ldd "$module" 2>/dev/null | grep -q '=> /usr/lib/'; then rm "$module"; fi; \
    done

FROM scratch

LABEL org.opencontainers.image.source="https://github.com/cgazeredo/gondor-relay-multicast" \
      org.opencontainers.image.description="mDNS and SSDP relay across VLANs, without root" \
      org.opencontainers.image.licenses="GPL-3.0-only"

COPY --from=build /out /
COPY gondor_relay_multicast.py LICENSE /

# Plain UDP on high ports: no root and no capabilities needed.
USER 65534:65534

ENTRYPOINT ["/usr/local/bin/python3", "-I", "-B", "-u", "/gondor_relay_multicast.py"]
