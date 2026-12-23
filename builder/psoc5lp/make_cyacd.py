#!/usr/bin/env python3
"""Generate a bootloadable PSoC 5LP .cyacd from Intel HEX.

Layout sourced from the stock KitProg3 firmware image
(kp-firmware/kitprog3.cyacd in Infineon's fw-loader package), the
Bootloader/Bootloadable component datasheet (001-88758), and the
KitProg3 source (kitprog.h / main.c) for the dual-app split:

  flash        CY8C5868: 256 KiB, 1024 rows x 256 B, 4 arrays x 256
               rows; each .cyacd row carries 256 B data + 32 B ECC
               (all zero in the stock image).
  bootloader   rows 0-49   (0x00000-0x031FF) -- never emitted here.
  app1 slot    rows 50-407 (0x03200-0x197FF), 358 rows = 0x16600 B.
               Stock KitProg3 proper lives here; metadata row 1023
               (block 0x3FFC0, active flag 0x3FFD0), metadata
               "last bootloader row" field = 49.
  app2 slot    rows 408-535 (0x19800-0x217FF), 128 rows = 0x8000 B
               reserved for custom/DAPLink firmware; metadata row
               1022 (block 0x3FEC0, active flag 0x3FED0), metadata
               "last bootloader row" field = 407.  A nominal dual-app
               split would put app2 at 0x21800, but KitProg3 reserves
               32 KiB for DAPLink at 0x19800 (kitprog.h:
               SLOT2_BASE_ADDR = 0x21800 - 32K), and the stock app1
               Mode-button switch recognises app2 by magic words at
               app2+0x20/+0x24 (see builder/psoc5lp/startup.c).
  metadata     64 B at offset 192 of the slot's metadata row:
               [0] app checksum = two's complement of the 8-bit sum
               of the app image bytes, [1:5] start routine address
               (reset vector, LE), [5:7] last bootloader row (LE),
               [7:9] reserved, [9:13] app length bytes (LE),
               [13:16] reserved, [16] active flag, [17] verification
               status, [18:20] bootloader version, [20:22] app ID,
               [22:24] app version, [24:28] custom ID, rest reserved.

Without --app-slot the legacy behaviour is unchanged: app start /
max-len come from --app-start/--app-max-len (defaults 0x3200 /
0x1E600, the old 486-row app1 span rows 50-535) and metadata goes
to row 1023.  With --app-slot 1|2 the slot fixes start, max-len,
metadata row and the last-row field, and any explicit
--app-start/--app-max-len must match the slot exactly.

Header (silicon ID/rev/checksum type) is inherited from --stock;
stock header is 2E1270690000.  This tool refuses to emit an image
that overlaps the bootloader rows, exceeds the app slot, touches
the other slot or the wrong metadata row, or lacks a sane vector
table at the app start -- a .cyacd targeting row 0 would overwrite
the bootloader and brick the board (SWD recovery only).
"""
import argparse
import struct
import sys

FLASH_SIZE = 256 * 1024
ROW = 256
ECC = 32
META_ROW = FLASH_SIZE // ROW - 1          # 1023, app1 metadata
META_OFF = ROW - 64                        # 192
BOOTLOADER_LAST_ROW = 49                   # rows 0-49
DEFAULT_APP_START = 0x3200                 # row 50, stock image
DEFAULT_APP_MAX_LEN = 0x1E600              # legacy 486-row app1 span

# slot -> (app_start, app_max_len, metadata_row, meta_last_row_field)
SLOTS = {
    1: (0x3200, 0x16600, 1023, 49),        # rows 50-407, KitProg3
    2: (0x19800, 0x8000, 1022, 407),       # rows 408-535, custom
}


def slot_rows(slot):
    """(first_row, last_row) inclusive for app slot 1 or 2."""
    start, max_len, _, _ = SLOTS[slot]
    return start // ROW, (start + max_len) // ROW - 1


def parse_hex(path):
    mem, base = {}, 0
    for line in open(path):
        line = line.strip()
        if not line.startswith(':'):
            continue
        b = bytes.fromhex(line[1:])
        n, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
        if typ == 0:
            for i in range(n):
                mem[base + addr + i] = b[4 + i]
        elif typ == 4:
            base = ((b[4] << 8) | b[5]) << 16
        elif typ == 2:
            base = ((b[4] << 8) | b[5]) << 4
    return mem


