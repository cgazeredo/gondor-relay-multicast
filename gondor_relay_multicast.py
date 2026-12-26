#!/usr/bin/env python3
"""gondor-relay-multicast: one-way mDNS and SSDP discovery relay between networks.

Based on multicast-relay, Copyright (C) 2018-2023 Al Smith and contributors,
https://github.com/alsmith/multicast-relay
Modified in 2026: rewritten around unprivileged UDP sockets, with a one-way
client/device policy. See README.md for the list of changes.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, version 3. It comes with ABSOLUTELY NO WARRANTY. See LICENSE.
"""

import argparse
import errno
import fcntl
import ipaddress
import logging
import re
import selectors
import signal
import socket
import struct
import sys
import time
import urllib.parse

VERSION = '1.0.2'

MDNS = ('224.0.0.251', 5353)
SSDP = ('239.255.255.250', 1900)
MAX_PACKET = 9000

SSDP_WAIT = 8.0         # seconds to wait for answers to a search
LEGACY_WAIT = 3.0       # seconds to answer mDNS clients that do not use port 5353
MAX_SESSIONS = 128      # SSDP searches (and legacy mDNS clients) tracked at once, per client network
RATE, BURST = 200, 400  # packets per second accepted from each socket
CHECK_INTERVAL = 30.0   # seconds between checks that our interfaces are still there

# Linux constants missing from the socket module
SIOCGIFADDR, SIOCGIFNETMASK = 0x8915, 0x891B
IP_MULTICAST_ALL = 49

log = logging.getLogger('gondor-relay')


class Interface:
    """A local interface with its primary IPv4 address."""

    def __init__(self, name, address, network, index=0):
        self.name = name
        self.index = index      # changes when an interface is removed and created again
        self.address = address
        self.network = ipaddress.ip_network(network, strict=False)

    def __str__(self):
        return '%s (%s)' % (self.name, self.address)

    def has_neighbour(self, address):
        """True for an address on this network that is not our own."""
        return address != self.address and ipaddress.ip_address(address) in self.network


