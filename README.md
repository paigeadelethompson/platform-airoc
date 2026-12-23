# PlatformIO development platform: `platform-airoc`

AIROC Bluetooth SoCs with PlatformIO only — no ModusToolbox, ChipLoad or
Wine.  `pio run` builds, `pio run -t upload` flashes over the HCI UART,
`pio debug` attaches over SWD.

Supported boards:

- `cyw20819` — CYW920819M2EVB-01 (256K on-chip flash)
- `cyw20820` — CYW920820M2EVB-01 (same die + PA, own baselib/BSP)
- `cyw20719` — CYW920719B2Q40EVB-01 (experimental, not hardware-tested)
- `cyw20721` — CYW920721M2EVK-02 (experimental, not hardware-tested)

Not supported: CYW20835/20706/20736 (external serial flash / RAM load,
different layout), CYW555xx/CYW430xx (different stack/download model),
CYW55513/CYW55913 (CAT5 PDL parts, not BTSDK), CYW20829 (SWD download).

## Project

```ini
[env:cyw20819]
platform = symlink:///path/to/platform-airoc
board = cyw20819
framework = airoc-btsdk
upload_port = /dev/cuaU0
```

Application sources go in `src/` (`*.c`, `COMPONENT_btstack_v1/*.c`,
`generated/*.c`); see `examples/hello-sensor/`.  The BTSDK (baselib,
BSP, btstack, libraries, tools) is downloaded by PlatformIO as platform
packages pinned in `platform.json` — nothing to fetch by hand.

Pin definitions: the BSP package provides the EVB pin map
(`wiced_platform.h`).  ModusToolbox generates the platform pin arrays
from `design.modus`; here `builder/pins/platform_pins.c` provides them
from the BSP pin macros.  Override with
`custom_airoc_platform_pins = <path>` or `= none` (provide your own
definitions in `src/`).  For custom hardware, put overrides in
`src/airoc_pins.h` (force-included by the builder; rename via
`custom_airoc_pins`).  SWD pins come from the device table, not this
file.

Useful options: `custom_airoc_app_name`, `custom_airoc_dev_name`,
`custom_airoc_bdaddr`, `custom_airoc_sources`,
`custom_airoc_linker_script`, `custom_airoc_mtb_shared` (use an existing
ModusToolbox `mtb_shared` tree instead of packages),
`custom_upload_image` (flash a prebuilt HEX), `custom_upload_args`
(extra flasher options, e.g. `--reset-method prompt`, `--no-erase`).

## SDK versions

Default pins are BTSDK release tags (baselib/ble `release-v4.8.0`, BSP
`latest-v4.X`, btstack `release-v5.0.6`, …) in `platform.json`.  Pin a
different SDK version per project with `platform_packages`:

```ini
platform_packages =
  framework-airoc-20819a1 @ https://github.com/Infineon/20819A1.git#release-v4.6.2
  framework-airoc-btsdk-ble @ https://github.com/cypresssemiconductorco/btsdk-ble.git#release-v4.6.2
```

Pin the whole set (baselib, BSP, common, include, btstack, ble, tools)
to matching release tags; mixing majors is untested.  Available tags
include `release-v4.8.0`, `v4.6.2`, `v4.4.2`, `v4.2.1`, `v3.3.0` on the
baselib repos (check each repo; not every package has every tag).

## Upload: recovery reset is not optional

Download mode is entered only when chip CTS is low as RST_N de-asserts.
The uploader does this itself: strap CTS low (host RTS), pulse RST_N via
KitProg3 SRST (OpenOCD), release CTS, one HCI Reset at 115200 autobaud,
load minidriver, switch to 3 Mbaud with flow control, chip erase
(default; `--no-erase` preserves SS/VS), write, VerifyCRC + readback,
`LAUNCH_RAM 0` with CTS released so the app boots.

If OpenOCD SRST is unavailable, `custom_upload_args = --reset-method
prompt` and use the board buttons when prompted (hold Recovery, tap
Reset, release Recovery).  `--reset-method none` if already in recovery.

## Debug: attach only

SWD does not exist at reset: P02/P03 are GPIOs until a running
`ENABLE_DEBUG=1` app muxes them and parks in the
`spar_debug_continue` busy-wait.  So:

```sh
pio run -e cyw20819-debug -t upload   ; build_type = debug: -Og + ENABLE_DEBUG
pio debug -e cyw20819-debug           ; attach, halt, spar_debug_continue=1
```

No reset, no load, no restart (reset the board and re-attach).  Only 2
hardware breakpoints (XIP).  Switches: CYW920819M2EVB-01 SW8 POS_2/ON
routes P2/P3 to J13, SW15 selects onboard KitProg3 vs external probe;
CYW920819EVB-02 SW9 OFF for the debugger.

## Notes

- FreeBSD: HCI UART is `/dev/cuaU*` (KitProg3); `dialer` group for access.
- KitProg3 flow control must be enabled for 3 Mbaud download
  (`fw-loader --set-kp3-flow-control` in ModusToolbox terms).
- `tools/cyw_hci.py` is the platform-internal upload tool invoked by
  the upload target; `tools/minidrivers/` + `tools/btp/` are the
  official Infineon images/configs it and the builder rely on.