def parse_cyacd(path):
    """Return (header, {abs_row: data}) from a .cyacd file."""
    lines = [ln.strip() for ln in open(path) if ln.strip()]
    if not lines:
        raise ValueError('cyacd: empty file')
    header, rows = lines[0], {}
    for ln in lines[1:]:
        if not ln.startswith(':'):
            raise ValueError('cyacd: record without leading colon')
        b = bytes.fromhex(ln[1:])
        if len(b) < 6:
            raise ValueError('cyacd: short record')
        array, row, length = b[0], (b[1] << 8) | b[2], (b[3] << 8) | b[4]
        if len(b) != 5 + length + 1:
            raise ValueError('cyacd: bad record length')
        if (-sum(b[:-1])) & 0xFF != b[-1]:
            raise ValueError('cyacd: bad row checksum')
        abs_row = array * 256 + row
        if abs_row in rows:
            raise ValueError('cyacd: duplicate row %d' % abs_row)
        rows[abs_row] = b[5:5 + length]
    return header, rows


def parse_header(header):
    """(silicon_id int, silicon_rev int, checksum_type int)."""
    if len(header) != 12:
        raise ValueError('bad cyacd header %r' % header)
    try:
        return (int(header[0:8], 16), int(header[8:10], 16),
                int(header[10:12], 16))
    except ValueError:
        raise ValueError('bad cyacd header %r' % header)


def parse_metadata(meta):
    """Decode a 64-byte metadata block into a dict."""
    if len(meta) < 64:
        raise ValueError('metadata block is %d bytes, need 64' % len(meta))
    return {
        'checksum': meta[0],
        'start_addr': struct.unpack('<I', meta[1:5])[0],
        'last_bootloader_row': struct.unpack('<H', meta[5:7])[0],
        'app_length': struct.unpack('<I', meta[9:13])[0],
        'active': meta[16],
        'verify_status': meta[17],
        'bootloader_version': struct.unpack('<H', meta[18:20])[0],
        'app_id': struct.unpack('<H', meta[20:22])[0],
        'app_version': struct.unpack('<H', meta[22:24])[0],
        'custom_id': struct.unpack('<I', meta[24:28])[0],
    }


def validate_slot_rows(rows, slot):
    """Guard a parsed .cyacd row set against app slot 1 or 2.

    Raises ValueError unless every row is either an app row inside
    the slot or exactly the slot's metadata row, the first app row
    is present, and the metadata block agrees with the slot
    (last-row field, start address inside the slot, length within
    the slot and covering the emitted app rows).  Bootloader rows,
    the other slot's rows and the wrong metadata row all refuse.
    Returns the parsed metadata dict.
    """
    if slot not in SLOTS:
        raise ValueError('app slot must be 1 or 2, got %r' % (slot,))
    start, max_len, meta_row, meta_last = SLOTS[slot]
    first, last = slot_rows(slot)
    if not rows:
        raise ValueError('cyacd: no rows')
    for abs_row, data in sorted(rows.items()):
        if len(data) not in (ROW, ROW + ECC):
            raise ValueError('cyacd row %d: data length %d, expected '
                             '%d or %d' % (abs_row, len(data), ROW,
                                           ROW + ECC))
        if abs_row <= BOOTLOADER_LAST_ROW:
            raise ValueError('cyacd row %d is a bootloader row '
                             '(0-%d), refusing'
                             % (abs_row, BOOTLOADER_LAST_ROW))
        if abs_row == meta_row:
            continue
        if abs_row in (1022, 1023):
            raise ValueError('cyacd row %d is the other app\'s '
                             'metadata row; slot %d metadata is row %d, '
                             'refusing' % (abs_row, slot, meta_row))
        if not (first <= abs_row <= last):
            raise ValueError('cyacd row %d is outside app slot %d '
                             '(rows %d-%d), refusing'
                             % (abs_row, slot, first, last))
    if first not in rows:
        raise ValueError('cyacd: first app row %d of slot %d missing '
                         '(no vector table)' % (first, slot))
    if meta_row not in rows:
        raise ValueError('cyacd: metadata row %d for slot %d missing'
                         % (meta_row, slot))
    meta = parse_metadata(rows[meta_row][META_OFF:META_OFF + 64])
    if meta['last_bootloader_row'] != meta_last:
        raise ValueError('metadata last-bootloader-row field is %d, '
                         'slot %d requires %d, refusing'
                         % (meta['last_bootloader_row'], slot, meta_last))
    if not (start <= (meta['start_addr'] & ~1) < start + max_len):
        raise ValueError('metadata start address 0x%x is outside '
                         'app slot %d (0x%x-0x%x), refusing'
                         % (meta['start_addr'], slot, start,
                            start + max_len))
    length = meta['app_length']
    if length == 0 or length % ROW or length > max_len:
        raise ValueError('metadata app length 0x%x does not fit app '
                         'slot %d (max 0x%x), refusing'
                         % (length, slot, max_len))
    app_rows = [r for r in rows if r != meta_row]
    if max(app_rows) >= first + length // ROW:
        raise ValueError('cyacd app rows extend past metadata app '
                         'length 0x%x, refusing' % length)
    return meta


