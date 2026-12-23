#!/usr/bin/env python3
"""Layout/refusal tests for builder/psoc5lp/make_cyacd.py.  Run:
python3 -m unittest discover -s builder/psoc5lp -p 'test_*.py'"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_cyacd as mc

HDR = '2E1270690000'
START = mc.DEFAULT_APP_START
MAXLEN = mc.DEFAULT_APP_MAX_LEN


def image(size=0x1000, start=START):
    mem = {start + i: 0 for i in range(size)}
    for i, b in enumerate(struct.pack('<II', 0x20010000, start + 0x41)):
        mem[start + i] = b
    return mem


def rows_of(lines):
    out = {}
    for ln in lines[1:]:
        b = bytes.fromhex(ln[1:])
        assert (-sum(b[:-1])) & 0xFF == b[-1]
        out[b[0] * 256 + ((b[1] << 8) | b[2])] = b[5:5 + ((b[3] << 8) | b[4])]
    return out


class TestLayout(unittest.TestCase):
    def test_stock_numbers(self):
        self.assertEqual((START, MAXLEN), (0x3200, 0x1E600))
        self.assertEqual(START // 256, 50)          # first app row
        self.assertEqual((START + MAXLEN) // 256, 536)  # app2 slot start
        self.assertEqual(mc.META_ROW, 1023)

    def test_emit_rows_and_metadata(self):
        lines, length = mc.build_cyacd(image(), HDR, START, MAXLEN)
        self.assertEqual(lines[0], HDR)
        rows = rows_of(lines)
        self.assertEqual(sorted(rows), list(range(50, 66)) + [1023])
        self.assertTrue(all(len(d) == 288 for d in rows.values()))
        self.assertTrue(all(d[256:] == bytes(32) for d in rows.values()))
        meta = rows[1023][192:256]
        self.assertEqual(rows[1023][:192], bytes(192))
        app = b''.join(rows[r][:256] for r in range(50, 66))
        self.assertEqual((sum(app) + meta[0]) & 0xFF, 0)  # app checksum
        self.assertEqual(struct.unpack('<I', meta[1:5])[0], START + 0x41)
        self.assertEqual(struct.unpack('<H', meta[5:7])[0], 49)
        self.assertEqual(struct.unpack('<I', meta[9:13])[0], length)
        self.assertEqual(length, 0x1000)

    def test_no_bootloader_rows(self):
        lines, _ = mc.build_cyacd(image(MAXLEN), HDR, START, MAXLEN)
        rows = rows_of(lines)
        self.assertEqual(min(rows), 50)
        self.assertEqual(max(r for r in rows if r != 1023), 535)


class TestRefusals(unittest.TestCase):
    def refuse(self, mem, start=START, maxlen=MAXLEN):
        with self.assertRaises(ValueError):
            mc.build_cyacd(mem, HDR, start, maxlen)

    def test_row_zero_image(self):
        self.refuse(image(start=0))

    def test_below_app_start(self):
        mem = image()
        mem[0x3100] = 1
        self.refuse(mem)

    def test_exceeds_slot(self):
        self.refuse(image(MAXLEN + 256))

    def test_metadata_row_in_image(self):
        mem = image()
        mem[0x3FFC0] = 1
        self.refuse(mem)

    def test_unaligned(self):
        self.refuse(image(), start=START + 1)
        self.refuse(image(), maxlen=MAXLEN + 1)

    def test_slot_overlaps_metadata(self):
        self.refuse(image(), maxlen=0x40000)

    def test_bad_vectors(self):
        mem = image()
        mem[START + 3] = 0x00          # SP not in SRAM
        self.refuse(mem)
        mem = image()
        mem[START + 4] = 0x40          # reset not Thumb
        self.refuse(mem)

    def test_empty_and_offset_start(self):
        self.refuse({})
        self.refuse(image(start=START + 256))


class TestSlots(unittest.TestCase):
    def build(self, slot, size=0x1000):
        start, maxlen, meta_row, meta_last = mc.SLOTS[slot]
        lines, length = mc.build_cyacd(image(size, start), HDR, start,
                                       maxlen, app_slot=slot)
        return lines, length, rows_of(lines)

    def test_slot_numbers(self):
        self.assertEqual(mc.SLOTS[1], (0x3200, 0x16600, 1023, 49))
        self.assertEqual(mc.SLOTS[2], (0x19800, 0x8000, 1022, 407))
        self.assertEqual(mc.slot_rows(1), (50, 407))
        self.assertEqual(mc.slot_rows(2), (408, 535))

    def test_slot1_rows_and_metadata(self):
        _, length, rows = self.build(1)
        self.assertEqual(sorted(rows), list(range(50, 66)) + [1023])
        meta = mc.parse_metadata(rows[1023][192:256])
        self.assertEqual(meta['last_bootloader_row'], 49)
        self.assertEqual(meta['start_addr'], 0x3200 + 0x41)
        self.assertEqual(meta['app_length'], length)

    def test_slot2_rows_and_metadata(self):
        _, length, rows = self.build(2)
        self.assertEqual(sorted(rows), list(range(408, 424)) + [1022])
        self.assertNotIn(1023, rows)
        meta = mc.parse_metadata(rows[1022][192:256])
        self.assertEqual(meta['last_bootloader_row'], 407)
        self.assertEqual(meta['start_addr'], 0x19800 + 0x41)
        self.assertEqual(meta['app_length'], length)
        app = b''.join(rows[r][:256] for r in range(408, 424))
        self.assertEqual((sum(app) + meta['checksum']) & 0xFF, 0)

    def test_slot_full_size(self):
        _, _, rows = self.build(1, 0x16600)
        self.assertEqual(max(r for r in rows if r != 1023), 407)
        _, _, rows = self.build(2, 0x8000)
        self.assertEqual(max(r for r in rows if r != 1022), 535)

    def test_slot_overflow_refused(self):
        for slot in (1, 2):
            start, maxlen, _, _ = mc.SLOTS[slot]
            with self.assertRaises(ValueError):
                mc.build_cyacd(image(maxlen + 256, start), HDR, start,
                               maxlen, app_slot=slot)

    def test_slot_start_maxlen_mismatch_refused(self):
        # Legacy wide app1 span is not slot 1 any more.
        with self.assertRaises(ValueError):
            mc.build_cyacd(image(), HDR, START, MAXLEN, app_slot=1)
        with self.assertRaises(ValueError):
            mc.build_cyacd(image(start=0x19800), HDR, 0x19800, 0x16600,
                           app_slot=2)
        with self.assertRaises(ValueError):
            mc.build_cyacd(image(), HDR, START, 0x16600, app_slot=3)

    def test_validate_slot_rows_guards(self):
        _, _, rows2 = self.build(2)
        mc.validate_slot_rows(rows2, 2)
        self.assertEqual(mc.infer_slot(rows2), 2)
        _, _, rows1 = self.build(1)
        self.assertEqual(mc.infer_slot(rows1), 1)
        # Wrong slot, bootloader row, other slot row, wrong metadata.
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(rows2, 1)
        for bad_row in (0, 49, 407, 536, 1023):
            bad = dict(rows2)
            bad[bad_row] = bytes(288)
            with self.assertRaises(ValueError, msg='row %d' % bad_row):
                mc.validate_slot_rows(bad, 2)
        bad = dict(rows1)
        bad[408] = bytes(288)          # app2 row in a slot1 image
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 1)
        bad = dict(rows2)
        del bad[1022]                  # metadata missing
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 2)
        bad = dict(rows2)
        del bad[408]                   # vector row missing
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 2)

    def test_validate_metadata_fields(self):
        _, _, rows = self.build(2)
        meta_row = bytearray(rows[1022])
        struct.pack_into('<H', meta_row, 192 + 5, 49)   # slot1 field
        bad = dict(rows)
        bad[1022] = bytes(meta_row)
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 2)
        meta_row = bytearray(rows[1022])
        struct.pack_into('<I', meta_row, 192 + 9, 0x8100)  # overflow
        bad = dict(rows)
        bad[1022] = bytes(meta_row)
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 2)
        meta_row = bytearray(rows[1022])
        struct.pack_into('<I', meta_row, 192 + 1, 0x3241)  # start in slot1
        bad = dict(rows)
        bad[1022] = bytes(meta_row)
        with self.assertRaises(ValueError):
            mc.validate_slot_rows(bad, 2)

    def test_legacy_wide_image_fits_no_slot(self):
        lines, _ = mc.build_cyacd(image(MAXLEN), HDR, START, MAXLEN)
        self.assertIsNone(mc.infer_slot(rows_of(lines)))


if __name__ == '__main__':
    unittest.main()
