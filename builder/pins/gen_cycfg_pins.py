#!/usr/bin/env python3
"""Device Configurator replacement for AIROC BTSDK: design.modus -> cycfg.

ModusToolbox's Device Configurator reads a BSP's
COMPONENT_bsp_design_modus/design.modus and generates
GeneratedSource/cycfg_pins.c/.h (+ cycfg_routing.h, cycfg.c/.h).
The generation rules are not secret: they are the .cypersonality
files shipped in each baselib (personalities/<family>/pin.cypersonality
and ioss.cypersonality).  This tool reimplements those rules from
scratch so platform-airoc needs no ModusToolbox:

  platform_gpio_pins[]  every used ioss pin, in pad order, with its
                        SuperMux function (PERIPHERAL pins take the
                        function of the netlist signal they are wired
                        to, via the <signal>_TRIGGER_IN routing define;
                        everything else is WICED_GPIO)
  platform_led[]        Type=LED pins, ordered by their Index param
  platform_button[]     Type=BUTTON pins, ordered by Index
  platform_gpio[]       Type=GPIO pins, ordered by Index
  *_count               sizeof(array)/sizeof(element), as generated
  <alias>_config        per-pin config struct initializer macro
                        (pin.cypersonality cfgStruct), for LED/BUTTON/GPIO
  <alias>               pad define (WICED_Pnn / WICED_GPIO_nn)
  init_cycfg_pins()     select_function for every platform_gpio_pins
                        entry, then configure LED/button/GPIO arrays --
                        exactly what baselib wiced_platform_init() does
                        with these arrays, so either entry point works
  init_cycfg_all()      calls init_cycfg_pins() (cycfg.c equivalent;
                        BTSDK personalities generate no clocks/system/
                        peripherals init, their ConfigFirmware is empty)

Signal -> function mapping is the ParamString table in
pin.cypersonality (i2c_0_scl_0 -> WICED_I2C_1_SCL, uart_1_txd_0 ->
WICED_UART_2_TXD, ...), extended only where the baselib
wiced_bt_gpio_function_t enum has an obvious entry (pwm, i2s/pcm via
audio, keyscan).  A PERIPHERAL pin wired to a signal with no known
function (e.g. adc channel: analog, no SuperMux function) gets
WICED_GPIO and a comment in the output naming the signal -- never a
silent guess at a mux value.

Usage: gen_cycfg_pins.py <design.modus> <out-dir>
Writes cycfg_pins.c, cycfg_pins.h, cycfg_routing.h, cycfg.c, cycfg.h.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

# pin.cypersonality ParamString defaults: signal key -> function enum.
# Key = netlist port with [] flattened: uart[1].txd[0] -> uart_1_txd_0.
SIGNAL_FUNCTION = {
    "i2c_0_scl_0": "WICED_I2C_1_SCL", "i2c_0_sda_0": "WICED_I2C_1_SDA",
    "i2c_1_scl_0": "WICED_I2C_2_SCL", "i2c_1_sda_0": "WICED_I2C_2_SDA",
    "spi_0_clk_0": "WICED_SPI_1_CLK", "spi_0_cs_0": "WICED_SPI_1_CS",
    "spi_0_miso_0": "WICED_SPI_1_MISO", "spi_0_mosi_0": "WICED_SPI_1_MOSI",
    "spi_1_clk_0": "WICED_SPI_2_CLK", "spi_1_cs_0": "WICED_SPI_2_CS",
    "spi_1_miso_0": "WICED_SPI_2_MISO", "spi_1_mosi_0": "WICED_SPI_2_MOSI",
    "spi_2_clk_0": "WICED_SPI_3_CLK", "spi_2_cs_0": "WICED_SPI_3_CS",
    "spi_2_miso_0": "WICED_SPI_3_MISO", "spi_2_mosi_0": "WICED_SPI_3_MOSI",
    "swd_0_ck_0": "WICED_SWDCK", "swd_0_io_0": "WICED_SWDIO",
    "swd_0_scl_0": "WICED_SWDCK", "swd_0_sda_0": "WICED_SWDIO",
    "uart_0_txd_0": "WICED_UART_1_TXD", "uart_0_rxd_0": "WICED_UART_1_RXD",
    "uart_0_cts_0": "WICED_UART_1_CTS", "uart_0_rts_0": "WICED_UART_1_RTS",
    "uart_1_txd_0": "WICED_UART_2_TXD", "uart_1_rxd_0": "WICED_UART_2_RXD",
    "uart_1_cts_0": "WICED_UART_2_CTS", "uart_1_rts_0": "WICED_UART_2_RTS",
    "audio_0_clk_0": "WICED_PCM_CLK_I2S_CLK",
    "audio_0_ws_sync_0": "WICED_PCM_SYNC_I2S_WS",
    "audio_0_do_out_0": "WICED_PCM_OUT_I2S_DO",
    "audio_0_di_in_0": "WICED_PCM_IN_I2S_DI",
    "amplifiers_0_tx_pu_0": "WICED_TX_PU",
    "amplifiers_0_rx_pu_0": "WICED_RX_PU",
}
for _i in range(6):
    SIGNAL_FUNCTION["pwm_%d_out_0" % _i] = "WICED_PWM%d" % _i
    SIGNAL_FUNCTION["pwm_%d_pwm_0" % _i] = "WICED_PWM%d" % _i
for _i in range(20):
    SIGNAL_FUNCTION["keyscan_0_kso_%d" % _i] = "WICED_KSO%d" % _i

PIN_RE = re.compile(r"^ioss\[(\d+)\]\.pin\[(\d+)\]$")
PORT_RE = re.compile(r"^([A-Za-z_][\w]*)\[(\d+)\]\.([A-Za-z_][\w]*)\[(\d+)\]$")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _children(el, name):
    return [c for c in el if _local(c.tag) == name]


def _findall(root, name):
    return [e for e in root.iter() if _local(e.tag) == name]


def pad_name(pad):
    """pin.cypersonality gpioTypePrefix/gpioTypeNumber."""
    if pad < 40:
        return "WICED_P%02d" % pad
    return "WICED_GPIO_%02d" % (pad - 40)


def signal_key(port):
    m = PORT_RE.match(port)
    if not m:
        return None
    return "%s_%s_%s_%s" % m.groups()


class Pin(object):
    def __init__(self, pad, aliases, params, signal):
        self.pad = pad
        self.aliases = aliases
        self.params = params
        self.signal = signal          # netlist port or None
        self.type = params.get("Type", "PERIPHERAL")
        self.index = int(params.get("Index", "0"))
        self.slot = None              # index into platform_gpio_pins

    @property
    def name(self):
        return self.aliases[0] if self.aliases else pad_name(self.pad)

    def function(self):
        """(C expression, known?) for platform_gpio_pins functionality."""
        if self.type != "PERIPHERAL" or not self.signal:
            return "WICED_GPIO", True
        key = signal_key(self.signal)
        fn = SIGNAL_FUNCTION.get(key)
        if fn is None:
            return "WICED_GPIO", False
        if self.pad >= 40:
            # pin.cypersonality: BT-IO pins use blockName, not routing.
            return fn, True
        return key + "_TRIGGER_IN", True

    def config_macro(self):
        """pin.cypersonality cfgStruct, verbatim shape."""
        p = self.params
        config = p.get("Control", "GPIO_INPUT_ENABLE")
        config += " | " + p.get("PullMode", "GPIO_PULL_UP_DOWN_NONE")
        if p.get("InterruptEnable", "false") == "true":
            config += " | GPIO_INTERRUPT_ENABLE | " + p.get(
                "InterruptTrigger", "GPIO_EN_INT_RISING_EDGE")
        lines = [
            "{ \\",
            "   .gpio = (wiced_bt_gpio_numbers_t*)"
            "&platform_gpio_pins[PLATFORM_GPIO_%d].gpio_pin, \\" % self.slot,
            "   .config = %s, \\" % config,
            "   .default_state = %s, \\" % p.get(
                "DefaultState", "GPIO_PIN_OUTPUT_LOW"),
        ]
        if self.type == "BUTTON":
            lines.append("   .button_pressed_value = %s, \\" % p.get(
                "PressedValue", "GPIO_PIN_OUTPUT_LOW"))
        lines.append("}")
        return lines


def parse_design(path):
    """Return (mpn, [Pin] sorted by pad)."""
    root = ET.parse(path).getroot()
    devices = _findall(root, "Device")
    if len(devices) != 1:
        raise ValueError("%s: expected one <Device>, got %d"
                         % (path, len(devices)))
    dev = devices[0]
    # Netlist: pin port -> peripheral signal port.
    wired = {}
    for net in _findall(dev, "Net"):
        ports = [p.get("name") for p in _children(net, "Port")]
        pins = [p for p in ports if PIN_RE.match(p.split(".aux")[0])]
        sigs = [p for p in ports if p not in pins]
        for pin_port in pins:
            base = pin_port.split(".aux")[0]
            if sigs:
                wired[base] = sigs[0]
    pins = []
    for block in _findall(dev, "Block"):
        m = PIN_RE.match(block.get("location", ""))
        if not m:
            continue
        aliases = [a.get("value") for a in _children(block, "Alias")]
        params = {}
        for pers in _children(block, "Personality"):
            for param in _children(pers, "Param"):
                params[param.get("id")] = param.get("value")
        pins.append(Pin(int(m.group(2)), aliases, params,
                        wired.get(block.get("location"))))
    if not pins:
        raise ValueError("%s: no ioss pin blocks" % path)
    pins.sort(key=lambda p: p.pad)
    for slot, pin in enumerate(pins):
        pin.slot = slot
    # DRCs the configurator would raise: duplicate pad / duplicate
    # (Type, Index) for the indexed arrays.
    seen = {}
    for pin in pins:
        if pin.pad in seen:
            raise ValueError("duplicate pin block for pad %d" % pin.pad)
        seen[pin.pad] = pin
        if pin.type in ("LED", "BUTTON", "GPIO"):
            key = (pin.type, pin.index)
            if key in seen:
                raise ValueError("duplicate %s Index %d" % key)
            seen[key] = pin
    # Index gaps are real BSP data (CYW920719 GPIO Index 1,4,5):
    # designated initializers leave NULL-gpio holes, exactly as
    # ModusToolbox generates.  init_cycfg_pins() skips holes;
    # baselib wiced_platform_init() dereferences them (reads
    # address 0 on these no-MMU parts) -- not reproduced here.
    return dev.get("mpn", "?"), pins


def _by_type(pins, type_):
    return sorted((p for p in pins if p.type == type_),
                  key=lambda p: p.index)


def generate(mpn, pins, source_name):
    """Return {filename: text} for the five generated files."""
    hdr = ("/* GENERATED by platform-airoc builder/pins/gen_cycfg_pins.py\n"
           " * from %s (%s).  Do not edit; edit design.modus. */\n"
           % (source_name, mpn))

    routing = [hdr, "#pragma once", "",
               "/* <signal>_TRIGGER_IN: SuperMux function for the pin",
               " * wired to that signal (pin.cypersonality cfgConnection). */"]
    for pin in pins:
        if pin.type == "PERIPHERAL" and pin.signal and pin.pad < 40:
            key = signal_key(pin.signal)
            fn = SIGNAL_FUNCTION.get(key)
            if fn:
                routing.append("#define %s_TRIGGER_IN %s" % (key, fn))
            else:
                routing.append(
                    "/* %s (%s): no SuperMux function in "
                    "wiced_bt_gpio_function_t; WICED_GPIO */"
                    % (pin.signal, pin.name))
                routing.append("#define %s_TRIGGER_IN WICED_GPIO" % key)
    routing.append("")

    pins_h = [hdr, "#pragma once", "",
              '#include "wiced_platform.h"',
              '#include "cycfg_routing.h"', "",
              "#define WICED_PIN_IS_LHL_IO_TYPE(idx) (idx < WICED_GPIO_00)",
              "#define WICED_PIN_IS_BT_IO_TYPE(idx) "
              "((idx >= WICED_GPIO_00) && (idx < WICED_GPIO_14))",
              "#define WICED_GET_PIN_FOR_LED(idx) "
              "(*(platform_led[(idx)].gpio))",
              "#define WICED_GET_PIN_FOR_BUTTON(idx) "
              "(*(platform_button[(idx)].gpio))",
              "#define WICED_GET_PIN_FOR_IO(idx) "
              "(*(platform_gpio[(idx)].gpio))", ""]
    for pin in pins:
        for alias in pin.aliases:
            pins_h.append("#define %s %s" % (alias, pad_name(pin.pad)))
    pins_h += ["",
               "extern const wiced_platform_gpio_t platform_gpio_pins[];",
               "extern const size_t platform_gpio_pin_count;",
               "extern const wiced_platform_led_config_t platform_led[];",
               "extern const size_t led_count;",
               "extern const wiced_platform_button_config_t "
               "platform_button[];",
               "extern const size_t button_count;",
               "extern const wiced_platform_gpio_config_t platform_gpio[];",
               "extern const size_t gpio_count;", "",
               "void init_cycfg_pins(void);", ""]

    c = [hdr, '#include "cycfg_pins.h"', ""]
    for pin in pins:
        if pin.type != "PERIPHERAL":
            c.append("#define %s_config \\" % pin.name)
            c += pin.config_macro()
            c.append("")
    c.append("const wiced_platform_gpio_t platform_gpio_pins[] = {")
    for pin in pins:
        fn, known = pin.function()
        note = "" if known else \
            " /* %s: no mux function, see cycfg_routing.h */" % pin.signal
        c.append("    [PLATFORM_GPIO_%d] = {%s, %s}, /* %s%s */%s"
                 % (pin.slot, pad_name(pin.pad), fn, pin.name,
                    (" <- " + pin.signal) if pin.signal else "", note))
    c += ["};",
          "const size_t platform_gpio_pin_count =",
          "    sizeof(platform_gpio_pins) / sizeof(wiced_platform_gpio_t);",
          ""]
    for type_, array, ctype, count in (
            ("LED", "platform_led", "wiced_platform_led_config_t",
             "led_count"),
            ("BUTTON", "platform_button",
             "wiced_platform_button_config_t", "button_count"),
            ("GPIO", "platform_gpio", "wiced_platform_gpio_config_t",
             "gpio_count")):
        group = _by_type(pins, type_)
        if group:
            c.append("const %s %s[] = {" % (ctype, array))
            for pin in group:
                c.append("    [WICED_PLATFORM_%s_%d] = %s_config,"
                         % (type_, pin.index, pin.name))
            c.append("};")
        else:
            # Zero-length arrays are a GNU extension the SDK build
            # already relies on elsewhere; keep the symbol + count 0
            # so baselib externs always resolve.
            c.append("const %s %s[0] = {};" % (ctype, array))
        c.append("const size_t %s =" % count)
        c.append("    sizeof(%s) / sizeof(%s);" % (array, ctype))
        c.append("")
    c += ["void init_cycfg_pins(void)",
          "{",
          "    size_t i;",
          "    for (i = 0; i < platform_gpio_pin_count; i++)",
          "        wiced_hal_gpio_select_function(",
          "            platform_gpio_pins[i].gpio_pin,",
          "            platform_gpio_pins[i].functionality);",
          "    /* NULL-gpio holes from Index gaps in design.modus are",
          "     * skipped; baselib wiced_platform_init dereferences them. */",
          "    for (i = 0; i < led_count; i++)",
          "        if (platform_led[i].gpio)",
          "            wiced_hal_gpio_configure_pin(*platform_led[i].gpio,",
          "                platform_led[i].config,",
          "                platform_led[i].default_state);",
          "    for (i = 0; i < button_count; i++)",
          "        if (platform_button[i].gpio)",
          "            wiced_hal_gpio_configure_pin(",
          "                *platform_button[i].gpio,",
          "                platform_button[i].config,",
          "                platform_button[i].default_state);",
          "    for (i = 0; i < gpio_count; i++)",
          "        if (platform_gpio[i].gpio)",
          "            wiced_hal_gpio_configure_pin(*platform_gpio[i].gpio,",
          "                platform_gpio[i].config,",
          "                platform_gpio[i].default_state);",
          "}", ""]

    cycfg_h = [hdr, "#pragma once", "", '#include "cycfg_pins.h"', "",
               "void init_cycfg_all(void);", ""]
    cycfg_c = [hdr, '#include "cycfg.h"', "",
               "void init_cycfg_all(void)", "{",
               "    init_cycfg_pins();", "}", ""]
    return {
        "cycfg_pins.c": "\n".join(c),
        "cycfg_pins.h": "\n".join(pins_h),
        "cycfg_routing.h": "\n".join(routing),
        "cycfg.c": "\n".join(cycfg_c),
        "cycfg.h": "\n".join(cycfg_h),
    }


def main(argv):
    if len(argv) != 3:
        sys.stderr.write(__doc__.splitlines()[-2] + "\n")
        return 2
    design, out_dir = argv[1], argv[2]
    mpn, pins = parse_design(design)
    os.makedirs(out_dir, exist_ok=True)
    for name, text in sorted(generate(mpn, pins,
                                      os.path.basename(design)).items()):
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
