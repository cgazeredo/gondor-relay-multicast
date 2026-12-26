"""Unit tests. Run with: python3 -m unittest discover -s tests -v (Linux only, no root needed)."""

import errno
import os
import random
import struct
import unittest

import gondor_relay_multicast as relay

CLIENT = relay.Interface('home', '192.168.10.9', '192.168.10.9/24')
GUEST = relay.Interface('guest', '192.168.20.9', '192.168.20.9/24')
DEVICE = relay.Interface('media', '192.168.30.9', '192.168.30.9/24')

SEARCH = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nST: ssdp:all\r\n\r\n'


def answer(location, start=b'HTTP/1.1 200 OK'):
    return start + b'\r\nLOCATION: ' + location + b'\r\nST: ssdp:all\r\n\r\n'


def query(*classes, name=b'\x0b_googlecast\x04_tcp\x05local\x00', flags=0, ident=0):
    header = struct.pack('!6H', ident, flags, len(classes), 0, 0, 0)
    return header + b''.join(name + struct.pack('!HH', 12, c) for c in classes)


class FakeSelector:
    def __init__(self):
        self.registered = []

    def register(self, s, events, data):
        self.registered.append(s)

    def unregister(self, s):
        self.registered.remove(s)


class FakeSocket:
    def __init__(self, interface):
        self.interface, self.sent, self.closed = interface, [], False

    def sendto(self, data, destination):
        self.sent.append((data, destination))

    def close(self):
        self.closed = True


class PacketTest(unittest.TestCase):
    def test_mdns_kind(self):
        self.assertEqual(relay.mdns_kind(query(1)), 'query')
        self.assertEqual(relay.mdns_kind(query(1, flags=0x8400)), 'response')
        self.assertIsNone(relay.mdns_kind(query(1, flags=0x2800)))
        self.assertIsNone(relay.mdns_kind(b'\x00' * 11))

    def test_unicast_bit_is_cleared_in_every_question(self):
        self.assertEqual(relay.mdns_ask_multicast(query(0x8001, 1, 0x8001)), query(1, 1, 1))

    def test_compressed_question(self):
        packet = query(1) + b'\xc0\x0c' + struct.pack('!HH', 12, 0x8001)
        packet = packet[:4] + struct.pack('!H', 2) + packet[6:]
        self.assertEqual(relay.mdns_ask_multicast(packet)[-2:], b'\x00\x01')

    def test_malformed_questions(self):
        good = query(0x8001)
        for size in range(12, len(good)):
            self.assertIsNone(relay.mdns_ask_multicast(good[:size]), size)
        self.assertIsNone(relay.mdns_ask_multicast(query(1, name=b'\x40abc\x00')))
        self.assertIsNone(relay.mdns_ask_multicast(good[:4] + b'\xff\xff' + good[6:]))

    def test_random_input_never_raises(self):
        for size in range(200):
            data = os.urandom(size)
            relay.ssdp_kind(data)
            relay.ssdp_location_ok(b'LOCATION: http://' + data, '192.168.30.10')
            if relay.mdns_kind(data):
                relay.mdns_ask_multicast(data)

    def test_ssdp_kind(self):
        self.assertEqual(relay.ssdp_kind(SEARCH), 'search')
        self.assertEqual(relay.ssdp_kind(b'NOTIFY * HTTP/1.1\r\n'), 'notify')
        self.assertEqual(relay.ssdp_kind(answer(b'')), 'answer')
        for data in (b'', b'GET / HTTP/1.1\r\n', b'HTTP/1.1 404 Not Found\r\n', b'xM-SEARCH * HTTP/1.1'):
            self.assertIsNone(relay.ssdp_kind(data))

    def test_device_can_only_announce_itself(self):
        ok = lambda location: relay.ssdp_location_ok(answer(location), '192.168.30.10')
        self.assertTrue(ok(b'http://192.168.30.10:7678/nservice/'))
        self.assertTrue(relay.ssdp_location_ok(b'NOTIFY * HTTP/1.1\r\nNTS: ssdp:byebye\r\n\r\n', '192.168.30.10'))
        for location in (b'http://192.168.10.20/', b'http://192.168.30.10@192.168.10.20/', b'http://192.168.30.100/',
                         b'http://tv.local/', b'', b'http://[bad/'):
            self.assertFalse(ok(location), location)
        self.assertFalse(relay.ssdp_location_ok(
            answer(b'http://192.168.30.10/\r\nlocation : http://192.168.10.20/'), '192.168.30.10'))

    def test_rate_limit(self):
        limit = relay.RateLimit(rate=10, burst=5)
        self.assertEqual(sum(limit.allow(100.0) for _ in range(50)), 5)
        self.assertFalse(limit.allow(100.05))
        self.assertTrue(limit.allow(100.2))


