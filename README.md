# PlatformIO development platform: `platform-airoc`

AIROC Bluetooth SoCs with PlatformIO only — no ModusToolbox, ChipLoad or
Wine.  `pio run` builds, `pio run -t upload` flashes over the HCI UART,
`pio debug` attaches over SWD.

Supported boards (BTSDK embedded-Bluetooth firmware, HCI-UART download):

| Board | Chip | Download | Status |
|---|---|---|---|
| `cyw20819` | CYW20819A1 | on-chip flash | build-verified 2026-12-23 |
| `cyw20820` | CYW20820A1 | on-chip flash | build-verified |
| `cyw20719` | CYW20719B2 | on-chip flash | build-verified, not hardware-tested |
| `cyw20721` | CYW20721B2 | on-chip flash | build-verified, not hardware-tested |
| `cyw20835` | CYW20835B1 | external SFLASH | build-verified, not hardware-tested |
| `cyw20706` | CYW20706A2 | external SFLASH | wired up, not build-verified: baselib is BTSDK 4.9-era with the old `application_setup` entry; current BTSDK apps do not link unmodified |
| `cyw20735` | CYW20735B1 | external SFLASH | wired up, not build-verified: baselib frozen at BTSDK 3.3.0, current btsdk-common/app code does not compile against it |
| `cyw20736` | CYW20736A1 | external SFLASH/EEPROM | wired up, not build-verified (60 KB RAM LE-only part) |
| `cyw20739` | CYW20739B2 | on-chip flash | wired up, not build-verified: baselib frozen at BTSDK 3.1.0 |
| `cyw43012` | CYW43012C0 | RAM (no flash on kit) | wired up, not build-verified: embedded-BT only, Wi-Fi is host-driver (WHD) territory; current apps use BSP macros this BSP does not provide |

Build-verified = [airoc-hello-sensor](https://github.com/paigeadelethompson/airoc-hello-sensor) (Infineon hello-sensor app)
builds and produces a download HEX in this repo's test VM.  No board
except 20819/20820 has been flash/debug tested on hardware.

### Rest of the AIROC portfolio

Not BTSDK firmware targets, so no board here — documented so nobody
has to re-derive it:

- **CYW20829** — PDL/HAL MCU (dual Cortex-M33, `mtb-pdl-cat1`/`cat5` per
  Infineon doc set, SWD/OpenOCD program), not BTSDK.  Needs a
  separate PDL framework.
- **CYW55513 / CYW55913** — CAT5 PDL/HAL connected MCUs
  (`mtb-pdl-cat5`, ThreadX, ChipLoad UART program).  Separate
  `airoc-cat5` framework, not BTSDK.
- **CYW55572** — BTSDK embedded-BT (baselib `55572A1`, btstack_v3,
  Cortex-M33) + WHD host Wi-Fi.  Packages are declared in
  `platform.json`; no board yet because btstack_v3 apps and the
  RAM/flash BTP split are untested here.  CYW55573: no public
  baselib/BSP repo, host-driver only in practice.
- **CYW4343/43438/43455/4373, CYW89530** — host-driver only: the
  host MCU downloads closed Wi-Fi firmware over SDIO/PCIe/OCI and a
  `.hcd` BT patch over HCI.  There is no user firmware to build for
  the radio chip.  CYW989530 is an eval-kit-style name, not a chip;
  no public BSP.

## Project

```ini
[env:cyw20819]
platform = symlink:///path/to/platform-airoc
board = cyw20819
framework = airoc-btsdk
upload_port = /dev/cuaU0
```

Application sources go in `src/` (`*.c`, `COMPONENT_btstack_v1/*.c`,
`generated/*.c`); see [airoc-hello-sensor](https://github.com/paigeadelethompson/airoc-hello-sensor).  For a Bluetooth
Classic (+LE) controller/adapter sample see
[airoc-bt-classic-usb-adapter](https://github.com/paigeadelethompson/airoc-bt-classic-usb-adapter) (controller
firmware for 20819/20820 plus the PSoC 5LP USB HCI bridge below;
20819/20820/20829 have no native USB device peripheral, so the
EVB's PSoC 5LP provides the USB HCI class device -- README there
has the details and the FreeBSD ng_ubt story).  The BTSDK (baselib,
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

## PSoC 5LP board (`board = psoc5lp`)

The CYW20819/CYW20820 EVBs (CYW9BTM2BASE2 baseboard) carry a
PSoC 5LP (CY8C5868LTI-LP039) running the stock KitProg3 programmer
firmware.  `board = psoc5lp` / `framework = psoc5lp` builds
firmware for that chip in place on the EVB -- no separate PSoC
board or programmer; flash/restore go through the EVB's own USB
bootloader (fw-loader).  KitProg3 is only the stock firmware being
replaced/restored.

Build tooling and pin mapping live here in the platform, not in
projects:

- `builder/psoc5lp/` -- startup, linker script, and
  `make_cyacd.py` (bootloadable .cyacd generation with
  bootloader-overlap refusal; unit tests beside it).  The
  framework post-build invokes it when
  `custom_psoc5lp_stock_cyacd = <stock kitprog3.cyacd>` or
  `custom_psoc5lp_silicon_id = <id>` is set.  Bootloadable
  placement options: `custom_psoc5lp_app_offset` /
  `custom_psoc5lp_app_max_len` (256-byte row multiples; the EVB
  app1 slot is `0x3200` / `0x1E600`, bootloader rows 0-49).
- `builder/pins/psoc5lp_cyw9btm2base2.json` -- pin definition for
  the baseboard wiring (HCI/PUART, RST_N, SWD, SW5, LEDs, USB),
  sources cited in the file.  `builder/pins/gen_psoc5lp_pins.py`
  generates `psoc5lp_pins.h` into the build dir; firmware just
  `#include "psoc5lp_pins.h"`.  Override per project with
  `custom_psoc5lp_pins = <path to pin definition .json>` (same
  schema), mirroring `custom_airoc_pins`.

Projects supply firmware sources + `platformio.ini` options only.
Hardware-unverified: bridge firmware builds for both EVBs, never
flashed/enumerated.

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
