# Changelog

Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

## 1.0.2 (2026-12-25)

### Fixed

- The relay went deaf, without any error, when a network interface was removed and created again. It now checks its interfaces every 30 seconds and exits, so that Docker or systemd starts it again.
- Running out of file descriptors stopped the relay. Now only the new search is dropped, with a warning.

### Added

- A test that feeds thousands of corrupt packets to the relay.

## 1.0.1 (2026-12-25)

### Fixed

- The limit on simultaneous searches is now per client network. Before, one network could use every slot and stop the others from finding devices.

### Changed

- The Docker image uses Python 3.15 and has only Python and the relay: no shell, no package manager, half the size.

## 1.0.0 (2026-12-25)

First version, not published, based on [multicast-relay](https://github.com/alsmith/multicast-relay) at commit `461d1c9`.

### Changed

- Rewritten around plain UDP sockets: no root and no capabilities.
- One-way policy: clients ask, devices answer.
- Every SSDP search gets its own answers.
- The mDNS "unicast response" bit is cleared, and clients that do not use port 5353 get a direct answer.

### Added

- Checks on received packets, a rate limit per socket, and rejection of SSDP answers that point to another host.
- Unit tests, an end-to-end test on isolated Docker networks, and a Docker image that runs as `nobody`.

### Removed

- The `netifaces` dependency.
- Remote relay and its encryption, Sonos broadcast, custom `--relay` addresses, interface filters, masquerading, the Kubernetes check and daemon mode.
- The OpenWrt and ZeroShell instructions.
