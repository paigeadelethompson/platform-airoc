#!/usr/bin/env python3
"""Fake-HID tests for builder/psoc5lp/bootloader_host.py.  Run:
python3 -m unittest discover -s builder/psoc5lp -p 'test_*.py'"""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bootloader_host as bh
import make_cyacd as mc

HDR = '2E1270690000'
SILICON = 0x2E127069


def cyacd_lines(slot, size=0x400):
    start, maxlen, _, _ = mc.SLOTS[slot]
    mem = {start + i: (i * 7) & 0xFF for i in range(size)}
    for i, b in enumerate(struct.pack('<II', 0x20010000, start + 0x41)):
        mem[start + i] = b
    lines, _ = mc.build_cyacd(mem, HDR, start, maxlen, app_slot=slot)
    return lines


def rows_of(lines):
    out = {}
    for ln in lines[1:]:
        b = bytes.fromhex(ln[1:])
        out[b[0] * 256 + ((b[1] << 8) | b[2])] = b[5:5 + ((b[3] << 8) | b[4])]
    return out


class FakeTransport:
    """Scripted bootloader: records packets, queues response reports."""

    def __init__(self, active=1, verified=(True, False),
                 silicon=SILICON, bad_verify=False):
        self.active = active
        self.verified = {1: verified[0], 2: verified[1]}
        self.silicon = silicon
        self.bad_verify = bad_verify
        self.packets = []          # (cmd, data)
        self.reports = []          # queued response reports
        self._row_buf = b''
        self._row_cksum = {}
        self.programmed = []       # abs rows in order
        self.closed = False

    def _respond(self, data=b'', status=0):
        head = bytes([bh.SOP, status, len(data) & 0xFF, len(data) >> 8]) \
            + data
        packet = head + struct.pack(
            '<H', bh.compute_checksum(head, 0)) + bytes([bh.EOP])
        for off in range(0, len(packet), 64):
            report = packet[off:off + 64]
            self.reports.append(report + bytes(64 - len(report)))

    def write(self, packet):
        cmd, data = bh.parse_packet(packet, 0)
        self.packets.append((cmd, data))
        if cmd == bh.CMD_ENTER:
            self._respond(struct.pack('<I', self.silicon)
                          + bytes([0, 1, 2, 3]))
        elif cmd == bh.CMD_GET_APP_STATUS:
            slot = data[0] + 1
            self._respond(bytes([1 if self.active == slot else 0,
                                 1 if self.verified[slot] else 0]))
        elif cmd == bh.CMD_SET_ACTIVE:
            self.active = data[0] + 1
            self._respond()
        elif cmd == bh.CMD_SEND_DATA:
            self._row_buf += data
            self._respond()
        elif cmd == bh.CMD_PROGRAM_ROW:
            abs_row = data[0] * 256 + (data[1] | (data[2] << 8))
            self._row_buf += data[3:]
            self._row_cksum[abs_row] = sum(self._row_buf) & 0xFF
            self.programmed.append(abs_row)
            self._row_buf = b''
            self._respond()
        elif cmd == bh.CMD_VERIFY_ROW:
            abs_row = data[0] * 256 + (data[1] | (data[2] << 8))
            ck = self._row_cksum.get(abs_row, 0)
            self._respond(bytes([ck ^ 0xFF if self.bad_verify else ck]))
        elif cmd == bh.CMD_GET_FLASH_SIZE:
            self._respond(struct.pack('<HH', 0, 255))
        elif cmd == bh.CMD_GET_METADATA:
            slot = data[0] + 1
            start, _len, _meta, last = mc.SLOTS[slot]
            meta = bytearray(64)
            struct.pack_into('<I', meta, 1, start + 0x41)
            struct.pack_into('<H', meta, 5, last)
            struct.pack_into('<I', meta, 9, 0x400)
            meta[16] = 1 if self.active == slot else 0
            self._respond(bytes(meta))
        elif cmd in (bh.CMD_EXIT, bh.CMD_SYNC):
            pass                    # no response
        else:
            self._respond(status=0x01)

    def read(self, timeout_ms):
        if not self.reports:
            raise bh.BootloaderError('timed out (fake)')
        return self.reports.pop(0)

    def close(self):
        self.closed = True

    def cmds(self):
        return [c for c, _ in self.packets]


