"""Fake peers for tests/lab/run.sh: a TV that answers discovery, and a phone that searches."""

import socket
import struct
import sys
import threading
import time

MDNS, SSDP = ('224.0.0.251', 5353), ('239.255.255.250', 1900)
NAME = b'\x0b_googlecast\x04_tcp\x05local\x00'
SEARCH = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: ssdp:all\r\n\r\n'


def question(qclass, ident=0):
    return struct.pack('!6H', ident, 0, 1, 0, 0, 0) + NAME + struct.pack('!HH', 12, qclass)


def join(group, address):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('', group[1]))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group[0]) + socket.inet_aton(address))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
    s.settimeout(2.5)
    return s


def tv(address):
    record = b'\x02tv\xc0\x0c'
    reply = struct.pack('!6H', 0, 0x8400, 0, 1, 0, 0) + NAME + struct.pack('!HHIH', 12, 1, 120, len(record)) + record

    def mdns():
        s = join(MDNS, address)
        s.settimeout(None)
        while True:
            data, source = s.recvfrom(9000)
            if data[2] & 0x80 == 0:
                # like a real device: a direct answer when the "unicast" bit is set
                s.sendto(reply, source if data[-2] & 0x80 or source[1] != 5353 else MDNS)

    threading.Thread(target=mdns, daemon=True).start()
    s = join(SSDP, address)
    s.settimeout(None)
    while True:
        data, source = s.recvfrom(9000)
        if data.startswith(b'M-SEARCH'):
            for host in (address, '10.99.1.1'):      # the second one is a lie and must not pass
                s.sendto(b'HTTP/1.1 200 OK\r\nLOCATION: http://%s:7678/\r\n\r\n' % host.encode(), source)


def collect(s):
    got, end = [], time.time() + 2.5
    while time.time() < end:
        try:
            got.append(s.recvfrom(9000))
        except socket.timeout:
            break
    return got


def phone(address, expected):
    failures = 0

    def check(what, answers, wanted):
        nonlocal failures
        ok = len(answers) == wanted
        failures += not ok
        print('%s %s: %d answer(s), expected %d %s' % ('ok    ' if ok else 'FAILED', what, len(answers), wanted,
                                                      sorted({a[0] for _, a in answers})))

    s = join(MDNS, address)
    for name, qclass in (('mDNS', 1), ('mDNS, unicast bit', 0x8001)):
        s.sendto(question(qclass), MDNS)
        check(name, [p for p in collect(s) if p[0][2] & 0x80], expected)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
    s.settimeout(2.5)
    s.sendto(question(1, 0x1234), MDNS)
    check('mDNS, other port', [p for p in collect(s) if p[0][:2] == b'\x12\x34'], expected)
    s.sendto(SEARCH, SSDP)
    answers = collect(s)
    check('SSDP', answers, expected)
    if any(b'10.99.1.1' in data for data, _ in answers):
        failures += 1
        print('FAILED the false address got through')
    return failures


if __name__ == '__main__':
    if sys.argv[1] == 'tv':
        tv(sys.argv[2])
    sys.exit(phone(sys.argv[2], int(sys.argv[3])))
