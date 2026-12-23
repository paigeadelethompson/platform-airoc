#!/usr/bin/env python3
"""Tests for gen_psoc5lp_pins.py + the CYW9BTM2BASE2 pin definition.
Run: python3 -m unittest discover -s builder/pins -p 'test_*.py'"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_psoc5lp_pins as gen

HERE = os.path.dirname(os.path.abspath(__file__))


class TestGenPins(unittest.TestCase):
    def test_default_definition(self):
        with open(os.path.join(HERE, "psoc5lp_cyw9btm2base2.json")) as f:
            text = gen.generate(json.load(f))
        for define in ("#define PIN_HCI_TX_PORT 12", "#define PIN_HCI_TX_BIT 6",
                       "#define PIN_HCI_RX_PORT 12", "#define PIN_HCI_RX_BIT 7",
                       "#define PIN_HCI_RTS_PORT 1", "#define PIN_HCI_CTS_PORT 15",
                       "#define PIN_RST_PORT 12", "#define PIN_RST_BIT 4",
                       "#define PIN_MODE_PORT 1", "#define PIN_LED_HCI_BIT 3",
                       "#define PIN_USB_DP_PORT 15", "#define PIN_USB_DP_BIT 6",
                       "#define PIN_USB_DM_BIT 7", "#define PIN_VBUS_PORT 1"):
            self.assertIn(define, text)
        self.assertEqual(text.count("#define PIN_"), 36)  # 18 pins x2

    def test_duplicate_pad_refused(self):
        data = {"groups": [{"pins": [
            {"name": "A", "port": 1, "bit": 2},
            {"name": "B", "port": 1, "bit": 2}]}]}
        with self.assertRaises(ValueError):
            gen.generate(data)

    def test_out_of_range_refused(self):
        data = {"groups": [{"pins": [{"name": "A", "port": 16, "bit": 0}]}]}
        with self.assertRaises(ValueError):
            gen.generate(data)


if __name__ == "__main__":
    unittest.main()
