#!/usr/bin/env python3
"""
cyw_hci.py - native HCI-UART flasher for AIROC CYW208xx (CYW20819/CYW20820/...)

Replaces ModusToolbox/ChipLoad. Works on FreeBSD, Linux and macOS.

Protocol: AIROC HCI UART Control Protocol (002-16618).
"""
import argparse
import hashlib
import os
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
HCI_UPDATE_BAUDRATE = 0xFC18
HCI_DOWNLOAD_MINIDRIVER = 0xFC2E
HCI_WRITE_RAM = 0xFC4C
HCI_READ_RAM = 0xFC4D
HCI_LAUNCH_RAM = 0xFC4E
HCI_CHIP_ERASE = 0xFFCE

# Flash layout for CYW20819 (on-chip flash)
DEFAULT_BASE = 0x500000
DEFAULT_SIZE = 0x40000
DEFAULT_CHUNK = 240
ERASE_ALL = 0xFCBEEEEF

BAUD_CANDIDATES = [3000000, 921600, 1500000, 4000000]


def log(msg):
    print(msg, flush=True)


class HciError(Exception):
    pass


class HciPort:
    def __init__(self, port, baud):
        self.port = port
        self.baud = baud
        self.ser = serial.Serial(port, baud, timeout=0.05)
        self.ser.reset_input_buffer()

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    # -- low level ---------------------------------------------------------
    def _read_exact(self, n, timeout):
        deadline = time.time() + timeout
        buf = b""
        while len(buf) < n and time.time() < deadline:
            chunk = self.ser.read(n - len(buf))
            if chunk:
                buf += chunk
        return buf

    def send(self, opcode, payload=b""):
        pkt = bytes([0x01]) + struct.pack("<H", opcode) + bytes([len(payload)]) + payload
        self.ser.write(pkt)

    def wait_cmd_complete(self, opcode, timeout=1.0):
        """Return (status, params) for a Command Complete, or None on timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            hdr = self._read_exact(3, max(0.0, deadline - time.time()))
            if len(hdr) != 3:
                return None
            body = self._read_exact(hdr[2], max(0.0, deadline - time.time()))
            if len(body) != hdr[2]:
                return None
            if hdr[0] != 0x04 or hdr[1] != 0x0E or len(body) < 3:
                continue  # unrelated event
            if body[0] != 0x01:  # num hci command packets
                continue
            ev_opcode = body[1] | (body[2] << 8)
            if ev_opcode != opcode:
                continue
            status = body[3] if len(body) > 3 else 0xFF
            return status, body[4:]
        return None

    def command(self, opcode, payload=b"", timeout=1.0, required=True):
        self.send(opcode, payload)
        res = self.wait_cmd_complete(opcode, timeout)
        if res is None:
            if required:
                raise HciError("no response to HCI command 0x%04X" % opcode)
            return None
        status, params = res
        if required and status != 0:
            raise HciError("HCI command 0x%04X failed, status 0x%02X (see AIROC "
                           "HCI error codes)" % (opcode, status))
        return status, params

    # -- protocol ----------------------------------------------------------
    def reset(self, required=True):
        return self.command(HCI_RESET, timeout=0.5, required=required)

    def enter_download_mode(self):
        self.reset(required=False)
        # No response is normal in autobaud/recovery mode; proceed anyway.
        r = self.command(HCI_DOWNLOAD_MINIDRIVER, timeout=0.5, required=False)
        log("  download minidriver command: %s" %
            ("ok" if r and r[0] == 0 else "no response (autobaud mode, continuing)"))

    def write_ram(self, addr, data, timeout=20.0):
        self.command(HCI_WRITE_RAM, struct.pack("<I", addr) + data, timeout=timeout)

    def read_ram(self, addr, length, timeout=3.0):
        if length > 255:
            raise ValueError("READ_RAM length is one byte (max 255)")
        status, params = self.command(HCI_READ_RAM,
                                      struct.pack("<IB", addr, length), timeout=timeout)
        if status != 0 or len(params) < length:
            raise HciError("READ_RAM 0x%08X failed (status 0x%02X)" % (addr, status))
        return params[:length]

    def launch(self, addr, required=True):
        return self.command(HCI_LAUNCH_RAM, struct.pack("<I", addr),
                            timeout=1.0, required=required)

    def chip_erase(self, addr=ERASE_ALL, timeout=30.0):
        # Official AIROC command: opcode 0xFFCE with a 4-byte address.
        # 0xFCBEEEEF means "use the lowest valid non-volatile memory range".
        return self.command(HCI_CHIP_ERASE, struct.pack("<I", addr),
                            timeout=timeout, required=False)


# -- Intel HEX -------------------------------------------------------------
def parse_ihex(path):
    """Return (blocks, launch) where blocks are (address, bytes), contiguous."""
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
    for addr, data in records:
        if blocks and addr == blocks[-1][0] + len(blocks[-1][1]):
            blocks[-1] = (blocks[-1][0], blocks[-1][1] + data)
        else:
            blocks.append((addr, data))
    return blocks, launch


def read_bin(path):
    with open(path, "rb") as f:
        return f.read()


# -- operations ------------------------------------------------------------
def detect_baud(port, candidates):
    for baud in candidates:
        try:
            h = HciPort(port, baud)
        except serial.SerialException as e:
            if e.errno == 13 or "Permission denied" in str(e):
                raise HciError("permission denied opening %s - add your user to "
                               "the 'dialer' group (FreeBSD) or run with sudo" % port)
            continue
        except Exception:
            continue
        try:
            if h.reset(required=False) is not None:
                return baud
            # A running minidriver may not answer HCI_Reset but does answer READ_RAM.
            try:
                h.read_ram(0x500000, 16)
                return baud
            except HciError:
                pass
        finally:
            h.close()
    return None


def open_detected(port, baud=None, minidriver=None):
    if baud is None and minidriver:
        # Fast path for a chip just put into recovery: one handshake attempt
        # at 115200 while still in the autobaud window. If the chip is in
        # app/minidriver mode at 3 Mbaud this simply times out (0.5 s) and
        # detection below proceeds normally.
        try:
            h = HciPort(port, 115200)
            h.ser.rts = True
            h.ser.dtr = True
            r = h.reset(required=False)
            if r and r[0] == 0:
                log("  recovery handshake at 115200 ok, loading minidriver")
                h.command(HCI_DOWNLOAD_MINIDRIVER, timeout=1.0, required=False)
                load_minidriver(h, minidriver)
                h.command(HCI_UPDATE_BAUDRATE,
                          bytes([0, 0]) + struct.pack("<I", 3000000),
                          timeout=1.0, required=False)
                h.ser.baudrate = 3000000
                time.sleep(0.2)
                h.ser.reset_input_buffer()
                h.read_ram(0x500000, 16)  # raises if the switch failed
                log("  port %s at 3000000 baud (recovery)" % port)
                return h
            h.close()
        except HciError:
            raise
        except Exception:
            try:
                h.close()
            except Exception:
                pass
    rate = baud or detect_baud(port, BAUD_CANDIDATES)
    if rate is not None:
        log("  port %s at %d baud" % (port, rate))
        return HciPort(port, rate)
    if minidriver and baud is None:
        # Recovery entry (the proven one-shot sequence): the ROM only
        # reliably syncs its autobaud handshake at 115200. Enter download
        # mode there, load the minidriver, switch to 3 Mbaud in-process
        # on the same open port, and stay at 3 Mbaud for all operations.
        h = HciPort(port, 115200)
        h.ser.rts = True
        h.ser.dtr = True
        try:
            r = h.reset(required=False)
            if r and r[0] == 0:
                log("  recovery handshake at 115200 ok, loading minidriver")
                h.command(HCI_DOWNLOAD_MINIDRIVER, timeout=1.0, required=False)
                load_minidriver(h, minidriver)
                h.command(HCI_UPDATE_BAUDRATE,
                          bytes([0, 0]) + struct.pack("<I", 3000000),
                          timeout=1.0, required=False)
                h.ser.baudrate = 3000000
                time.sleep(0.2)
                h.ser.reset_input_buffer()
                h.read_ram(0x500000, 16)  # raises if the switch failed
                log("  port %s at 3000000 baud (recovery)" % port)
                return h
        except Exception:
            h.close()
            raise
        h.close()
    raise HciError("no HCI response on %s - is the board powered and the HCI UART "
                   "connected? For recovery, hold the recovery button, tap reset, "
                   "then release it." % port)


def load_minidriver(h, path):
    blocks, launch = parse_ihex(path)
    if launch is not None:
        launch &= ~1  # Thumb bit: LAUNCH_RAM wants the even address
    else:
        launch = blocks[0][0]
    total = sum(len(d) for _, d in blocks)
    log("  minidriver %s: %d bytes, launch 0x%08X" % (os.path.basename(path), total, launch))
    done = 0
    for addr, data in blocks:
        for off in range(0, len(data), DEFAULT_CHUNK):
            chunk = data[off:off + DEFAULT_CHUNK]
            h.write_ram(addr + off, chunk)
            done += len(chunk)
            if done % (DEFAULT_CHUNK * 32) == 0:
                log("    minidriver %d/%d" % (done, total))
    st, _ = h.launch(launch)
    if st != 0:
        raise HciError("LAUNCH_RAM(minidriver) failed: status 0x%02X" % st)
    time.sleep(0.2)


def prepare(h, args):
    """Enter download mode and start the minidriver (idempotent)."""
    try:
        h.read_ram(0x500000, 16)
        log("  minidriver already running")
        return
    except HciError:
        pass
    log("  entering download mode")
    h.enter_download_mode()
    log("  loading minidriver")
    load_minidriver(h, args.minidriver)


def read_range(h, base, size, chunk=DEFAULT_CHUNK):
    out = bytearray()
    bad = []
    t0 = time.time()
    for off in range(0, size, chunk):
        n = min(chunk, size - off)
        addr = base + off
        data = None
        for attempt in range(3):
            try:
                data = h.read_ram(addr, n)
                break
            except HciError:
                time.sleep(0.02)
        if data is None:
            bad.append(addr)
            data = b"\xff" * n
        out += data
        if off % (chunk * 64) == 0:
            log("    read 0x%06X  %.1fs" % (addr, time.time() - t0))
    return out, bad


def write_binary(h, base, data, chunk=DEFAULT_CHUNK):
    total = len(data)
    for off in range(0, total, chunk):
        h.write_ram(base + off, data[off:off + chunk])
        if off % (chunk * 64) == 0:
            log("    wrote 0x%06X / %d" % (base + off, total))


def read_ram_chunked(h, addr, length, chunk=DEFAULT_CHUNK):
    out = b""
    while length:
        n = min(length, chunk)
        out += h.read_ram(addr + len(out), n)
        length -= n
    return out


def program_binary(h, base, data, preserve=True):
    """Program data. WRITE_RAM erases the target sector as needed (documented).

    With preserve, the rest of each touched 512-byte sector is read first and
    written back unchanged, so bytes outside the image are not lost.
    """
    pos = 0
    next_report = 0
    while pos < len(data):
        addr = base + pos
        sector = addr & ~0x1FF
        off = addr - sector
        n = min(len(data) - pos, 512 - off)
        chunk = data[pos:pos + n]
        if preserve:
            try:
                existing = read_ram_chunked(h, sector, 512)
            except HciError:
                existing = b"\xff" * 512
            payload = existing[:off] + chunk + existing[off + n:]
        else:
            payload = chunk
        for o in range(0, len(payload), DEFAULT_CHUNK):
            try:
                h.write_ram(sector + o, payload[o:o + DEFAULT_CHUNK])
            except HciError:
                log("    write failed at 0x%08X" % (sector + o))
                raise
        pos += n
        if pos >= next_report:
            log("    programmed %d/%d bytes" % (pos, len(data)))
            next_report += 64 * 1024


def verify_binary(h, base, data, chunk=DEFAULT_CHUNK):
    bad = []
    for off in range(0, len(data), chunk):
        exp = data[off:off + chunk]
        try:
            got = h.read_ram(base + off, len(exp))
        except HciError:
            got = b""
        if got != exp:
            bad.append(base + off)
    return bad


# -- commands --------------------------------------------------------------
def do_probe(args):
    rate = detect_baud(args.port, args.baud_candidates)
    if rate is None:
        log("no HCI response on %s" % args.port)
        return 1
    log("HCI UART detected at %d baud" % rate)
    h = HciPort(args.port, rate)
    try:
        res = h.command(0x1009, required=False)  # HCI_Read_BD_ADDR
        if res and res[0] == 0 and len(res[1]) >= 6:
            log("BD_ADDR: " + ":".join("%02X" % b for b in res[1][5::-1]))
    finally:
        h.close()
    return 0


def do_backup(args):
    h = open_detected(args.port, args.baud, args.minidriver)
    try:
        prepare(h, args)
        log("  backing up 0x%08X..0x%08X" % (args.base, args.base + args.size))
        data, bad = read_range(h, args.base, args.size)
        with open(args.output, "wb") as f:
            f.write(data)
        log("  saved %s (%d bytes, %d bad chunks, sha256 %s)" %
            (args.output, len(data), len(bad), hashlib.sha256(data).hexdigest()))
        return 1 if bad else 0
    finally:
        h.close()


def do_erase(args):
    h = open_detected(args.port, args.baud, args.minidriver)
    try:
        prepare(h, args)
        log("  official chip erase (0xFFCE, %08X), timeout %.0fs" %
            (args.erase_addr, args.erase_timeout))
        r = h.chip_erase(args.erase_addr, timeout=args.erase_timeout)
        if r is None:
            log("  no response: erase did not complete")
            return 1
        log("  erase status: 0x%02X" % r[0])
        return 0 if r[0] == 0 else 1
    finally:
        h.close()


def do_reset(args):
    cmd = ["openocd", "-f", "interface/cmsis-dap.cfg",
           "-c", "transport select swd", "-c", "adapter speed 1000",
           "-c", "reset_config srst_only srst_open_drain",
           "-c", "init", "-c", "adapter assert srst", "-c", "sleep 200",
           "-c", "adapter deassert srst", "-c", "shutdown"]
    log("  " + " ".join(cmd))
    return subprocess.run(cmd).returncode


def do_flash(args):
    blocks, launch = parse_ihex(args.image)
    total = sum(len(d) for _, d in blocks)
    log("image %s: %d bytes in %d blocks, launch %s" %
        (args.image, total, len(blocks), hex(launch) if launch is not None else "n/a"))

    h = open_detected(args.port, args.baud, args.minidriver)
    try:
        prepare(h, args)
        if args.erase:
            log("  chip erase")
            r = h.chip_erase()
            if not r or r[0] != 0:
                raise HciError("chip erase failed: %r" % (r,))
            log("  erase ok")
        log("  programming")
        for addr, data in blocks:
            program_binary(h, addr, data, preserve=not args.no_preserve)
        if args.verify:
            log("  verifying")
            bad = []
            for addr, data in blocks:
                bad += verify_binary(h, addr, data)
            if bad:
                log("  VERIFY FAILED at: " + " ".join("0x%08X" % b for b in bad[:10]))
                return 1
            log("  verify ok")
        log("  rebooting")
        r = h.launch(0xFFFFFFFF, required=False)
        if not r or r[0] != 0:
            log("  reboot not accepted - run 'cyw_hci.py reset' or power-cycle")
        return 0
    finally:
        h.close()


def do_restore(args):
    data = read_bin(args.image)
    log("restoring %s: %d bytes at 0x%08X" % (args.image, len(data), args.base))
    h = open_detected(args.port, args.baud, args.minidriver)
    try:
        prepare(h, args)
        if args.erase:
            log("  chip erase")
            r = h.chip_erase()
            if not r or r[0] != 0:
                raise HciError("chip erase failed: %r" % (r,))
            log("  erase ok")
        log("  programming")
        program_binary(h, args.base, data, preserve=not args.no_preserve)
        if args.verify:
            log("  verifying")
            bad = verify_binary(h, args.base, data)
            if bad:
                log("  VERIFY FAILED at: " + " ".join("0x%08X" % b for b in bad[:10]))
                return 1
            log("  verify ok")
        log("  rebooting")
        r = h.launch(0xFFFFFFFF, required=False)
        if not r or r[0] != 0:
            log("  reboot not accepted - run 'cyw_hci.py reset' or power-cycle")
        return 0
    finally:
        h.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=os.environ.get("UPLOAD_PORT", "/dev/cuaU0"))
    ap.add_argument("--baud", type=int, default=None,
                    help="HCI baud (default: auto-detect)")
    ap.add_argument("--minidriver", default=os.environ.get(
        "CYW_MINIDRIVER",
        os.path.join(os.path.dirname(__file__), "minidrivers",
                     "minidriver-20819A1-uart-patchram.hex")))
    ap.add_argument("--base", type=lambda x: int(x, 0), default=DEFAULT_BASE)
    ap.add_argument("--size", type=lambda x: int(x, 0), default=DEFAULT_SIZE)
    ap.add_argument("--erase-addr", type=lambda x: int(x, 0), default=ERASE_ALL)
    ap.add_argument("--baud-candidates", type=int, nargs="+", default=BAUD_CANDIDATES)

    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="detect the HCI UART baud rate")
    p.set_defaults(func=do_probe)

    p = sub.add_parser("backup", help="read on-chip flash to a file")
    p.add_argument("--output", required=True)
    p.set_defaults(func=do_backup)

    p = sub.add_parser("erase", help="official chip erase (may deadlock on this minidriver)")
    p.add_argument("--timeout", dest="erase_timeout", type=float, default=30.0)
    p.set_defaults(func=do_erase)

    p = sub.add_parser("reset", help="reset the target via KitProg3/OpenOCD SRST")
    p.set_defaults(func=do_reset)

    p = sub.add_parser("flash", help="write an Intel HEX image to flash")
    p.add_argument("--image", required=True)
    p.add_argument("--erase", action="store_true", help="chip erase before programming")
    p.add_argument("--verify", action="store_true", default=True)
    p.add_argument("--no-verify", dest="verify", action="store_false")
    p.add_argument("--preserve", action="store_true", default=True)
    p.add_argument("--no-preserve", dest="no_preserve", action="store_true")
    p.set_defaults(func=do_flash)

    p = sub.add_parser("restore", help="write a raw binary image at --base")
    p.add_argument("--image", required=True)
    p.add_argument("--erase", action="store_true", help="chip erase before programming")
    p.add_argument("--verify", action="store_true", default=True)
    p.add_argument("--no-verify", dest="verify", action="store_false")
    p.add_argument("--preserve", action="store_true", default=True)
    p.add_argument("--no-preserve", dest="no_preserve", action="store_true")
    p.set_defaults(func=do_restore)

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
