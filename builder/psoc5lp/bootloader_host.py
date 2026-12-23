#!/usr/bin/env python3
"""Host tool for the stock PSoC 5LP USB HID bootloader (KitProg3 EVBs).

Programs a bootloadable .cyacd into app slot 1 (stock KitProg3,
rows 50-407, metadata row 1023) or app slot 2 (custom/DAPLink
reservation, rows 408-535, metadata row 1022) through the Cypress
Bootloader component HID protocol (datasheet 001-88758), so custom
firmware can live in app2 while stock KitProg3 stays in app1 and
the Mode button toggles between them.  Also switches the active
app without rewriting (--set-active, e.g. back to stock app1) and
reports app status/metadata (--info).

Build machinery, not a user-facing script: `pio run -t upload` for
board=psoc5lp invokes this with the built firmware.cyacd and slot
(see builder/main.py).  Direct use is for recovery/info.

Protocol: 64-byte HID reports carrying one packet
  [0x01][cmd/status][lenL][lenH][data...][ckL][ckH][0x17]
Checksum over 0x01..last data byte, little-endian: type 0 = basic
sum two's complement, type 1 = CRC16-CCITT (poly 0x1021, init
0xFFFF); the type comes from the .cyacd header (stock: type 0).
Commands: Enter 0x38, GetFlashSize 0x32, GetAppStatus 0x33,
Sync 0x35, SetActiveApp 0x36, SendData 0x37, ProgramRow 0x39,
VerifyRow 0x3A, Exit 0x3B, GetMetadata 0x3C.  App IDs are
slot-1 (app1=0, app2=1).  Row programming sends the full .cyacd
record data (256 B, or 288 B with ECC) as SendData chunks of at
most 57 B with the final chunk (at most 54 B) in the ProgramRow
packet after [array][rowL][rowH]; each row is then verified with
VerifyRow's 8-bit checksum byte (sum of the record data as sent).

Safety: the .cyacd is parsed and validated against the slot guards
(make_cyacd.validate_slot_rows: bootloader rows, other-slot rows,
wrong metadata row, metadata overflow all refuse) BEFORE the HID
device is opened.  If the target app is the active app, programming
refuses unless --set-active-first is given and the other app
reports valid, in which case the other app is made active first.
Metadata row is programmed last.  On any error after Enter, the
tool stops without SetActive/Exit, leaving the board in the
bootloader for a retry.

HARDWARE-UNVERIFIED: never run against a real EVB.  VID 0x04B4 /
PID 0xF146 is the documented KitProg3 bootloader HID identity --
verify on hardware.  Report-ID handling (default: none, hidapi
prefix byte 0; --report-id N if the device uses one), the Enter
security key (default: none sent; --security-key HEX if the
bootloader was configured with one), silicon-ID byte order in the
Enter response (either order accepted), and VerifyRow ECC
inclusion are all unverified on hardware.  Needs the hidapi Python
package (`pip install hidapi`); on FreeBSD that rides on ugen/hid
-- also untested.
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_cyacd as mc

VID = 0x04B4
PID = 0xF146          # KitProg3 bootloader HID; verify on hardware
REPORT_SIZE = 64
SOP, EOP = 0x01, 0x17
MAX_DATA = REPORT_SIZE - 7        # 57: SOP cmd len2 data ck2 EOP
MAX_PROGRAM_CHUNK = MAX_DATA - 3  # 54: minus array + row16

CMD_GET_FLASH_SIZE = 0x32
CMD_GET_APP_STATUS = 0x33
CMD_SYNC = 0x35
CMD_SET_ACTIVE = 0x36
CMD_SEND_DATA = 0x37
CMD_ENTER = 0x38
CMD_PROGRAM_ROW = 0x39
CMD_VERIFY_ROW = 0x3A
CMD_EXIT = 0x3B
CMD_GET_METADATA = 0x3C

STATUS_NAMES = {0x00: 'success'}  # other codes: see 001-88758


class BootloaderError(Exception):
    pass


def compute_checksum(buf, checksum_type):
    """Packet checksum over buf (SOP..last data byte)."""
    if checksum_type == 0:
        return (-sum(buf)) & 0xFFFF
    if checksum_type == 1:
        crc = 0xFFFF
        for byte in buf:
            crc ^= byte << 8
            for _ in range(8):
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 \
                    else (crc << 1) & 0xFFFF
        return crc
    raise BootloaderError('unknown checksum type %r (cyacd header '
                          'byte); expected 0 or 1' % (checksum_type,))


def build_packet(cmd, data=b'', checksum_type=0):
    data = bytes(data)
    if len(data) > MAX_DATA:
        raise BootloaderError('packet data %d bytes exceeds %d-byte '
                              'HID report payload' % (len(data), MAX_DATA))
    head = bytes([SOP, cmd, len(data) & 0xFF, len(data) >> 8]) + data
    return head + struct.pack('<H', compute_checksum(head, checksum_type)) \
        + bytes([EOP])


def parse_packet(buf, checksum_type=0):
    """Return (cmd/status, data); raise BootloaderError if malformed.

    Tolerates trailing HID report padding after the EOP byte.
    """
    buf = bytes(buf)
    if len(buf) < 7 or buf[0] != SOP:
        raise BootloaderError('bad response packet (no start byte): %s'
                              % buf[:16].hex())
    length = buf[2] | (buf[3] << 8)
    total = 4 + length + 2 + 1
    if len(buf) < total:
        raise BootloaderError('short response packet: %d bytes for '
                              '%d data bytes' % (len(buf), length))
    if buf[total - 1] != EOP:
        raise BootloaderError('bad response packet (no end byte)')
    want = struct.unpack('<H', buf[4 + length:6 + length])[0]
    got = compute_checksum(buf[:4 + length], checksum_type)
    if want != got:
        raise BootloaderError('response checksum mismatch: packet '
                              '0x%04x, computed 0x%04x' % (want, got))
    return buf[1], buf[4:4 + length]


def packet_data_length(buf):
    """Data length declared by a (possibly partial) packet, or None."""
    if len(buf) < 4 or buf[0] != SOP:
        return None
    return buf[2] | (buf[3] << 8)


class HidTransport:
    """hidapi-backed transport.  write(packet)/read(timeout_ms)."""

    def __init__(self, vid=VID, pid=PID, report_id=0, serial=None):
        try:
            import hid
        except ImportError:
            raise BootloaderError(
                'hidapi Python package not available; install it '
                '(pip install hidapi).  On FreeBSD it rides on '
                'ugen/hid -- untested.')
        self.report_id = report_id
        self.dev = hid.device()
        try:
            if serial:
                self.dev.open(vid, pid, serial)
            else:
                self.dev.open(vid, pid)
        except Exception as e:
            raise BootloaderError(
                'cannot open bootloader HID device %04x:%04x (%s).  '
                'Is the EVB in bootloader mode?  PID/report-id are '
                'hardware-unverified.' % (vid, pid, e))

    def write(self, packet):
        # hidapi wants a report-ID prefix byte (0 = no report ID on
        # the wire); pad the packet to a full 64-byte report.
        report = bytes([self.report_id]) + packet
        report += bytes(REPORT_SIZE + 1 - len(report))
        if self.dev.write(report) < 0:
            raise BootloaderError('HID write failed')

    def read(self, timeout_ms):
        data = self.dev.read(REPORT_SIZE + 1, timeout_ms)
        if not data:
            raise BootloaderError('timed out waiting for bootloader '
                                  'response')
        data = bytes(data)
        if self.report_id and data[0] == self.report_id \
                and (len(data) < 2 or data[1] == SOP):
            data = data[1:]
        return data

    def close(self):
        try:
            self.dev.close()
        except Exception:
            pass


class BootloaderClient:
    def __init__(self, transport, checksum_type=0, timeout_ms=5000):
        self.transport = transport
        self.checksum_type = checksum_type
        self.timeout_ms = timeout_ms

    def _read_packet(self):
        buf = self.transport.read(self.timeout_ms)
        # A response whose data exceeds one report (GetMetadata:
        # 64 B) spans reports; keep reading until the declared
        # packet length is satisfied.
        while True:
            length = packet_data_length(buf)
            if length is None or len(buf) >= 4 + length + 3:
                return parse_packet(buf, self.checksum_type)
            buf += self.transport.read(self.timeout_ms)

    def command(self, cmd, data=b'', expect_response=True):
        self.transport.write(build_packet(cmd, data, self.checksum_type))
        if not expect_response:
            return None
        status, resp = self._read_packet()
        if status != 0x00:
            raise BootloaderError(
                'bootloader command 0x%02x failed: status 0x%02x (%s)'
                % (cmd, status, STATUS_NAMES.get(status, 'unknown')))
        return resp

    def enter(self, security_key=b''):
        """Enter bootloader; return dict(silicon_id, silicon_rev,
        bootloader_version).  Response data: silicon ID 4 B,
        silicon rev 1 B, bootloader version 3 B."""
        resp = self.command(CMD_ENTER, security_key)
        if len(resp) < 8:
            raise BootloaderError('short Enter response: %s' % resp.hex())
        return {
            'silicon_id_le': struct.unpack('<I', resp[0:4])[0],
            'silicon_id_be': struct.unpack('>I', resp[0:4])[0],
            'silicon_rev': resp[4],
            'bootloader_version': tuple(resp[5:8]),
        }

    def get_flash_size(self, array_id):
        resp = self.command(CMD_GET_FLASH_SIZE, bytes([array_id]))
        if len(resp) < 4:
            raise BootloaderError('short GetFlashSize response')
        return struct.unpack('<HH', resp[0:4])   # first, last row

    def get_app_status(self, slot):
        """Return (active, verified) for app slot 1 or 2."""
        resp = self.command(CMD_GET_APP_STATUS, bytes([slot - 1]))
        if len(resp) < 2:
            raise BootloaderError('short GetAppStatus response')
        return bool(resp[0]), bool(resp[1])

    def set_active(self, slot):
        self.command(CMD_SET_ACTIVE, bytes([slot - 1]))

    def get_metadata(self, slot):
        resp = self.command(CMD_GET_METADATA, bytes([slot - 1]))
        if len(resp) < 64:
            raise BootloaderError('short GetMetadata response: %d '
                                  'bytes' % len(resp))
        return mc.parse_metadata(resp[:64])

    def program_row(self, abs_row, data):
        """SendData chunks + final ProgramRow chunk, then VerifyRow.

        data is the full .cyacd record data (256 or 288 B with ECC),
        programmed as stored.
        """
        data = bytes(data)
        if len(data) not in (mc.ROW, mc.ROW + mc.ECC):
            raise BootloaderError('row %d: data length %d, expected '
                                  '%d or %d' % (abs_row, len(data),
                                                mc.ROW, mc.ROW + mc.ECC))
        remaining = data
        while len(remaining) > MAX_PROGRAM_CHUNK:
            chunk = remaining[:min(MAX_DATA, len(remaining) - 1)]
            self.command(CMD_SEND_DATA, chunk)
            remaining = remaining[len(chunk):]
        array_id, row = abs_row // 256, abs_row % 256
        self.command(CMD_PROGRAM_ROW,
                     bytes([array_id, row & 0xFF, row >> 8]) + remaining)
        resp = self.command(CMD_VERIFY_ROW,
                            bytes([array_id, row & 0xFF, row >> 8]))
        if len(resp) < 1:
            raise BootloaderError('short VerifyRow response')
        want = sum(data) & 0xFF
        if resp[0] != want:
            raise BootloaderError(
                'row %d verify checksum mismatch: device 0x%02x, '
                'expected 0x%02x (sum of record data as sent; ECC '
                'inclusion hardware-unverified)'
                % (abs_row, resp[0], want))

    def sync(self):
        self.command(CMD_SYNC, expect_response=False)

    def exit(self):
        self.command(CMD_EXIT, expect_response=False)


def program_cyacd(client, header, rows, slot, set_active_first=False,
                  security_key=b'', log=print):
    """Full programming flow.  Rows must already be slot-validated."""
    silicon_id, _rev, _cksum = mc.parse_header(header)
    info = client.enter(security_key)
    # Silicon-ID byte order in the Enter response is unverified on
    # hardware; accept either order, refuse anything else.
    if silicon_id not in (info['silicon_id_le'], info['silicon_id_be']):
        raise BootloaderError(
            'silicon ID mismatch: cyacd header 0x%08x, device '
            'reported 0x%08x/0x%08x (LE/BE); refusing'
            % (silicon_id, info['silicon_id_le'], info['silicon_id_be']))
    log('bootloader: silicon 0x%08x rev 0x%02x, bootloader version %s'
        % (silicon_id, info['silicon_rev'],
           '.'.join(str(v) for v in info['bootloader_version'])))

    status = {s: client.get_app_status(s) for s in (1, 2)}
    for s in (1, 2):
        log('app%d: active=%s verified=%s' % (s, status[s][0],
                                              status[s][1]))
    other = 3 - slot
    if status[slot][0]:
        if not set_active_first:
            raise BootloaderError(
                'app%d is the active app; refusing to program it in '
                'place.  Switch active app first (Mode button or '
                '--set-active %d), or pass --set-active-first.'
                % (slot, other))
        if not status[other][1]:
            raise BootloaderError(
                'app%d is active and app%d does not report valid; '
                'refusing --set-active-first (would strand the board '
                'with no valid app)' % (slot, other))
        log('making app%d active before programming app%d'
            % (other, slot))
        client.set_active(other)

    meta_row = mc.SLOTS[slot][2]
    app_rows = sorted(r for r in rows if r != meta_row)
    for abs_row in app_rows + [meta_row]:   # metadata last
        client.program_row(abs_row, rows[abs_row])
        log('row %d programmed + verified' % abs_row)
    client.set_active(slot)
    log('app%d set active' % slot)


def _format_metadata(slot, meta):
    return ('app%d metadata: checksum 0x%02x start 0x%x '
            'last-bootloader-row %d length 0x%x active %d verify %d '
            'bootloader-ver 0x%04x app-id %d app-ver %d custom-id 0x%x'
            % (slot, meta['checksum'], meta['start_addr'],
               meta['last_bootloader_row'], meta['app_length'],
               meta['active'], meta['verify_status'],
               meta['bootloader_version'], meta['app_id'],
               meta['app_version'], meta['custom_id']))


def main(argv=None, transport_factory=None):
    ap = argparse.ArgumentParser(
        description='PSoC 5LP HID bootloader host (hardware-unverified)')
    ap.add_argument('cyacd', nargs='?', help='.cyacd to program')
    ap.add_argument('--slot', type=int, choices=(1, 2),
                    help='target app slot (default: infer from cyacd)')
    ap.add_argument('--set-active', type=int, choices=(1, 2),
                    help='only switch the active app, then exit '
                         'bootloader (e.g. --set-active 1 returns to '
                         'stock KitProg3 without rewriting)')
    ap.add_argument('--set-active-first', action='store_true',
                    help='if the target app is active, make the other '
                         '(valid) app active before programming')
    ap.add_argument('--info', action='store_true',
                    help='report silicon/app status/metadata/flash '
                         'size; does not exit the bootloader unless '
                         '--exit is given')
    ap.add_argument('--exit', action='store_true',
                    help='exit bootloader after --info/--set-active')
    ap.add_argument('--no-exit', action='store_true',
                    help='do not exit bootloader after programming/'
                         '--set-active')
    ap.add_argument('--vid', type=lambda x: int(x, 0), default=VID)
    ap.add_argument('--pid', type=lambda x: int(x, 0), default=PID,
                    help='bootloader HID PID (default 0xf146; verify '
                         'on hardware)')
    ap.add_argument('--report-id', type=lambda x: int(x, 0), default=0,
                    help='HID report ID (default 0 = none; unverified)')
    ap.add_argument('--serial', help='HID serial number to open')
    ap.add_argument('--security-key', default='',
                    help='bootloader security key, hex (default: '
                         'none sent; unverified)')
    ap.add_argument('--checksum-type', type=int, choices=(0, 1),
                    default=None,
                    help='packet checksum type for --info/--set-active '
                         '(default 0; programming takes it from the '
                         'cyacd header)')
    ap.add_argument('--timeout-ms', type=int, default=5000)
    a = ap.parse_args(argv)

    modes = sum(bool(x) for x in (a.cyacd, a.set_active, a.info))
    if modes != 1:
        ap.error('give exactly one of: cyacd file, --set-active, --info')
    try:
        security_key = bytes.fromhex(a.security_key) if a.security_key \
            else b''
    except ValueError:
        ap.error('--security-key must be hex')

    header = rows = slot = None
    checksum_type = a.checksum_type if a.checksum_type is not None else 0
    if a.cyacd:
        # Parse + slot-validate BEFORE opening the device.
        if not os.path.isfile(a.cyacd):
            print('bootloader_host: cyacd not found: %s (build first; '
                  '.cyacd needs custom_psoc5lp_stock_cyacd or '
                  'custom_psoc5lp_silicon_id)' % a.cyacd,
                  file=sys.stderr)
            return 2
        try:
            header, rows = mc.parse_cyacd(a.cyacd)
            _sid, _rev, checksum_type = mc.parse_header(header)
            if a.slot is not None:
                slot = a.slot
                mc.validate_slot_rows(rows, slot)
            else:
                slot = mc.infer_slot(rows)
                if slot is None:
                    raise ValueError(
                        'image fits neither app slot (app1 rows '
                        '50-407/metadata 1023, app2 rows 408-535/'
                        'metadata 1022); a legacy wide app1 image '
                        '(rows to 535) would overwrite the app2 '
                        'reservation -- rebuild with '
                        'custom_psoc5lp_app_slot')
        except (ValueError, OSError) as e:
            print('bootloader_host: refusing %s: %s' % (a.cyacd, e),
                  file=sys.stderr)
            return 2
        print('bootloader_host: %s -> app slot %d (%d rows + metadata)'
              % (a.cyacd, slot, len(rows) - 1))

    factory = transport_factory or (lambda: HidTransport(
        vid=a.vid, pid=a.pid, report_id=a.report_id, serial=a.serial))
    transport = None
    try:
        transport = factory()
        client = BootloaderClient(transport, checksum_type,
                                  a.timeout_ms)
        if a.cyacd:
            program_cyacd(client, header, rows, slot,
                          set_active_first=a.set_active_first,
                          security_key=security_key)
            if not a.no_exit:
                client.exit()
                print('bootloader exited; app%d should boot' % slot)
        elif a.set_active:
            info = client.enter(security_key)
            print('bootloader: silicon 0x%08x rev 0x%02x'
                  % (info['silicon_id_le'], info['silicon_rev']))
            for s in (1, 2):
                active, verified = client.get_app_status(s)
                print('app%d: active=%s verified=%s'
                      % (s, active, verified))
            client.set_active(a.set_active)
            print('app%d set active' % a.set_active)
            if not a.no_exit:
                client.exit()
                print('bootloader exited; app%d should boot'
                      % a.set_active)
        else:   # --info
            info = client.enter(security_key)
            print('bootloader: silicon 0x%08x (BE 0x%08x) rev 0x%02x '
                  'bootloader version %s'
                  % (info['silicon_id_le'], info['silicon_id_be'],
                     info['silicon_rev'],
                     '.'.join(str(v)
                              for v in info['bootloader_version'])))
            for array_id in range(4):
                first, last = client.get_flash_size(array_id)
                print('flash array %d: rows %d-%d' % (array_id, first,
                                                      last))
            for s in (1, 2):
                active, verified = client.get_app_status(s)
                print('app%d: active=%s verified=%s'
                      % (s, active, verified))
                print(_format_metadata(s, client.get_metadata(s)))
            if a.exit:
                client.exit()
                print('bootloader exited')
            else:
                print('still in bootloader (no --exit given)')
    except BootloaderError as e:
        print('bootloader_host: %s' % e, file=sys.stderr)
        return 1
    finally:
        if transport is not None and hasattr(transport, 'close'):
            transport.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
