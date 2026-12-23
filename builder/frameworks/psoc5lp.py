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

Bootloadable placement (stock KitProg3 bootloader on CYW9BTM2BASE2):
  custom_psoc5lp_app_offset  = 0x3200  (first app row 50; bootloader
                               rows 0-49, from stock kitprog3.cyacd)
  custom_psoc5lp_app_max_len = 0x1E600 (486-row app1 slot, rows 50-535;
                               dual-app layout, metadata rows 1022/1023)
Both must be 256-byte row multiples.  Defaults are offset 0 / whole
flash minus metadata row for bare-metal (non-bootloadable) projects;
a bootloadable project MUST set them or its .cyacd would target the
bootloader.  make_cyacd.py independently refuses out-of-slot images."""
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

APP_OFFSET = _opt_int("custom_psoc5lp_app_offset", 0)
APP_MAX_LEN = _opt_int("custom_psoc5lp_app_max_len", 256 * 1024 - 256)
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
    CPPDEFINES=["CY8C5868", "PSOC5LP"],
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
