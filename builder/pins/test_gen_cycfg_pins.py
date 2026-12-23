#!/usr/bin/env python3
"""Tests for gen_cycfg_pins (design.modus -> cycfg_*)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_cycfg_pins as gen

DESIGN = """<?xml version="1.0" encoding="UTF-8"?>
<Design version="12" xmlns="http://cypress.com/xsd/cydesignfile_v3">
 <Devices><Device mpn="CYW20819A1KFBG"><BlockConfig>
  <Block location="ioss[0]"><Personality template="20x19_ioss"/></Block>
  <Block location="ioss[0].pin[0]"><Alias value="USER_BUTTON1"/>
   <Personality template="20x19_pin">
    <Param id="Type" value="BUTTON"/><Param id="Index" value="1"/>
    <Param id="DefaultState" value="GPIO_PIN_OUTPUT_HIGH"/>
    <Param id="PressedValue" value="GPIO_PIN_OUTPUT_LOW"/>
    <Param id="Control" value="GPIO_INPUT_ENABLE"/>
    <Param id="PullMode" value="GPIO_PULL_UP"/>
    <Param id="InterruptEnable" value="true"/>
    <Param id="InterruptTrigger" value="GPIO_EN_INT_FALLING_EDGE"/>
   </Personality></Block>
  <Block location="ioss[0].pin[29]"><Alias value="LED1"/>
   <Personality template="20x19_pin">
    <Param id="Type" value="LED"/><Param id="Index" value="1"/>
    <Param id="DefaultState" value="GPIO_PIN_OUTPUT_HIGH"/>
    <Param id="Control" value="GPIO_OUTPUT_ENABLE"/>
    <Param id="PullMode" value="GPIO_PULL_UP"/>
    <Param id="InterruptEnable" value="false"/>
   </Personality></Block>
  <Block location="ioss[0].pin[32]"><Alias value="PUART_TX"/>
   <Personality template="20x19_pin">
    <Param id="Type" value="PERIPHERAL"/><Param id="Index" value="1"/>
   </Personality></Block>
  <Block location="ioss[0].pin[8]"><Alias value="THERM"/>
   <Personality template="20x19_pin">
    <Param id="Type" value="PERIPHERAL"/><Param id="Index" value="0"/>
   </Personality></Block>
  <Block location="ioss[0].pin[10]"><Alias value="CYBSP_A2"/>
   <Personality template="20x19_pin">
    <Param id="Type" value="GPIO"/><Param id="Index" value="1"/>
    <Param id="DefaultState" value="GPIO_PIN_OUTPUT_LOW"/>
    <Param id="Control" value="GPIO_INPUT_ENABLE"/>
    <Param id="PullMode" value="GPIO_PULL_UP_DOWN_NONE"/>
    <Param id="InterruptEnable" value="false"/>
   </Personality></Block>
 </BlockConfig>
 <Netlist>
  <Net><Port name="uart[1].txd[0]"/><Port name="ioss[0].pin[32].aux[0]"/></Net>
  <Net><Port name="adc[0].channel[0]"/>
       <Port name="ioss[0].pin[8].aux[0]"/></Net>
 </Netlist>
 </Device></Devices>
