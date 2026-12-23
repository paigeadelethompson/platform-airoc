#!/usr/bin/env python3
"""
cyw_hci.py - native HCI-UART flasher for AIROC CYW20xxx Bluetooth SoCs.

Replaces ModusToolbox/ChipLoad. Works on FreeBSD, Linux and macOS.

Download model (AIROC HCI Firmware Download, 002-32056; HCI UART Control
Protocol, 002-16618): the chip only enters autobaud/download mode when its
HCI CTS pin is LOW as RST_N de-asserts.  There is no way to talk a running
application into download mode with vendor opcodes, and probing baud rates
mangles the autobaud lock.  So every operation here starts with a real
recovery reset:

  1. Open the UART at 115200 with host RTS asserted (chip CTS low).
  2. Toggle RST_N (OpenOCD SRST via KitProg3 CMSIS-DAP by default, DTR, or
     the board's recovery+reset buttons when prompted).
  3. Release RTS (chip CTS high) so flow control can work.
  4. One HCI Reset at 115200 -- the only rate autobaud syncs reliably.
  5. DOWNLOAD_MINIDRIVER, load + launch the minidriver, UPDATE_BAUDRATE
     to 3 Mbaud, chip erase, WRITE_RAM sections, VerifyCRC, LAUNCH_RAM 0.
"""
import argparse
import binascii
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import time

try:
    import serial
except ImportError:  # pragma: no cover
    sys.exit("pyserial is required: python3 -m pip install pyserial")

# HCI opcodes
HCI_RESET = 0x0C03
HCI_READ_BD_ADDR = 0x1009
HCI_UPDATE_BAUDRATE = 0xFC18
HCI_DOWNLOAD_MINIDRIVER = 0xFC2E
HCI_WRITE_RAM = 0xFC4C
HCI_READ_RAM = 0xFC4D
HCI_LAUNCH_RAM = 0xFC4E
HCI_VERIFY_CRC = 0xFCCC
HCI_CHIP_ERASE = 0xFFCE

AUTOBAUD_RATE = 115200          # only rate the ROM autobaud syncs reliably
DOWNLOAD_RATE = 3000000         # minidriver rate after UPDATE_BAUDRATE
DEFAULT_BASE = 0x500000         # on-chip flash base (20819/20820/20719/20721)
DEFAULT_SIZE = 0x40000
DEFAULT_CHUNK = 240             # .btp DLMaxWriteSize
SECTOR_SIZE = 4096              # .btp "Serial Flash (4K pages)"
ERASE_ALL = 0xFCBEEEEF

# Deadlines (seconds).  Documented maxima: reset/baud ~100 ms,
# WRITE/LAUNCH ~200 ms, erase/CRC ~300 ms plus sector erase time.
T_RESET = 1.0
T_CMD = 2.0
T_WRITE = 5.0                   # first write into a sector erases it
T_READ = 2.0
T_ERASE = 30.0
T_CRC = 10.0


def log(msg):
    print(msg, flush=True)


class HciError(Exception):
    pass


