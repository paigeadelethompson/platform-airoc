"""PSoC 5LP framework: arm-none-eabi-gcc, own startup/linker.
pio run -> firmware.elf/.hex/.bin (+ .cyacd if custom_psoc5lp_stock_cyacd
or custom_psoc5lp_silicon_id set, via the platform's own
builder/psoc5lp/make_cyacd.py -- build tooling lives in the platform,
never in the project).

Pin mapping also lives in the platform: builder/pins/
psoc5lp_cyw9btm2base2.json (CYW9BTM2BASE2 baseboard wiring for the
CYW20819/CYW20820 EVBs) is generated into psoc5lp_pins.h in the
build dir by builder/pins/gen_psoc5lp_pins.py; firmware just
#includes "psoc5lp_pins.h".  Override the definition per project
with custom_psoc5lp_pins = <path to pin definition .json> (same
schema), mirroring custom_airoc_pins on the AIROC side.

Bootloadable placement (stock KitProg3 bootloader on CYW9BTM2BASE2).
Preferred: pick a slot, which fixes offset/max-len/metadata row:
  custom_psoc5lp_app_slot = 1  app1 0x3200/0x16600, rows 50-407,
                               metadata row 1023 (stock KitProg3)
  custom_psoc5lp_app_slot = 2  app2 0x19800/0x8000, rows 408-535,
                               metadata row 1022 (custom/DAPLink
                               reservation; the bridge default, so
                               stock KitProg3 stays in app1 and the
                               Mode button toggles between them)
With a slot set, custom_psoc5lp_app_offset/_app_max_len may be
omitted (slot defaults) but if set must match the slot exactly.
Slot builds get -DPSOC5LP_APP_SLOT=<n> (startup.c puts the KitProg3
Mode-switch magic words in the vector table for slot 2) and the
post-build passes --app-slot to make_cyacd.py.  `pio run -t upload`
programs the .cyacd through builder/psoc5lp/bootloader_host.py.

Without a slot, legacy behaviour is unchanged:
  custom_psoc5lp_app_offset  = 0x3200  (first app row 50; bootloader
                               rows 0-49, from stock kitprog3.cyacd)
  custom_psoc5lp_app_max_len = 0x1E600 (legacy 486-row app1 span,
                               rows 50-535 -- overlaps the app2
                               reservation; bootloader_host.py
                               refuses to program such an image)
Both must be 256-byte row multiples.  Defaults are offset 0 / whole
flash minus metadata row for bare-metal (non-bootloadable) projects;
a bootloadable project MUST set slot or offset/max-len or its .cyacd
would target the bootloader.  make_cyacd.py independently refuses
out-of-slot images."""
import glob, os, sys
from SCons.Script import Import
Import("env")
platform_dir = env.PioPlatform().get_dir()
toolchain = env.PioPlatform().get_package_dir("toolchain-gccarmnoneeabi")
env.Replace(
    CC=os.path.join(toolchain, "bin", "arm-none-eabi-gcc"),
    AS=os.path.join(toolchain, "bin", "arm-none-eabi-gcc"),
    AR=os.path.join(toolchain, "bin", "arm-none-eabi-ar"),
    RANLIB=os.path.join(toolchain, "bin", "arm-none-eabi-ranlib"),
    OBJCOPY=os.path.join(toolchain, "bin", "arm-none-eabi-objcopy"),
    SIZETOOL=os.path.join(toolchain, "bin", "arm-none-eabi-size"),
    SIZEPRINTCMD="$SIZETOOL $SOURCES",
)
def _opt_int(name, default):
    raw = env.GetProjectOption(name, "")
    return int(str(raw), 0) if str(raw).strip() else default

# Slot layout mirrors builder/psoc5lp/make_cyacd.py SLOTS:
# slot -> (app offset, app max len).  Keep the two in sync.
_PSOC5LP_SLOTS = {1: (0x3200, 0x16600), 2: (0x19800, 0x8000)}
APP_SLOT = _opt_int("custom_psoc5lp_app_slot", None)
if APP_SLOT is not None and APP_SLOT not in _PSOC5LP_SLOTS:
    raise SystemExit("psoc5lp: custom_psoc5lp_app_slot must be 1 or 2, "
                     "got %r" % (APP_SLOT,))
_explicit_offset = _opt_int("custom_psoc5lp_app_offset", None)
_explicit_max_len = _opt_int("custom_psoc5lp_app_max_len", None)
if APP_SLOT is not None:
    _slot_offset, _slot_max_len = _PSOC5LP_SLOTS[APP_SLOT]
    for _name, _val, _want in (
            ("custom_psoc5lp_app_offset", _explicit_offset, _slot_offset),
            ("custom_psoc5lp_app_max_len", _explicit_max_len,
             _slot_max_len)):
        if _val is not None and _val != _want:
            raise SystemExit(
                "psoc5lp: %s=0x%x disagrees with app slot %d "
                "(0x%x); drop the explicit option or fix it"
                % (_name, _val, APP_SLOT, _want))
    APP_OFFSET, APP_MAX_LEN = _slot_offset, _slot_max_len
