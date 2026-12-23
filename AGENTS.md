# AGENTS.md

PlatformIO platform for AIROC CYW20819/20820 (+ experimental
CYW20719B2/20721B2).  PIO-native: `pio run`, `pio run -t upload`,
`pio debug`.  No user-facing scripts; `tools/cyw_hci.py` is internal,
invoked only by the upload target.  `tools/getlibs.py` is legacy for
mtb_shared projects, not the workflow.

## Layout
- `platform.json` — SDK packages (Infineon BTSDK GitHub repos, pinned
  release tags) + toolchain.  SDK version = `platform_packages` pinning.
- `builder/main.py` — SCons entry: program, post-build image, upload.
- `builder/frameworks/airoc-btsdk.py` — SDK resolution (packages, or
  `custom_airoc_mtb_shared`), defines, sources from project `src/`,
  libs, linker, CGS post-build action.  `build_type=debug` =>
  `-Og -DENABLE_DEBUG=1`; release `-Os`.
- `builder/devices.py` — device table (baselib/BSP/minidriver/flash
  layout/SWD pins).  Add a device only with real baselib+BSP+minidriver
  evidence; DS layout from the baselib `.btp`, never guessed.
- `boards/*.json` — upload + attach-only debug config.  No tbreak, no
  load/reset in debug: SWD is muxed by the running ENABLE_DEBUG app.
- `tools/openocd/*.cfg` — attach-only, no reset_config/SRST ever.
- `examples/hello-sensor/` — sample project (envs per board, pin file
  `src/airoc_pins.h` force-included via `custom_airoc_pins`).

## Invariants (do not regress)
- Flash: recovery reset (CTS low at RST_N de-assert) before autobaud;
  115200 only, never baud-probe; RTS released + flow control at 3M;
  chip erase default; 4K sector writes; VerifyCRC + readback arbiter;
  LAUNCH_RAM 0x00000000.  Retry = fresh recovery reset.
- Debug: attach to parked app, halt, `spar_debug_continue=1`.  Any
  reset unmuxes SWD.  2 hardware breakpoints.
- 20820 has its own baselib/BSP (CHIP=20819, CHIP_FOR_PATH=20820);
  never build it with 20819 defines/baselib.
- DS2 for 20819/20820 is 0x520A00 (.btp), not 0x540000.

## Verification
- No hardware in CI/VM: flash/debug paths are code-reviewed against
  002-32056/002-16618/002-20504, not hardware-verified.  Say so.
- Sample build: `pio run -d examples/hello-sensor -e cyw20819` after
  dropping app sources into `src/`.