def local_interfaces():
    """List the interfaces that have an IPv4 address, using only the kernel."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for index, name in socket.if_nameindex():
            request = struct.pack('256s', name.encode())
            try:
                address = socket.inet_ntoa(fcntl.ioctl(s, SIOCGIFADDR, request)[20:24])
                netmask = socket.inet_ntoa(fcntl.ioctl(s, SIOCGIFNETMASK, request)[20:24])
            except OSError:
                continue
            found.append(Interface(name, address, '%s/%s' % (address, netmask), index))
    return found


def find_interface(wanted, interfaces):
    """Find an interface by name, by address or by network (A.B.C.D/M)."""
    for interface in interfaces:
        if wanted in (interface.name, interface.address):
            return interface
    if '/' in wanted:
        network = ipaddress.ip_network(wanted)
        for interface in interfaces:
            if ipaddress.ip_address(interface.address) in network:
                return interface
    raise ValueError('no local interface matches %s' % wanted)


# --- Packet checks. Everything received is untrusted input. ---

def mdns_kind(data):
    """Return 'query', 'response' or None for anything that is not plain mDNS."""
    if len(data) < 12:
        return None
    flags = struct.unpack_from('!H', data, 2)[0]
    if flags & 0x7800:      # opcode must be zero
        return None
    return 'response' if flags & 0x8000 else 'query'


def mdns_ask_multicast(data):
    """Clear the "unicast response" bit of every question.

    The answer has to be multicast for the relay to see it. Returns None if the
    question section is malformed.
    """
    packet = bytearray(data)
    pos = 12
    for _ in range(struct.unpack_from('!H', data, 4)[0]):
        while True:
            if pos >= len(packet):
                return None
            length = packet[pos]
            if length & 0xC0 == 0xC0:       # compression pointer ends the name
                pos += 2
                break
            if length & 0xC0:
                return None
            pos += 1 + length
            if length == 0:
                break
        if pos + 4 > len(packet):
            return None
        packet[pos + 2] &= 0x7F
        pos += 4
    return bytes(packet)


def ssdp_kind(data):
    """Return 'search', 'notify', 'answer' or None."""
    if data.startswith(b'M-SEARCH * HTTP/1.'):
        return 'search'
    if data.startswith(b'NOTIFY * HTTP/1.'):
        return 'notify'
    if re.match(rb'HTTP/1\.[01] 200\b', data):
        return 'answer'
    return None


def ssdp_location_ok(data, sender):
    """A device may only announce itself.

    Without this check, a device could point the clients at any other host.
    """
    for value in re.findall(rb'(?im)^(?:location|al)[ \t]*:[ \t]*([^\r\n]*)', data):
        for url in re.findall(r'[a-z]+://[^\s<>]+', value.decode('latin-1'), re.I) or ['']:
            try:
                if urllib.parse.urlsplit(url).hostname != sender:
                    return False
            except ValueError:
                return False
    return True


class RateLimit:
    """Token bucket: a broken or hostile device must not flood the others."""

    def __init__(self, rate=RATE, burst=BURST):
        self.rate, self.burst = rate, burst
        self.tokens, self.last = float(burst), None

    def allow(self, now):
        if self.last is not None:
            self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


# --- Sockets. All of them are plain UDP on high ports: no root, no capabilities. ---

def udp_socket(interface):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setblocking(False)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.name.encode())
    return s


def listener(interface, group):
    """Receive one multicast group on one interface."""
    s = udp_socket(interface)
    s.setsockopt(socket.IPPROTO_IP, IP_MULTICAST_ALL, 0)
    s.bind(group)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                 socket.inet_aton(group[0]) + socket.inet_aton(interface.address))
    return s


def sender(interface, port, ttl):
    """Send from our own address on one interface."""
    s = udp_socket(interface)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(interface.address))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, ttl)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
    s.bind((interface.address, port))
    return s


class Relay:
    """Clients ask, devices answer. Nothing else crosses the networks."""

    def __init__(self, clients, devices, mdns=True, ssdp=True):
        self.clients, self.devices = clients, devices
        self.selector = selectors.DefaultSelector()
        self.mdns_out, self.ssdp_out = {}, {}
        self.legacy = {}        # (client, port) -> (expiry, interface, query id)
        self.searches = {}      # (client, port) -> (expiry, interface, [sockets])
        self.running = True

        for interface in clients + devices:
            is_client = interface in clients
            if mdns:
                self.mdns_out[interface] = sender(interface, MDNS[1], 255)
                self.listen(listener(interface, MDNS), interface,
                            self.mdns_from_client if is_client else self.mdns_from_device)
            if ssdp:
                if is_client:
                    self.ssdp_out[interface] = sender(interface, 0, 2)
                self.listen(listener(interface, SSDP), interface,
                            self.ssdp_from_client if is_client else self.ssdp_from_device)

    def listen(self, s, interface, handler):
        self.selector.register(s, selectors.EVENT_READ, (interface, handler, RateLimit()))

    def send(self, s, data, destination, what):
        try:
            s.sendto(data, destination)
            log.debug('%s, %d bytes to %s:%d', what, len(data), *destination)
        except OSError as e:
            # A missing interface does not come back by itself: let the
            # container restart. Anything else only loses this packet.
            if e.errno in (errno.ENODEV, errno.ENXIO, errno.EADDRNOTAVAIL):
                raise
            log.warning('%s: cannot send to %s:%d: %s', what, *destination, e)

    @staticmethod
    def full(sessions, interface):
        """Each client network has its own limit, so one cannot starve the others."""
        return sum(entry[1] is interface for entry in sessions.values()) >= MAX_SESSIONS

    # mDNS

    def mdns_from_client(self, data, source, interface, now):
        if mdns_kind(data) != 'query':
            return
        query = mdns_ask_multicast(data)
        if query is None:
            log.info('mDNS: malformed query from %s dropped', source[0])
            return
        if source[1] != MDNS[1]:
            if source not in self.legacy and self.full(self.legacy, interface):
                log.warning('mDNS: too many clients, query from %s dropped', source[0])
                return
            self.legacy[source] = (now + LEGACY_WAIT, interface, data[:2])
        for device in self.devices:
            self.send(self.mdns_out[device], query, MDNS, 'mDNS query from %s' % source[0])

    def mdns_from_device(self, data, source, interface, now):
        if source[1] != MDNS[1] or mdns_kind(data) != 'response':
            return
        what = 'mDNS answer from %s' % source[0]
        for client in self.clients:
            self.send(self.mdns_out[client], data, MDNS, what)
        for destination, (_, client, query_id) in list(self.legacy.items()):
            self.send(self.mdns_out[client], query_id + data[2:], destination, what)

    # SSDP

    def ssdp_from_client(self, data, source, interface, now):
        if ssdp_kind(data) != 'search':
            return
        if source not in self.searches:
            if self.full(self.searches, interface):
                log.warning('SSDP: too many searches, the one from %s was dropped', source[0])
                return
            sockets = []
            try:
                for device in self.devices:
                    sockets.append(sender(device, 0, 2))
            except OSError as e:
                for s in sockets:
                    s.close()
                if e.errno not in (errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ENOMEM):
                    raise
                log.warning('SSDP: search from %s dropped: %s', source[0], e)
                return
            for s, device in zip(sockets, self.devices, strict=True):
                self.listen(s, device, self.ssdp_answer_to(source, interface))
        else:
            sockets = self.searches[source][2]
        self.searches[source] = (now + SSDP_WAIT, interface, sockets)
        for s in sockets:
            self.send(s, data, SSDP, 'SSDP search from %s' % source[0])

    def ssdp_answer_to(self, client, client_interface):
        def handler(data, source, interface, now):
            if ssdp_kind(data) == 'answer' and self.location_ok(data, source):
                self.send(self.ssdp_out[client_interface], data, client,
                          'SSDP answer from %s' % source[0])
        return handler

    def ssdp_from_device(self, data, source, interface, now):
        if ssdp_kind(data) == 'notify' and self.location_ok(data, source):
            for client in self.clients:
                self.send(self.ssdp_out[client], data, SSDP, 'SSDP notify from %s' % source[0])

    @staticmethod
    def location_ok(data, source):
        if ssdp_location_ok(data, source[0]):
            return True
        log.warning('SSDP: %s announced an address that is not its own, dropped', source[0])
        return False

    # Loop

    def expire(self, now):
        for client in [c for c, entry in self.legacy.items() if entry[0] <= now]:
            del self.legacy[client]
        for client in [c for c, entry in self.searches.items() if entry[0] <= now]:
            for s in self.searches.pop(client)[2]:
                self.selector.unregister(s)
                s.close()

    def step(self, timeout=1.0):
        events = self.selector.select(timeout)
        now = time.monotonic()
        for key, _ in events:
            interface, handler, limit = key.data
            try:
                data, source = key.fileobj.recvfrom(MAX_PACKET + 1)
            except BlockingIOError:
                continue
            if len(data) > MAX_PACKET or not source[1] or not interface.has_neighbour(source[0]):
                continue
            if not limit.allow(now):
                log.debug('%s: too many packets, dropped', interface)
                continue
            handler(data, source, interface, now)
        self.expire(now)

    def check_interfaces(self):
        """Stop if an interface went away, even if it came back.

        Our sockets stay tied to the old one and would never hear anything again,
        without any error. Whoever started the relay has to start it again.
        """
        try:
            present = {(i.index, i.name, i.address) for i in local_interfaces()}
        except OSError as e:
            log.warning('cannot check the interfaces: %s', e)
            return
        for i in self.clients + self.devices:
            if (i.index, i.name, i.address) not in present:
                raise OSError(errno.ENODEV, 'interface %s was removed or changed' % i)

    def run(self):
        next_check = time.monotonic() + CHECK_INTERVAL
        while self.running:
            self.step()
            if time.monotonic() >= next_check:
                self.check_interfaces()
                next_check = time.monotonic() + CHECK_INTERVAL

    def stop(self, *_):
        self.running = False


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog='gondor-relay-multicast',
        description='Let clients on one network discover devices on another (mDNS and SSDP).',
        epilog='A network can be given as A.B.C.D/M, as our own address on it or as an interface name.')
    parser.add_argument('--clients', nargs='+', required=True, metavar='NETWORK',
                        help='networks that look for devices (phones, computers)')
    parser.add_argument('--devices', nargs='+', required=True, metavar='NETWORK',
                        help='networks where the devices are (TVs, speakers)')
    parser.add_argument('--no-mdns', action='store_true', help='do not relay mDNS')
    parser.add_argument('--no-ssdp', action='store_true', help='do not relay SSDP')
    parser.add_argument('--verbose', action='store_true', help='log every relayed packet')
    parser.add_argument('--version', action='version', version=VERSION)
    args = parser.parse_args(argv)
    if args.no_mdns and args.no_ssdp:
        parser.error('--no-mdns and --no-ssdp together leave nothing to relay')
    return args


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(stream=sys.stdout, format='%(asctime)s %(levelname)s %(message)s',
                        level=logging.DEBUG if args.verbose else logging.INFO)
    try:
        interfaces = local_interfaces()
        clients = [find_interface(w, interfaces) for w in args.clients]
        devices = [find_interface(w, interfaces) for w in args.devices]
        names = [i.name for i in clients + devices]
        if len(set(names)) != len(names):
            raise ValueError('each interface can be used only once, as a client or as a device network')
        relay = Relay(clients, devices, not args.no_mdns, not args.no_ssdp)
    except (OSError, ValueError) as e:
        log.error('cannot start: %s', e)
        return 1
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, relay.stop)
    log.info('version %s, clients on %s, devices on %s', VERSION,
             ', '.join(map(str, clients)), ', '.join(map(str, devices)))
    try:
        relay.run()
    except OSError as e:
        log.error('stopping: %s', e)
        return 1
    log.info('stopped')
    return 0


if __name__ == '__main__':
    sys.exit(main())