def infer_slot(rows):
    """Slot a parsed .cyacd targets, or None if it fits neither."""
    for slot in (1, 2):
        try:
            validate_slot_rows(rows, slot)
        except ValueError:
            continue
        return slot
    return None


def build_cyacd(mem, header, app_start, app_max_len, meta_template=None,
                app_slot=None):
    """Return (lines, app_length); raise ValueError on unsafe layout."""
    if app_slot is not None:
        if app_slot not in SLOTS:
            raise ValueError('app slot must be 1 or 2, got %r'
                             % (app_slot,))
        slot_start, slot_len, meta_row, meta_last = SLOTS[app_slot]
        if app_start != slot_start or app_max_len != slot_len:
            raise ValueError(
                'app slot %d is fixed at start 0x%x max-len 0x%x, '
                'got start 0x%x max-len 0x%x, refusing'
                % (app_slot, slot_start, slot_len, app_start,
                   app_max_len))
    else:
        meta_row = META_ROW
        meta_last = app_start // ROW - 1
    if app_start % ROW or app_max_len % ROW:
        raise ValueError('app start/max-len must be 256-byte row multiples')
    if app_start <= 0:
        raise ValueError('app start 0 would overwrite the bootloader')
    if app_start + app_max_len > META_ROW * ROW:
        raise ValueError('app slot overlaps metadata rows')
    if not mem:
        raise ValueError('empty image')
    lo, hi = min(mem), max(mem)
    if lo < app_start:
        raise ValueError(
            'image starts at 0x%x, below app start 0x%x: that is '
            'bootloader territory, refusing' % (lo, app_start))
    if hi >= app_start + app_max_len:
        raise ValueError(
            'image ends at 0x%x, beyond app slot end 0x%x, refusing'
            % (hi, app_start + app_max_len))
    if lo != app_start:
        raise ValueError('image must start exactly at app start 0x%x '
                         '(vector table), starts at 0x%x' % (app_start, lo))
    vec = bytes(mem.get(app_start + i, 0) for i in range(8))
    sp, reset = struct.unpack('<II', vec)
    if not (0x20000000 <= sp <= 0x20010000):
        raise ValueError('initial SP 0x%x not in SRAM' % sp)
    if not (reset & 1) or not (app_start <= (reset & ~1)
                                < app_start + app_max_len):
        raise ValueError('reset vector 0x%x not a Thumb address inside '
                         'the app slot' % reset)
    length = ((hi + 1 - app_start + ROW - 1) // ROW) * ROW
    image = bytes(mem.get(app_start + i, 0) for i in range(length))

    meta = bytearray(meta_template or bytes(64))
    if len(meta) != 64:
        raise ValueError('metadata template must be 64 bytes')
    meta[0] = (-sum(image)) & 0xFF
    struct.pack_into('<I', meta, 1, reset)
    struct.pack_into('<H', meta, 5, meta_last)
    struct.pack_into('<H', meta, 7, 0)
    struct.pack_into('<I', meta, 9, length)
    meta[13:16] = b'\0\0\0'
    meta[16] = 0   # active app: bootloader decides
    meta[17] = 0   # verification status: force checksum re-verify
    # [18:20] bootloader version: keep stock template value.
    struct.pack_into('<H', meta, 20, 0)   # app ID
    struct.pack_into('<H', meta, 22, 0)   # app version
    struct.pack_into('<I', meta, 24, 0)   # custom ID
    meta[28:64] = bytes(36)

    lines = [header]

    def emit(abs_row, data256):
        rec = bytes([abs_row // 256, (abs_row % 256) >> 8, abs_row & 0xFF,
                     (ROW + ECC) >> 8, (ROW + ECC) & 0xFF]) \
            + data256 + bytes(ECC)
        lines.append(':' + rec.hex().upper()
                     + '%02X' % ((-sum(rec)) & 0xFF))

    for off in range(0, length, ROW):
        emit((app_start + off) // ROW, image[off:off + ROW])
    emit(meta_row, bytes(META_OFF) + bytes(meta))
    # Self-check in slot mode: the emitted row set must pass the same
    # guard the bootloader host tool applies before opening the device.
    if app_slot is not None:
        _, emitted = _parse_lines(lines)
        validate_slot_rows(emitted, app_slot)
    return lines, length


def _parse_lines(lines):
    rows = {}
    for ln in lines[1:]:
        b = bytes.fromhex(ln[1:])
        rows[b[0] * 256 + ((b[1] << 8) | b[2])] = b[5:5 + ((b[3] << 8)
                                                           | b[4])]
    return lines[0], rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('hex')
    ap.add_argument('out')
    ap.add_argument('--stock', help='stock KitProg3.cyacd: inherit header, '
                                    'app start, metadata template')
    ap.add_argument('--silicon-id', help='hex, if no --stock')
    ap.add_argument('--rev', default='00')
    ap.add_argument('--cksum-type', default='00')
    ap.add_argument('--app-start', type=lambda x: int(x, 0), default=None)
    ap.add_argument('--app-max-len', type=lambda x: int(x, 0), default=None)
    ap.add_argument('--app-slot', type=int, choices=(1, 2), default=None,
                    help='1 = KitProg3 slot 0x3200/0x16600 metadata row '
                         '1023; 2 = custom/DAPLink slot 0x19800/0x8000 '
                         'metadata row 1022')
    a = ap.parse_args()

    meta_template = None
    stock_start = None
    if a.stock:
        header, rows = parse_cyacd(a.stock)
        stock_start = min(r for r in rows if r not in (1022, 1023)) * ROW
        if META_ROW in rows:
            # Stock template carries the bootloader version field;
            # every other field is rewritten for the target slot.
            meta_template = rows[META_ROW][META_OFF:META_OFF + 64]
    elif a.silicon_id:
        header = a.silicon_id.upper() + a.rev.upper() + a.cksum_type.upper()
    else:
        sys.exit('need --stock or --silicon-id (copy from stock cyacd)')
    if len(header) != 12:
        sys.exit('bad cyacd header %r' % header)

    if a.app_slot is not None:
        slot_start, slot_len, meta_row, _ = SLOTS[a.app_slot]
        app_start = a.app_start if a.app_start is not None else slot_start
        app_max_len = a.app_max_len if a.app_max_len is not None \
            else slot_len
        if app_start != slot_start or app_max_len != slot_len:
            sys.exit('app slot %d is fixed at start 0x%x max-len 0x%x, '
                     'got start 0x%x max-len 0x%x; refusing'
                     % (a.app_slot, slot_start, slot_len, app_start,
                        app_max_len))
    else:
        meta_row = META_ROW
        app_start = a.app_start if a.app_start is not None else \
            (stock_start if stock_start is not None else DEFAULT_APP_START)
        app_max_len = a.app_max_len if a.app_max_len is not None \
            else DEFAULT_APP_MAX_LEN
        if stock_start is not None and app_start != stock_start:
            sys.exit('app start 0x%x disagrees with stock image app start '
                     '0x%x; refusing' % (app_start, stock_start))

    try:
        lines, length = build_cyacd(parse_hex(a.hex), header, app_start,
                                    app_max_len, meta_template,
                                    app_slot=a.app_slot)
    except ValueError as e:
        sys.exit('make_cyacd: %s' % e)
    with open(a.out, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    first = app_start // ROW
    print('%d app rows (%d-%d, 0x%x-0x%x) + metadata row %d -> %s'
          % (length // ROW, first, first + length // ROW - 1,
             app_start, app_start + length, meta_row, a.out))


if __name__ == '__main__':
    main()
