# PlatformIO development platform: `platform-airoc`

Upload support for Infineon AIROC **CYW20819 / CYW20820** Bluetooth SoCs over
the HCI UART. No ModusToolbox, ChipLoad or Wine required.

This repository is a **PlatformIO development platform**, not a PlatformIO
project. There is no `platformio.ini` at the root; consuming projects reference
this platform from their own `platformio.ini`.

Supported boards:

- `cyw20819` - CYW920819M2EVB-01
- `cyw20820` - CYW920820M2EVB-01

The CYW20829 (CYW920829M2EVK-02) uses a different, SWD-based download path and
is not supported by this platform.

## Install

Use it directly from a local checkout:

```ini
[env:cyw20819]
platform = symlink:///home/platform-cyw208xx
board = cyw20819
upload_port = /dev/cuaU0
custom_upload_image = firmware/app.hex
```

Or copy/symlink the directory into `~/.platformio/platforms/platform-airoc`.

`custom_upload_image` may be relative to the project directory or absolute.
`custom_upload_args` is appended to the flasher command line (for example
`--minidriver tools/minidrivers/...hex`).

## Usage

```sh
pio run -t upload
```

The platform defines only an `upload` target; it does not compile firmware.

## Bundled flasher

`tools/cyw_hci.py` can also be used directly:

```sh
python3 tools/cyw_hci.py probe
python3 tools/cyw_hci.py backup --output backup.bin
python3 tools/cyw_hci.py erase
python3 tools/cyw_hci.py flash --image app.hex
python3 tools/cyw_hci.py restore --image backup.bin
python3 tools/cyw_hci.py reset
```

`tools/minidrivers/` and `tools/btp/` contain the official Infineon
patchram/minidriver images and download configurations for the CYW20xxx
family, extracted from ModusToolbox Programming Tools.

## How it works

The CYW208xx is programmed over its HCI UART:

1. Enter download mode (`HCI_DOWNLOAD_MINIDRIVER`, `0xFC2E`).
2. Load the AIROC minidriver into RAM and launch it (`0x270400`).
3. Optionally chip erase (`0xFFCE` with a 4-byte address).
4. Program with `HCI_WRITE_RAM` (`0xFC4C`); the minidriver erases each flash
   sector before writing to it for the first time.
5. Verify with `HCI_READ_RAM` (`0xFC4D`).

The official minidriver is required: the minidriver in the public GitHub SDK
repo is a different build and deadlocks on chip erase.

## Notes

- On FreeBSD the HCI UART appears as `/dev/cuaU*` (KitProg3). Add your user to
  the `dialer` group or adjust permissions.
- `LAUNCH_RAM` reboot is rejected on CYW20819/20820, so the device stays in
  download mode after flashing until `cyw_hci.py reset` or a board reset.
- Recovery: hold CTS low during reset (recovery button SW1 + reset SW2 on the
  EVB) if the firmware is bricked.