else:
    APP_OFFSET = _explicit_offset if _explicit_offset is not None else 0
    APP_MAX_LEN = _explicit_max_len if _explicit_max_len is not None \
        else 256 * 1024 - 256
env.Replace(PSOC5LP_APP_SLOT=APP_SLOT)
for _name, _val in (("custom_psoc5lp_app_offset", APP_OFFSET),
                    ("custom_psoc5lp_app_max_len", APP_MAX_LEN)):
    if _val % 256:
        raise SystemExit("psoc5lp: %s=0x%x is not a 256-byte flash row "
                         "multiple" % (_name, _val))
if APP_OFFSET + APP_MAX_LEN > 256 * 1024 - 256:
    raise SystemExit("psoc5lp: app offset+max_len overlaps the metadata "
                     "row (last flash row)")

# --- pin mapping: generate psoc5lp_pins.h from the pin definition --
_pins_opt = env.GetProjectOption("custom_psoc5lp_pins", "")
if _pins_opt:
    _pins_json = _pins_opt if os.path.isabs(_pins_opt) else os.path.join(
        env.subst("$PROJECT_DIR"), _pins_opt)
else:
    _pins_json = os.path.join(platform_dir, "builder", "pins",
                              "psoc5lp_cyw9btm2base2.json")
if not os.path.isfile(_pins_json):
    raise SystemExit("psoc5lp: pin definition not found: %s" % _pins_json)
_gen_dir = os.path.join(env.subst("$BUILD_DIR"), "generated")
os.makedirs(_gen_dir, exist_ok=True)
sys.path.insert(0, os.path.join(platform_dir, "builder", "pins"))
import gen_psoc5lp_pins
gen_psoc5lp_pins.generate_file(
    _pins_json, os.path.join(_gen_dir, "psoc5lp_pins.h"))

flags = ["-mcpu=cortex-m3", "-mthumb", "-Os", "-Wall", "-Wextra",
         "-ffunction-sections", "-fdata-sections", "-fno-common"]
env.Append(CCFLAGS=flags, LINKFLAGS=flags + [
    "-nostartfiles", "--specs=nosys.specs", "-Wl,--gc-sections",
    "-Wl,--defsym,__psoc5lp_app_offset=0x%x" % APP_OFFSET,
    "-Wl,--defsym,__psoc5lp_app_max_len=0x%x" % APP_MAX_LEN,
    "-T", os.path.join(platform_dir, "builder", "psoc5lp", "psoc5lp.ld")],
    CPPDEFINES=["CY8C5868", "PSOC5LP"] + (
        [("PSOC5LP_APP_SLOT", str(APP_SLOT))] if APP_SLOT else []),
    CPPPATH=[_gen_dir,
             os.path.join(env.subst("$PROJECT_DIR"), "include"),
             os.path.join(platform_dir, "builder", "psoc5lp")])
src = []
for pat in ("src/**/*.c",):
    src += glob.glob(os.path.join(env.subst("$PROJECT_DIR"), pat), recursive=True)
src.append(os.path.join(platform_dir, "builder", "psoc5lp", "startup.c"))
env.Replace(AIROC_SOURCES=sorted(src))

def postbuild(target, source, env):
    elf = str(target[0]); base = elf[:-4]
    env.Execute('"%s" -O ihex "%s" "%s.hex"' % (env["OBJCOPY"], elf, base))
    env.Execute('"%s" -O binary "%s" "%s.bin"' % (env["OBJCOPY"], elf, base))
    stock = env.GetProjectOption("custom_psoc5lp_stock_cyacd", "")
    sid = env.GetProjectOption("custom_psoc5lp_silicon_id", "")
    tool = os.path.join(platform_dir, "builder", "psoc5lp", "make_cyacd.py")
    if stock or sid:
        arg = ('--stock "%s"' % stock) if stock else ('--silicon-id %s' % sid)
        if APP_SLOT:
            arg += ' --app-slot %d' % APP_SLOT
        rc = env.Execute('"%s" "%s" "%s.hex" "%s.cyacd" %s '
                         '--app-start 0x%x --app-max-len 0x%x'
                         % (sys.executable, tool, base, base, arg,
                            APP_OFFSET, APP_MAX_LEN))
        if rc:
            raise SystemExit("psoc5lp: make_cyacd.py refused the image "
                             "(see above); no .cyacd written")
    else:
        print("psoc5lp: hex/bin built; .cyacd needs custom_psoc5lp_stock_cyacd "
              "(stock KitProg3.cyacd) or custom_psoc5lp_silicon_id in platformio.ini")
env.Replace(AIROC_POSTBUILD=postbuild)
from SCons.Script import AlwaysBuild as _AB
_AB(env.Alias("checkprogsize", [], []))