class InterfaceTest(unittest.TestCase):
    def test_find(self):
        everything = [CLIENT, GUEST, DEVICE]
        for wanted in ('media', '192.168.30.9', '192.168.30.0/24'):
            self.assertIs(relay.find_interface(wanted, everything), DEVICE)
        for wanted in ('eth9', '192.168.99.0/24', '192.168.30.10'):
            with self.assertRaises(ValueError):
                relay.find_interface(wanted, everything)

    def test_neighbours(self):
        self.assertTrue(DEVICE.has_neighbour('192.168.30.10'))
        self.assertFalse(DEVICE.has_neighbour('192.168.30.9'))
        self.assertFalse(DEVICE.has_neighbour('192.168.10.10'))


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.created = []

        def fake_sender(interface, port, ttl):
            self.created.append(FakeSocket(interface))
            return self.created[-1]

        originals = relay.sender, relay.listener, relay.selectors.DefaultSelector
        relay.sender = fake_sender
        relay.listener = lambda interface, group: FakeSocket(interface)
        relay.selectors.DefaultSelector = FakeSelector
        self.addCleanup(lambda: (setattr(relay, 'sender', originals[0]), setattr(relay, 'listener', originals[1]),
                                 setattr(relay.selectors, 'DefaultSelector', originals[2])))
        self.relay = relay.Relay([CLIENT, GUEST], [DEVICE])
        self.idle = len(self.relay.selector.registered)

    def sent(self):
        """Everything sent since the last call, as (interface name, data, destination)."""
        out = [(s.interface.name, *packet) for s in self.created for packet in s.sent]
        for s in self.created:
            s.sent = []
        return out

    def test_mdns_is_one_way(self):
        phone, tv = ('192.168.10.20', 5353), ('192.168.30.10', 5353)
        response = query(1, flags=0x8400)
        self.relay.mdns_from_client(query(0x8001), phone, CLIENT, 0)
        self.assertEqual(self.sent(), [('media', query(1), relay.MDNS)])
        self.relay.mdns_from_device(response, tv, DEVICE, 0)
        self.assertEqual(self.sent(), [('home', response, relay.MDNS), ('guest', response, relay.MDNS)])
        # clients are not announced and devices cannot search
        self.relay.mdns_from_client(response, phone, CLIENT, 0)
        self.relay.mdns_from_device(query(1), tv, DEVICE, 0)
        self.relay.mdns_from_device(response, ('192.168.30.10', 40000), DEVICE, 0)
        self.assertEqual(self.sent(), [])

    def test_legacy_mdns_client_gets_a_direct_answer(self):
        phone = ('192.168.10.20', 41000)
        response = query(1, flags=0x8400)
        self.relay.mdns_from_client(query(1, ident=0x1234), phone, CLIENT, 0)
        self.sent()
        self.relay.mdns_from_device(response, ('192.168.30.10', 5353), DEVICE, 1)
        self.assertIn(('home', b'\x12\x34' + response[2:], phone), self.sent())
        self.relay.expire(relay.LEGACY_WAIT)
        self.relay.mdns_from_device(response, ('192.168.30.10', 5353), DEVICE, 4)
        self.assertEqual(len(self.sent()), 2)

    def test_ssdp_answers_go_to_the_right_client(self):
        phones = [(('192.168.10.20', 5000), CLIENT), (('192.168.20.30', 5000), GUEST)]
        good = answer(b'http://192.168.30.11:7678/')
        for address, interface in phones:
            self.relay.ssdp_from_client(SEARCH, address, interface, 0)
        self.assertEqual(self.sent(), [('media', SEARCH, relay.SSDP)] * 2)
        for address, interface in phones:
            handler = self.relay.ssdp_answer_to(address, interface)
            handler(good, ('192.168.30.11', 1900), DEVICE, 1)
            self.assertEqual(self.sent(), [(interface.name, good, address)])
            handler(answer(b'http://192.168.10.20/'), ('192.168.30.11', 1900), DEVICE, 1)
            handler(SEARCH, ('192.168.30.11', 1900), DEVICE, 1)
            self.assertEqual(self.sent(), [])

    def test_ssdp_is_one_way(self):
        tv = ('192.168.30.11', 1900)
        notify = answer(b'http://192.168.30.11/', b'NOTIFY * HTTP/1.1')
        self.relay.ssdp_from_device(SEARCH, tv, DEVICE, 0)
        self.relay.ssdp_from_client(notify, ('192.168.10.20', 1900), CLIENT, 0)
        self.relay.ssdp_from_device(answer(b'http://192.168.10.20/', b'NOTIFY * HTTP/1.1'), tv, DEVICE, 0)
        self.assertEqual(self.sent(), [])
        self.relay.ssdp_from_device(notify, tv, DEVICE, 0)
        self.assertEqual([s[0] for s in self.sent()], ['home', 'guest'])

    def test_searches_are_reused_limited_and_closed(self):
        for _ in range(3):
            self.relay.ssdp_from_client(SEARCH, ('192.168.10.20', 5000), CLIENT, 0)
        self.assertEqual(len(self.relay.searches), 1)
        for port in range(6000, 6000 + relay.MAX_SESSIONS + 20):
            self.relay.ssdp_from_client(SEARCH, ('192.168.10.21', port), CLIENT, 0)
        self.assertEqual(len(self.relay.searches), relay.MAX_SESSIONS)
        self.relay.expire(relay.SSDP_WAIT)
        self.assertEqual(self.relay.searches, {})
        self.assertEqual(len(self.relay.selector.registered), self.idle)
        self.assertEqual(sum(s.closed for s in self.created), relay.MAX_SESSIONS)

    def test_one_network_cannot_starve_another(self):
        for port in range(6000, 6000 + relay.MAX_SESSIONS + 20):
            self.relay.ssdp_from_client(SEARCH, ('192.168.20.30', port), GUEST, 0)
            self.relay.mdns_from_client(query(1), ('192.168.20.30', port), GUEST, 0)
        phone = ('192.168.10.20', 5000)
        self.relay.ssdp_from_client(SEARCH, phone, CLIENT, 0)
        self.relay.mdns_from_client(query(1), phone, CLIENT, 0)
        self.assertIn(phone, self.relay.searches)
        self.assertIn(phone, self.relay.legacy)

    def test_no_sockets_left_drops_only_the_search(self):
        working = relay.sender
        phone = ('192.168.10.20', 5000)
        for error in (errno.EMFILE, errno.ENFILE):
            def failing(*_, error=error):
                raise OSError(error, 'no file descriptors')
            relay.sender = failing
            with self.assertLogs(relay.log, 'WARNING'):
                self.relay.ssdp_from_client(SEARCH, phone, CLIENT, 0)
            self.assertEqual(self.relay.searches, {})
        relay.sender = working
        self.relay.ssdp_from_client(SEARCH, phone, CLIENT, 0)
        self.assertIn(phone, self.relay.searches)

    def test_a_replaced_interface_stops_the_relay(self):
        original = relay.local_interfaces
        self.addCleanup(setattr, relay, 'local_interfaces', original)
        relay.local_interfaces = lambda: [CLIENT, GUEST, DEVICE]
        self.relay.check_interfaces()
        again = relay.Interface(CLIENT.name, CLIENT.address, CLIENT.network, index=7)
        for present in ([GUEST, DEVICE], [again, GUEST, DEVICE]):
            relay.local_interfaces = lambda present=present: present
            with self.assertRaises(OSError):
                self.relay.check_interfaces()

    def test_corrupt_packets_never_raise(self):
        rng = random.Random(1)      # always the same packets
        samples = [query(1, 0x8001), query(1, flags=0x8400), SEARCH, answer(b'http://192.168.30.11:7678/'),
                   answer(b'http://[bad', b'NOTIFY * HTTP/1.1')]
        phone, tv = ('192.168.10.20', 5353), ('192.168.30.11', 5353)
        reply = self.relay.ssdp_answer_to(phone, CLIENT)
        relay.log.disabled = True
        self.addCleanup(setattr, relay.log, 'disabled', False)
        for _ in range(5000):
            packet = bytearray(rng.choice(samples))
            for _ in range(rng.randrange(6)):
                packet[rng.randrange(len(packet))] = rng.randrange(256)
            packet = bytes(packet[:rng.randrange(len(packet) + 1)] if rng.random() < 0.5 else packet)
            self.relay.mdns_from_client(packet, phone, CLIENT, 0)
            self.relay.mdns_from_device(packet, tv, DEVICE, 0)
            self.relay.ssdp_from_client(packet, phone, CLIENT, 0)
            self.relay.ssdp_from_device(packet, tv, DEVICE, 0)
            reply(packet, tv, DEVICE, 0)


class ArgsTest(unittest.TestCase):
    def test_defaults(self):
        args = relay.parse_args(['--clients', '192.168.10.0/24', '192.168.20.0/24', '--devices', '192.168.30.0/24'])
        self.assertEqual((args.clients, args.devices), (['192.168.10.0/24', '192.168.20.0/24'], ['192.168.30.0/24']))


if __name__ == '__main__':
    unittest.main()