</Design>
"""


def parse(text=DESIGN):
    with tempfile.NamedTemporaryFile(
            "w", suffix=".modus", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        return gen.parse_design(path)
    finally:
        os.unlink(path)


class TestGenCycfgPins(unittest.TestCase):
    def setUp(self):
        self.mpn, self.pins = parse()
        self.out = gen.generate(self.mpn, self.pins, "design.modus")
        self.c = self.out["cycfg_pins.c"]

    def test_parse_pad_order_and_slots(self):
        self.assertEqual([p.pad for p in self.pins], [0, 8, 10, 29, 32])
        self.assertEqual([p.slot for p in self.pins], [0, 1, 2, 3, 4])
        self.assertEqual(self.mpn, "CYW20819A1KFBG")

    def test_platform_gpio_pins_functions(self):
        self.assertIn("[PLATFORM_GPIO_0] = {WICED_P00, WICED_GPIO}",
                      self.c)
        self.assertIn("[PLATFORM_GPIO_4] = {WICED_P32, "
                      "uart_1_txd_0_TRIGGER_IN}", self.c)
        self.assertIn("#define uart_1_txd_0_TRIGGER_IN WICED_UART_2_TXD",
                      self.out["cycfg_routing.h"])
        # ADC: no mux function, named not guessed.
        self.assertIn("adc[0].channel[0] (THERM): no SuperMux function",
                      self.out["cycfg_routing.h"])

    def test_arrays_counts_and_designators(self):
        for text in (
                "[WICED_PLATFORM_LED_1] = LED1_config,",
                "[WICED_PLATFORM_BUTTON_1] = USER_BUTTON1_config,",
                "[WICED_PLATFORM_GPIO_1] = CYBSP_A2_config,",
                "const size_t led_count =",
                "sizeof(platform_led) / sizeof("
                "wiced_platform_led_config_t);",
                "const size_t gpio_count =",
                "const size_t platform_gpio_pin_count ="):
            self.assertIn(text, self.c)

    def test_config_macros(self):
        self.assertIn("#define LED1_config", self.c)
        self.assertIn("&platform_gpio_pins[PLATFORM_GPIO_3].gpio_pin",
                      self.c)
        self.assertIn(".config = GPIO_OUTPUT_ENABLE | GPIO_PULL_UP,",
                      self.c)
        self.assertIn(".button_pressed_value = GPIO_PIN_OUTPUT_LOW,",
                      self.c)
        self.assertIn("GPIO_INTERRUPT_ENABLE | "
                      "GPIO_EN_INT_FALLING_EDGE", self.c)
        # PERIPHERAL pins get no config macro.
        self.assertNotIn("PUART_TX_config", self.c)

    def test_init_functions_real(self):
        self.assertIn("wiced_hal_gpio_select_function(", self.c)
        self.assertIn("wiced_hal_gpio_configure_pin(*platform_gpio[i].gpio,",
                      self.c)
        self.assertIn("init_cycfg_pins();", self.out["cycfg.c"])
        self.assertIn("#define LED1 WICED_P29", self.out["cycfg_pins.h"])

    def test_empty_group_still_defines_symbol(self):
        text = DESIGN.replace('value="LED"', 'value="GPIO"').replace(
            '<Param id="Index" value="1"/>\n    <Param id="DefaultState"'
            ' value="GPIO_PIN_OUTPUT_HIGH"/>\n    <Param id="Control"'
            ' value="GPIO_OUTPUT_ENABLE"/>',
            '<Param id="Index" value="2"/>\n    <Param id="DefaultState"'
            ' value="GPIO_PIN_OUTPUT_HIGH"/>\n    <Param id="Control"'
            ' value="GPIO_OUTPUT_ENABLE"/>', 1)
        mpn, pins = parse(text)
        out = gen.generate(mpn, pins, "design.modus")
        self.assertIn("platform_led[0] = {};", out["cycfg_pins.c"])

    def test_duplicate_index_rejected(self):
        text = DESIGN.replace('value="GPIO"/><Param id="Index" value="1"',
                              'value="LED"/><Param id="Index" value="1"')
        with self.assertRaises(ValueError):
            parse(text)

    def test_index_gap_generates_holes_skipped_by_init(self):
        # Real BSP data: CYW920719 GPIO Index values are 1,4,5.
        text = DESIGN.replace(
            '<Param id="Type" value="GPIO"/><Param id="Index" value="1"/>',
            '<Param id="Type" value="GPIO"/><Param id="Index" value="3"/>')
        mpn, pins = parse(text)
        out = gen.generate(mpn, pins, "design.modus")
        self.assertIn("[WICED_PLATFORM_GPIO_3] = CYBSP_A2_config,",
                      out["cycfg_pins.c"])
        self.assertIn("if (platform_gpio[i].gpio)", out["cycfg_pins.c"])

    def test_real_20819_bsp_if_fetched(self):
        path = os.path.expanduser(
            "~/workspace/.piocore-samples/packages/"
            "framework-airoc-bsp-20819/COMPONENT_bsp_design_modus/"
            "design.modus")
        if not os.path.exists(path):
            self.skipTest("20819 BSP package not fetched")
        mpn, pins = gen.parse_design(path)
        out = gen.generate(mpn, pins, "design.modus")
        self.assertEqual(len(pins), 22)
        self.assertEqual(
            [p.pad for p in pins if p.type == "LED"], [28, 29])
        self.assertEqual(
            [p.pad for p in pins if p.type == "BUTTON"], [0])
        self.assertEqual(
            len([p for p in pins if p.type == "GPIO"]), 10)
        self.assertIn("WICED_UART_2_TXD", out["cycfg_routing.h"])
        self.assertIn("WICED_I2C_1_SCL", out["cycfg_routing.h"])
        self.assertIn("WICED_SPI_2_MOSI", out["cycfg_routing.h"])


if __name__ == "__main__":
    unittest.main()