class HciPort:
    """One HCI UART.  Flow control is off while we drive RTS as the CTS
    strap, then enabled for the 3 Mbaud minidriver phase."""

    def __init__(self, port, baud=AUTOBAUD_RATE):
        self.port = port
        try:
            self.ser = serial.Serial(port, baud, timeout=0.05,
                                     rtscts=False, dsrdtr=False)
        except serial.SerialException as e:
            if e.errno == 13 or "Permission denied" in str(e):
                raise HciError("permission denied opening %s - add your user "
                               "to the 'dialer' group (FreeBSD) or run with "
                               "sudo" % port)
            raise HciError("cannot open %s: %s" % (port, e))
        self._rxbuf = bytearray()
        self.ser.reset_input_buffer()

    def close(self):
        try:
            # Never leave the strap asserted: a later reset would put the
            # chip back in recovery instead of booting the application.
            self.ser.rts = False
            self.ser.dtr = False
        except Exception:
            pass
        try:
            self.ser.close()
        except Exception:
            pass

    # -- strap / reset lines ------------------------------------------------
    def strap_cts_low(self):
        """Host RTS asserted -> chip CTS low (recovery strap)."""
        self.ser.rtscts = False
        self.ser.rts = True

    def release_cts(self, flow_control=True):
        self.ser.rts = False
        if flow_control:
            try:
                self.ser.rtscts = True
            except Exception:
                pass

    # -- low level ----------------------------------------------------------
    def send(self, opcode, payload=b""):
        pkt = bytes([0x01]) + struct.pack("<H", opcode) + bytes([len(payload)]) + payload
        self.ser.write(pkt)
        self.ser.flush()

    def _fill(self, deadline):
        self.ser.timeout = max(0.01, min(0.1, deadline - time.time()))
        chunk = self.ser.read(256)
        if chunk:
            self._rxbuf += chunk
            return True
        return False

    def wait_cmd_complete(self, opcode, timeout=T_CMD):
        """Return (status, params) or None.  Resynchronises by scanning for
        the 04 0E event header, so a dropped/garbage byte (boot banner,
        partial event) cannot desync the parser permanently."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            # Find header.
            idx = self._rxbuf.find(b"\x04\x0e")
            if idx < 0:
                # Keep a trailing 0x04: it may be half of the next header.
                keep = 1 if self._rxbuf.endswith(b"\x04") else 0
                del self._rxbuf[:len(self._rxbuf) - keep]
                self._fill(deadline)
                continue
            if idx:
                del self._rxbuf[:idx]
            if len(self._rxbuf) < 3:
                self._fill(deadline)
                continue
            plen = self._rxbuf[2]
            if plen < 3:
                del self._rxbuf[:2]     # bogus header, resync past it
                continue
            if len(self._rxbuf) < 3 + plen:
                if not self._fill(deadline) and time.time() >= deadline:
                    return None
                continue
            body = bytes(self._rxbuf[3:3 + plen])
            del self._rxbuf[:3 + plen]
            if body[0] != 0x01:         # num HCI command packets
                continue
            ev_opcode = body[1] | (body[2] << 8)
            if ev_opcode != opcode:
                continue                # unrelated/late event; keep waiting
            status = body[3] if len(body) > 3 else 0xFF
            return status, body[4:]
        return None

    def command(self, opcode, payload=b"", timeout=T_CMD, required=True):
        self.send(opcode, payload)
        res = self.wait_cmd_complete(opcode, timeout)
        if res is None:
            if required:
                raise HciError("no response to HCI command 0x%04X" % opcode)
            return None
        status, params = res
        if required and status != 0:
            raise HciError("HCI command 0x%04X failed, status 0x%02X"
                           % (opcode, status))
        return status, params

    # -- protocol -----------------------------------------------------------
    def reset(self, required=True):
        return self.command(HCI_RESET, timeout=T_RESET, required=required)

    def write_ram(self, addr, data, timeout=T_WRITE):
        self.command(HCI_WRITE_RAM, struct.pack("<I", addr) + data,
                     timeout=timeout)

    def read_ram(self, addr, length, timeout=T_READ):
        if length > 255:
            raise ValueError("READ_RAM length is one byte (max 255)")
        status, params = self.command(HCI_READ_RAM,
                                      struct.pack("<IB", addr, length),
                                      timeout=timeout)
        if status != 0 or len(params) < length:
            raise HciError("READ_RAM 0x%08X failed (status 0x%02X)"
                           % (addr, status))
        return params[:length]

    def launch(self, addr, required=True):
        return self.command(HCI_LAUNCH_RAM, struct.pack("<I", addr),
                            timeout=T_CMD, required=required)

    def chip_erase(self, addr=ERASE_ALL, timeout=T_ERASE):
        return self.command(HCI_CHIP_ERASE, struct.pack("<I", addr),
                            timeout=timeout, required=False)

    def verify_crc(self, addr, length, timeout=T_CRC):
        """Minidriver VerifyCRC (0xFCCC): returns device CRC-32 or None."""
        res = self.command(HCI_VERIFY_CRC, struct.pack("<II", addr, length),
                           timeout=timeout, required=False)
        if not res or res[0] != 0 or len(res[1]) < 4:
            return None
        return struct.unpack("<I", res[1][:4])[0]

    def update_baudrate(self, rate):
        # 01 18 FC 06 00 00 <rate LE32>; ack arrives at the old rate.
        self.command(HCI_UPDATE_BAUDRATE, bytes([0, 0]) + struct.pack("<I", rate),
                     timeout=T_CMD, required=False)
        self.ser.baudrate = rate
        time.sleep(0.1)
        self._rxbuf.clear()
        self.ser.reset_input_buffer()


# -- recovery reset ----------------------------------------------------------
def _openocd_srst_pulse():
    """Toggle RST_N through KitProg3 CMSIS-DAP SRST.  No target is created:
    SWD is not muxed at reset on these parts and must not be probed."""
    exe = shutil.which("openocd")
    if not exe:
        return False
    cmd = [exe, "-f", "interface/cmsis-dap.cfg",
           "-c", "transport select swd",
           "-c", "adapter speed 1000",
           "-c", "reset_config srst_only srst_open_drain",
           "-c", "init",
           "-c", "adapter assert srst", "-c", "sleep 100",
           "-c", "adapter deassert srst", "-c", "shutdown"]
    log("  reset: " + " ".join(cmd))
    return subprocess.run(cmd).returncode == 0


def recovery_reset(h, method):
    """CTS low, pulse RST_N, CTS high.  Returns True if a host-controlled
    reset was actually pulsed."""
    h.strap_cts_low()
    time.sleep(0.05)
    pulsed = False
    if method == "openocd":
        pulsed = _openocd_srst_pulse()
        if not pulsed:
            log("  openocd SRST pulse failed/unavailable; falling back to "
                "the board buttons")
    elif method == "dtr":
        # Some bridges wire DTR to RST_N.  Opt-in only: on KitProg3 EVBs
        # DTR is not the reset line (DLDTRReset=0 in the .btp).
        h.ser.dtr = True
        time.sleep(0.1)
        h.ser.dtr = False
        pulsed = True
    elif method == "none":
        pulsed = True       # caller asserts the chip is already in recovery
    if not pulsed:
        if sys.stdin.isatty():
            log("  Put the board in recovery now: hold the Recovery button, "
                "press+release Reset, release Recovery.")
            try:
                input("  Press Enter when done... ")
            except EOFError:
                pass
            pulsed = True
        else:
            h.release_cts(flow_control=False)
            raise HciError(
                "cannot pulse RST_N from the host (no openocd?) and stdin "
                "is not a terminal.  Hold Recovery, tap Reset, release "
                "Recovery, then re-run with --reset-method none.")
    time.sleep(0.1)         # DLPostResetDelay_ms
    h.release_cts(flow_control=False)
    h._rxbuf.clear()
    h.ser.reset_input_buffer()
    return pulsed


def enter_minidriver(h, args):
    """Recovery reset -> autobaud handshake -> minidriver at 3 Mbaud.
    A retry is a fresh recovery reset, never baud probing."""
    last = None
    for attempt in range(1, args.retries + 1):
        try:
            if h.ser.baudrate != AUTOBAUD_RATE:
                h.ser.baudrate = AUTOBAUD_RATE
            recovery_reset(h, args.reset_method)
            r = h.reset(required=False)
            if not r or r[0] != 0:
                raise HciError("no autobaud HCI Reset response at %d baud "
                               "(chip not in recovery?)" % AUTOBAUD_RATE)
            log("  recovery handshake at %d ok" % AUTOBAUD_RATE)
            # No ack is normal for DOWNLOAD_MINIDRIVER in autobaud mode.
            h.command(HCI_DOWNLOAD_MINIDRIVER, timeout=T_CMD, required=False)
            load_minidriver(h, args.minidriver)
            if not args.no_baud_switch:
                h.update_baudrate(DOWNLOAD_RATE)
                h.release_cts(flow_control=not args.no_flow_control)
                h.read_ram(DEFAULT_BASE, 16)   # proves the switch worked
                log("  minidriver running at %d baud" % DOWNLOAD_RATE)
            else:
                h.release_cts(flow_control=not args.no_flow_control)
                log("  minidriver running at %d baud" % AUTOBAUD_RATE)
            return
        except HciError as e:
            last = e
            log("  attempt %d/%d failed: %s" % (attempt, args.retries, e))
    raise HciError("could not enter download mode: %s" % last)


def open_minidriver(args):
    h = HciPort(args.port, AUTOBAUD_RATE)
    try:
        enter_minidriver(h, args)
    except Exception:
        h.close()
        raise
    return h


# -- Intel HEX ---------------------------------------------------------------
def parse_ihex(path):
    """Return (blocks, launch); blocks are contiguous (address, bytes)."""
    base = 0
    records = []
    launch = None
    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line.startswith(":"):
                continue
            raw = bytes.fromhex(line[1:])
            if len(raw) < 5:
                raise ValueError("short Intel HEX record: %r" % line)
            count, addr, rtype = raw[0], (raw[1] << 8) | raw[2], raw[3]
            data = raw[4:4 + count]
            if len(data) != count:
                raise ValueError("truncated Intel HEX record: %r" % line)
            if rtype == 0x00:
                records.append((base + addr, data))
            elif rtype == 0x01:
                break
            elif rtype == 0x02:
                base = ((data[0] << 8) | data[1]) << 4
            elif rtype == 0x03:
                launch = ((data[0] << 8) | data[1]) << 4 | ((data[2] << 8) | data[3])
            elif rtype == 0x04:
                base = ((data[0] << 8) | data[1]) << 16
            elif rtype == 0x05:
                launch = int.from_bytes(data, "big")
            else:
                raise ValueError("unsupported Intel HEX record type %d" % rtype)
    blocks = []
    for addr, data in sorted(records):
        if blocks and addr == blocks[-1][0] + len(blocks[-1][1]):
            blocks[-1] = (blocks[-1][0], blocks[-1][1] + data)
        elif blocks and addr < blocks[-1][0] + len(blocks[-1][1]):
            raise ValueError("overlapping Intel HEX records at 0x%08X" % addr)
        else:
            blocks.append((addr, data))
    return blocks, launch


def load_minidriver(h, path):
    blocks, launch = parse_ihex(path)
    if launch is not None:
        launch &= ~1            # Thumb bit: LAUNCH_RAM wants the even address
    else:
        launch = blocks[0][0]
    total = sum(len(d) for _, d in blocks)
    log("  minidriver %s: %d bytes, launch 0x%08X"
        % (os.path.basename(path), total, launch))
    for addr, data in blocks:
        for off in range(0, len(data), DEFAULT_CHUNK):
            h.write_ram(addr + off, data[off:off + DEFAULT_CHUNK])
    st, _ = h.launch(launch)
    if st != 0:
        raise HciError("LAUNCH_RAM(minidriver) failed: status 0x%02X" % st)
    time.sleep(0.2)


# -- programming -------------------------------------------------------------
def read_range(h, base, size, chunk=DEFAULT_CHUNK):
    out = bytearray()
    bad = []
    t0 = time.time()
    for off in range(0, size, chunk):
        n = min(chunk, size - off)
        addr = base + off
        data = None
        for _attempt in range(3):
            try:
                data = h.read_ram(addr, n)
                break
            except HciError:
                time.sleep(0.05)
        if data is None:
            bad.append(addr)
            data = b"\xff" * n
        out += data
        if off % (chunk * 64) == 0:
            log("    read 0x%06X  %.1fs" % (addr, time.time() - t0))
    return out, bad


def read_chunked(h, addr, length, chunk=DEFAULT_CHUNK):
    out = b""
    while length:
        n = min(length, chunk)
        out += h.read_ram(addr + len(out), n)
        length -= n
    return out


def program_blocks(h, blocks, preserve):
    """Write each block once, in order.  The minidriver erases a 4K sector
    on the first write into it, so with preserve (no chip erase) the whole
    touched sector is read first and written back in one pass; without
    preserve the image bytes are written exactly once and neighbours in
    partially-covered sectors are erased -- only safe after chip erase."""
    total = sum(len(d) for _, d in blocks)
    done = 0
    next_report = 0
    for addr, data in blocks:
        pos = 0
        while pos < len(data):
            cur = addr + pos
            sector = cur & ~(SECTOR_SIZE - 1)
            off = cur - sector
            n = min(len(data) - pos, SECTOR_SIZE - off)
            if preserve:
                try:
                    existing = read_chunked(h, sector, SECTOR_SIZE)
                except HciError:
                    existing = b"\xff" * SECTOR_SIZE
                payload = existing[:off] + data[pos:pos + n] + existing[off + n:]
                start = sector
            else:
                payload = data[pos:pos + n]
                start = cur
            for o in range(0, len(payload), DEFAULT_CHUNK):
                h.write_ram(start + o, payload[o:o + DEFAULT_CHUNK])
            pos += n
            done += n
            if done >= next_report:
                log("    programmed %d/%d bytes" % (done, total))
                next_report += 64 * 1024


def verify_blocks(h, blocks):
    """VerifyCRC per block; on CRC mismatch/absence, READ_RAM readback is
    the arbiter (CRC polynomial/byte-order differences must not fail a
    good flash, and a real mismatch must not pass)."""
    bad = []
    for addr, data in blocks:
        dev_crc = h.verify_crc(addr, len(data))
        host_crc = binascii.crc32(data) & 0xFFFFFFFF
        if dev_crc is not None and dev_crc == host_crc:
            log("    CRC ok 0x%08X+%d (0x%08X)" % (addr, len(data), dev_crc))
            continue
        if dev_crc is not None:
            log("    CRC mismatch 0x%08X: device 0x%08X host 0x%08X; "
                "confirming by readback" % (addr, dev_crc, host_crc))
        else:
            log("    VerifyCRC unavailable 0x%08X; verifying by readback" % addr)
        for off in range(0, len(data), DEFAULT_CHUNK):
            exp = data[off:off + DEFAULT_CHUNK]
            try:
                got = h.read_ram(addr + off, len(exp))
            except HciError:
                got = b""
            if got != exp:
                bad.append(addr + off)
    return bad


def reboot_to_app(h):
    """LAUNCH_RAM 0x00000000 (ChipLoad -LAUNCHADDRESS) with CTS released,
    so the ROM boots flash instead of re-entering recovery."""
    h.release_cts(flow_control=False)
    r = h.launch(0x00000000, required=False)
    if r and r[0] == 0:
        log("  rebooting into application")
        return True
    log("  LAUNCH_RAM(0) not accepted (%r); press Reset (CTS released) "
        "to boot the application" % (r,))
    return False


def flash_blocks(args, blocks):
    h = open_minidriver(args)
    try:
        preserve = not args.erase
        if args.erase:
            log("  chip erase")
            r = h.chip_erase(timeout=args.erase_timeout)
            if not r or r[0] != 0:
                raise HciError("chip erase failed: %r" % (r,))
            log("  erase ok")
        log("  programming%s" % (" (preserving untouched sector bytes)"
                                 if preserve else ""))
        program_blocks(h, blocks, preserve=preserve)
        if args.verify:
            log("  verifying")
            bad = verify_blocks(h, blocks)
            if bad:
                log("  VERIFY FAILED at: "
                    + " ".join("0x%08X" % b for b in bad[:10]))
                return 1
            log("  verify ok")
        reboot_to_app(h)
        return 0
    finally:
        h.close()


# -- commands ----------------------------------------------------------------
def do_probe(args):
    """Recovery handshake only.  Deliberately no baud probing: that is
    what wedges autobaud.  Leaves the chip in recovery/minidriver-free
    state; reset the board to boot the app."""
    h = HciPort(args.port, AUTOBAUD_RATE)
    try:
        recovery_reset(h, args.reset_method)
        r = h.reset(required=False)
        if not r or r[0] != 0:
            log("no autobaud response on %s" % args.port)
            return 1
        log("autobaud recovery handshake ok on %s at %d baud"
            % (args.port, AUTOBAUD_RATE))
        return 0
    finally:
        h.close()


def do_backup(args):
    h = open_minidriver(args)
    try:
        log("  backing up 0x%08X..0x%08X" % (args.base, args.base + args.size))
        data, bad = read_range(h, args.base, args.size)
        with open(args.output, "wb") as f:
            f.write(data)
        log("  saved %s (%d bytes, %d bad chunks, sha256 %s)"
            % (args.output, len(data), len(bad),
               hashlib.sha256(data).hexdigest()))
        reboot_to_app(h)
        return 1 if bad else 0
    finally:
        h.close()


def do_erase(args):
    h = open_minidriver(args)
    try:
        log("  chip erase (0xFFCE, %08X)" % args.erase_addr)
        r = h.chip_erase(args.erase_addr, timeout=args.erase_timeout)
        if r is None:
            log("  no response: erase did not complete")
            return 1
        log("  erase status: 0x%02X" % r[0])
        return 0 if r[0] == 0 else 1
    finally:
        h.close()


def do_reset(args):
    """Boot the application: CTS released, pulse RST_N."""
    h = HciPort(args.port, AUTOBAUD_RATE)
    try:
        h.release_cts(flow_control=False)
        if args.reset_method == "dtr":
            h.ser.dtr = True
            time.sleep(0.1)
            h.ser.dtr = False
            return 0
        if _openocd_srst_pulse():
            return 0
        log("openocd SRST unavailable; press the board Reset button "
            "(do not hold Recovery)")
        return 1
    finally:
        h.close()


def do_flash(args):
    blocks, launch = parse_ihex(args.image)
    total = sum(len(d) for _, d in blocks)
    log("image %s: %d bytes in %d blocks, launch %s"
        % (args.image, total, len(blocks),
           hex(launch) if launch is not None else "n/a"))
    return flash_blocks(args, blocks)


def do_restore(args):
    with open(args.image, "rb") as f:
        data = f.read()
    log("restoring %s: %d bytes at 0x%08X" % (args.image, len(data), args.base))
    return flash_blocks(args, [(args.base, data)])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=os.environ.get("UPLOAD_PORT", "/dev/cuaU0"))
    ap.add_argument("--minidriver", default=os.environ.get(
        "CYW_MINIDRIVER",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "minidrivers",
                     "minidriver-20819A1-uart-patchram.hex")))
    ap.add_argument("--base", type=lambda x: int(x, 0), default=DEFAULT_BASE)
    ap.add_argument("--size", type=lambda x: int(x, 0), default=DEFAULT_SIZE)
    ap.add_argument("--erase-addr", type=lambda x: int(x, 0), default=ERASE_ALL)
    ap.add_argument("--reset-method", choices=["openocd", "dtr", "prompt", "none"],
                    default="openocd",
                    help="how to pulse RST_N during recovery "
                         "(openocd=KitProg3 SRST, prompt=board buttons, "
                         "none=already in recovery)")
    ap.add_argument("--retries", type=int, default=2,
                    help="recovery attempts; each is a fresh recovery reset")
    ap.add_argument("--no-flow-control", action="store_true",
                    help="do not enable RTS/CTS flow control at 3 Mbaud")
    ap.add_argument("--no-baud-switch", action="store_true",
                    help="stay at 115200 after loading the minidriver (slow)")
    ap.add_argument("--erase-timeout", type=float, default=T_ERASE)

    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="recovery-reset + autobaud handshake check")
    p.set_defaults(func=do_probe)

    p = sub.add_parser("backup", help="read on-chip flash to a file")
    p.add_argument("--output", required=True)
    p.set_defaults(func=do_backup)

    p = sub.add_parser("erase", help="chip erase via minidriver")
    p.set_defaults(func=do_erase)

    p = sub.add_parser("reset", help="reset into the application (CTS released)")
    p.set_defaults(func=do_reset)

    for name, func, helptext in (
            ("flash", do_flash, "write an Intel HEX image (chip erase default)"),
            ("restore", do_restore, "write a raw binary at --base")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--image", required=True)
        p.add_argument("--erase", action="store_true", default=True,
                       help="chip erase before programming (default, "
                            "matches ModusToolbox make program)")
        p.add_argument("--no-erase", dest="erase", action="store_false",
                       help="keep SS/VS/config; preserve untouched bytes "
                            "in partially-written 4K sectors")
        p.add_argument("--verify", action="store_true", default=True)
        p.add_argument("--no-verify", dest="verify", action="store_false")
        p.set_defaults(func=func)

    args = ap.parse_args()
    try:
        return args.func(args)
    except HciError as e:
        log("ERROR: %s" % e)
        return 1
    except serial.SerialException as e:
        log("SERIAL ERROR: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