class TestPackets(unittest.TestCase):
    def test_basic_checksum_framing(self):
        packet = bh.build_packet(bh.CMD_ENTER)
        # sum(01 38 00 00)=0x39, two's complement 0xFFC7 LE.
        self.assertEqual(packet, bytes([0x01, 0x38, 0, 0, 0xC7, 0xFF,
                                        0x17]))
        self.assertEqual(bh.parse_packet(packet + bytes(57)), (0x38, b''))

    def test_crc16_ccitt_check_value(self):
        self.assertEqual(bh.compute_checksum(b'123456789', 1), 0x29B1)
        packet = bh.build_packet(bh.CMD_SEND_DATA, b'abc', 1)
        self.assertEqual(bh.parse_packet(packet, 1),
                         (bh.CMD_SEND_DATA, b'abc'))
        with self.assertRaises(bh.BootloaderError):
            bh.parse_packet(packet, 0)

    def test_parse_refusals(self):
        packet = bytearray(bh.build_packet(bh.CMD_ENTER, b'x'))
        packet[-2] ^= 0xFF
        with self.assertRaises(bh.BootloaderError):
            bh.parse_packet(bytes(packet))
        with self.assertRaises(bh.BootloaderError):
            bh.build_packet(bh.CMD_SEND_DATA, bytes(58))


class TestChunking(unittest.TestCase):
    def chunk_sizes(self, size):
        fake = FakeTransport()
        client = bh.BootloaderClient(fake)
        data = bytes(i & 0xFF for i in range(size))
        client.program_row(408, data)
        sends = [len(d) for c, d in fake.packets
                 if c == bh.CMD_SEND_DATA]
        final = [d for c, d in fake.packets
                 if c == bh.CMD_PROGRAM_ROW][0]
        self.assertEqual(final[:3], bytes([1, 152, 0]))  # array1 row152
        self.assertLessEqual(len(final) - 3, 54)
        sent = b''.join(d for c, d in fake.packets
                        if c == bh.CMD_SEND_DATA) + final[3:]
        self.assertEqual(sent, data)
        return sends, len(final) - 3

    def test_288_byte_record(self):
        sends, final = self.chunk_sizes(288)
        self.assertTrue(all(s == 57 for s in sends))
        self.assertEqual((len(sends), final), (5, 3))

    def test_256_byte_record(self):
        sends, final = self.chunk_sizes(256)
        self.assertTrue(all(s == 57 for s in sends))
        self.assertEqual((len(sends), final), (4, 28))


class TestProgramFlow(unittest.TestCase):
    def run_program(self, fake, slot=2, **kw):
        lines = cyacd_lines(slot)
        client = bh.BootloaderClient(fake)
        bh.program_cyacd(client, HDR, rows_of(lines), slot,
                         log=lambda *a: None, **kw)
        return lines

    def test_sequence_metadata_last_then_set_active(self):
        fake = FakeTransport(active=1)
        lines = self.run_program(fake)
        cmds = fake.cmds()
        self.assertEqual(cmds[:3], [bh.CMD_ENTER, bh.CMD_GET_APP_STATUS,
                                    bh.CMD_GET_APP_STATUS])
        self.assertEqual(cmds[-1], bh.CMD_SET_ACTIVE)
        self.assertEqual(fake.packets[-1][1], bytes([1]))   # app2
        self.assertEqual(fake.programmed,
                         sorted(rows_of(lines), key=lambda r: (r == 1022, r)))
        self.assertEqual(fake.programmed[-1], 1022)
        # Every ProgramRow is followed by its VerifyRow.
        for i, cmd in enumerate(cmds):
            if cmd == bh.CMD_PROGRAM_ROW:
                self.assertEqual(cmds[i + 1], bh.CMD_VERIFY_ROW)

    def test_active_target_refused(self):
        fake = FakeTransport(active=2, verified=(True, True))
        with self.assertRaises(bh.BootloaderError):
            self.run_program(fake)
        self.assertNotIn(bh.CMD_PROGRAM_ROW, fake.cmds())
        self.assertNotIn(bh.CMD_SET_ACTIVE, fake.cmds())

    def test_set_active_first(self):
        fake = FakeTransport(active=2, verified=(True, True))
        self.run_program(fake, set_active_first=True)
        set_actives = [d for c, d in fake.packets
                       if c == bh.CMD_SET_ACTIVE]
        self.assertEqual(set_actives, [bytes([0]), bytes([1])])
        first_program = fake.cmds().index(bh.CMD_SEND_DATA)
        first_set = fake.cmds().index(bh.CMD_SET_ACTIVE)
        self.assertLess(first_set, first_program)

    def test_set_active_first_other_invalid_refused(self):
        fake = FakeTransport(active=2, verified=(False, True))
        with self.assertRaises(bh.BootloaderError):
            self.run_program(fake, set_active_first=True)
        self.assertNotIn(bh.CMD_SET_ACTIVE, fake.cmds())

    def test_silicon_mismatch_refused(self):
        fake = FakeTransport(active=1, silicon=0xDEADBEEF)
        with self.assertRaises(bh.BootloaderError):
            self.run_program(fake)
        self.assertEqual(fake.cmds(), [bh.CMD_ENTER])

    def test_verify_mismatch_stops_before_set_active(self):
        fake = FakeTransport(active=1, bad_verify=True)
        with self.assertRaises(bh.BootloaderError):
            self.run_program(fake)
        self.assertNotIn(bh.CMD_SET_ACTIVE, fake.cmds())
        self.assertEqual(len(fake.programmed), 1)


