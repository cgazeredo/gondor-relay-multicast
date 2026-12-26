# Security Policy

## Reporting a vulnerability

Send it through the [private report form](https://github.com/cgazeredo/gondor-relay-multicast/security/advisories/new), not through a public issue. Only the maintainer can read it.

The most helpful reports have the version, the packet or the steps that cause the problem, and what an attacker gains. This is a personal project maintained in spare time, so answers may take a few days. The fix will credit you, unless you ask otherwise.

## Scope

In scope:

- a packet that crashes the relay, or makes it use too much memory or CPU;
- a way to make it relay something other than mDNS and SSDP discovery in the documented direction;
- a way for one client network to see another through the relay;
- a way to get past the check on the address in SSDP answers.

Out of scope: your firewall rules, and weaknesses of mDNS and SSDP themselves. Neither protocol has authentication, so any device on a device network can announce itself under any name.

## Supported versions

Only the latest release receives fixes.
