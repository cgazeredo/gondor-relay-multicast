<p align="center"><img src="docs/banner.svg" alt="gondor-relay-multicast" width="100%"></p>

<p align="center">
  <a href="https://github.com/cgazeredo/gondor-relay-multicast/actions/workflows/ci.yml"><img src="https://github.com/cgazeredo/gondor-relay-multicast/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue" alt="License: GPL-3.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/dependencies-none-brightgreen" alt="No dependencies">
</p>

You moved your TVs and Chromecasts to their own VLAN, and now your phone cannot find them. This relay fixes that: it carries **mDNS** and **SSDP** discovery between networks, in one direction only, without root.

Like the beacons of Gondor, it only passes the signal along. Once a device is found, the client connects to it directly.

Based on [multicast-relay](https://github.com/alsmith/multicast-relay) by Al Smith and contributors.

## How it works

```mermaid
flowchart LR
    P["Client networks<br/>phones, computers"] -- "who is there?" --> R(("gondor-relay"))
    R -- "who is there?" --> T["Device networks<br/>TVs, speakers"]
    T -- "I am" --> R
    R -- "I am" --> P
    P == "music, video, control<br/>(through your firewall)" ==> T
```

You name the **client** networks and the **device** networks. Only this crosses between them:

| Protocol | From clients to devices | From devices to clients |
|---|---|---|
| mDNS (`224.0.0.251:5353`) | queries | answers and announcements |
| SSDP (`239.255.255.250:1900`) | `M-SEARCH` | answers (to whoever asked) and `NOTIFY` |

Client networks never see each other through the relay, and devices cannot search the client networks.

## Quick start

### Docker

The container needs one address on each network. [examples/docker-compose.yaml](examples/docker-compose.yaml) does that with macvlan. Copy it, set your own interfaces and addresses, then:

```sh
docker compose up -d
```

The image is `ghcr.io/cgazeredo/gondor-relay-multicast`, for amd64 and arm64. To build it yourself, run `docker build -t gondor-relay-multicast .` in this repository.

### Without Docker

You need Linux 5.7 or newer and Python 3.11 or newer, on a machine with an address on each network:

```sh
python3 gondor_relay_multicast.py --clients 192.168.10.0/24 192.168.20.0/24 --devices 192.168.30.0/24
```

Run it under something that starts it again when it exits, such as a systemd service with `Restart=always`. The relay exits on purpose when one of its interfaces is removed or changes.

### Firewall

The relay does not open your firewall. Allow the client networks to connect to the device network. The device network does not need access to the clients for discovery to work.

## Options

| Option | Meaning |
|---|---|
| `--clients NETWORK ...` | networks that look for devices (required) |
| `--devices NETWORK ...` | networks where the devices are (required) |
| `--no-mdns` | do not relay mDNS |
| `--no-ssdp` | do not relay SSDP |
| `--verbose` | log every relayed packet |
| `--version` | show the version |

A network can be given as `A.B.C.D/M`, as the relay's own address on it, or as an interface name.

## Security

- **No privileges.** Plain UDP sockets. The Docker image runs as `nobody` and has no shell or other programs. The example also drops all capabilities and uses a read-only disk.
- **One way.** Queries go to the devices and answers come back. Nothing else is relayed.
- **Untrusted input.** The sender must be on the local network, queries must be well formed, and each socket has a rate limit.
- **No pointing elsewhere.** An SSDP answer whose `LOCATION` is not the device's own address is dropped.

## Troubleshooting

Run with `--verbose` to see each query and answer.

- **mDNS works but SSDP does not:** a switch or access point may be doing IGMP snooping without a querier, so SSDP never reaches the relay.
- **The device shows up but does not play:** the relay did its part. Check the firewall between the two networks.
- **One app does not list the device:** try another app. Netflix, for example, [does not support casting](https://help.netflix.com/en/node/58351) to every device.
- **A TV does not show up in the YouTube app, but its answer appears in `--verbose`:** the TV may be refusing requests from other subnets. A Samsung AU7700 does this: it answers HTTP 401. A source NAT (masquerade) rule on the firewall fixed it, for traffic to the TV on TCP 7678, 8001, 8002, 8080 and 9197. Other models may differ; see [issue 6](https://github.com/cgazeredo/gondor-relay-multicast/issues/6).

## Limits

- IPv4 only.
- No filter by mDNS service type yet: every mDNS answer from the device networks reaches every client network.
- Answers come from the relay's address, with the device's own address inside. A client that uses the sender's address instead may list the device and then fail to connect. This may affect AirPlay pairing.
- Some devices refuse connections from other networks, even when your firewall allows them. The relay cannot change that.

Found a device or app that works, or one that does not? A [device report](https://github.com/cgazeredo/gondor-relay-multicast/issues/new?template=device_report.yml) helps others.

## Differences from multicast-relay

- Plain UDP sockets instead of raw sockets. Packets leave with the relay's own address, so devices that ignore queries from other networks still answer.
- A one-way policy instead of repeating everything everywhere.
- Every SSDP search gets its own answers. The original remembers only the most recent one.
- No dependencies outside the Python standard library.
- **Removed:** remote relay, Sonos broadcast, custom relay addresses, interface filters, masquerading, the Kubernetes check and daemon mode. If you need those, use the original.

See the [changelog](CHANGELOG.md) for the full list.

## Contributing

Bug reports, device reports and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains the setup, the tests and what fits the project. Please report security problems in private, as described in [SECURITY.md](SECURITY.md).

## Credits and license

This is a derivative work of **[multicast-relay](https://github.com/alsmith/multicast-relay) by Al Smith and contributors**, whose full commit history is kept in this repository. Thank you.

Licensed under the GNU General Public License version 3, like the original. See [LICENSE](LICENSE).