class TestMainGuards(unittest.TestCase):
    def write_cyacd(self, lines):
        fd, path = tempfile.mkstemp(suffix='.cyacd')
        with os.fdopen(fd, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        self.addCleanup(os.unlink, path)
        return path

    def test_guard_refusal_never_opens_device(self):
        # Legacy wide app1 image: rows 50-535, metadata 1023.
        start, maxlen = mc.DEFAULT_APP_START, mc.DEFAULT_APP_MAX_LEN
        mem = {start + i: 0 for i in range(maxlen)}
        for i, b in enumerate(struct.pack('<II', 0x20010000,
                                          start + 0x41)):
            mem[start + i] = b
        lines, _ = mc.build_cyacd(mem, HDR, start, maxlen)
        path = self.write_cyacd(lines)
        opened = []
        rc = bh.main([path], transport_factory=lambda: opened.append(1))
        self.assertEqual(rc, 2)
        self.assertEqual(opened, [])

    def test_slot_mismatch_refused_before_open(self):
        path = self.write_cyacd(cyacd_lines(2))
        opened = []
        rc = bh.main([path, '--slot', '1'],
                     transport_factory=lambda: opened.append(1))
        self.assertEqual(rc, 2)
        self.assertEqual(opened, [])

    def test_missing_file_refused_before_open(self):
        opened = []
        rc = bh.main(['/nonexistent/firmware.cyacd'],
                     transport_factory=lambda: opened.append(1))
        self.assertEqual(rc, 2)
        self.assertEqual(opened, [])

    def test_program_via_main_infers_slot2_and_exits(self):
        path = self.write_cyacd(cyacd_lines(2))
        fake = FakeTransport(active=1)
        rc = bh.main([path], transport_factory=lambda: fake)
        self.assertEqual(rc, 0)
        self.assertEqual(fake.cmds()[-2:], [bh.CMD_SET_ACTIVE,
                                            bh.CMD_EXIT])
        self.assertTrue(fake.closed)

    def test_set_active_standalone(self):
        fake = FakeTransport(active=2, verified=(True, True))
        rc = bh.main(['--set-active', '1'],
                     transport_factory=lambda: fake)
        self.assertEqual(rc, 0)
        self.assertEqual(fake.active, 1)
        self.assertNotIn(bh.CMD_PROGRAM_ROW, fake.cmds())
        self.assertEqual(fake.cmds()[-1], bh.CMD_EXIT)

    def test_info_reads_metadata_across_reports(self):
        fake = FakeTransport(active=1)
        rc = bh.main(['--info'], transport_factory=lambda: fake)
        self.assertEqual(rc, 0)
        self.assertEqual(fake.cmds().count(bh.CMD_GET_METADATA), 2)
        self.assertEqual(fake.cmds().count(bh.CMD_GET_FLASH_SIZE), 4)
        self.assertNotIn(bh.CMD_EXIT, fake.cmds())


if __name__ == '__main__':
    unittest.main()
