"""AIROC BTSDK framework builder for platform-airoc (SCons, run by pio).

SDK comes from PlatformIO packages declared in platform.json (Infineon
BTSDK GitHub repos), installed by `pio run` -- no ModusToolbox, no
getlibs side script.  A resolved ModusToolbox mtb_shared tree can still
be used via custom_airoc_mtb_shared for existing projects.

Project layout: application sources under src/ (*.c, COMPONENT_*/*.c,
generated/*.c if present).  custom_airoc_sources (comma separated,
project-relative) overrides discovery.  Linker script:
custom_airoc_linker_script, else <project>/firmware.ld, else the first
*.ld under the baselib.
"""
Import("env")

import glob
import os
import shutil
import subprocess
import sys

platform_dir = env.PioPlatform().get_dir()
sys.path.insert(0, os.path.join(platform_dir, "builder"))
from devices import DEVICES

board = env.subst("$BOARD")
if board not in DEVICES:
    raise RuntimeError("airoc-btsdk: unsupported board %r (supported: %s)"
                       % (board, ", ".join(sorted(DEVICES))))
dev = DEVICES[board]
chip_rev = dev["chip_rev"]


def _resolve(path):
    if not os.path.isabs(path):
        path = os.path.join(env.subst("$PROJECT_DIR"), path)
    return os.path.normpath(path)


def _one(pattern, what):
    hits = sorted(glob.glob(pattern, recursive=True))
    if not hits:
        raise RuntimeError("airoc-btsdk: %s not found (%s)" % (what, pattern))
    return hits[0]


def _dev_path(rel):
    """Device-table path: "baselib:...", "bsp:...", else baselib-relative."""
    if rel.startswith("bsp:"):
        return os.path.join(bsp, rel[4:])
    if rel.startswith("baselib:"):
        rel = rel[8:]
    return os.path.join(baselib, rel)


def _platform_btp():
    if dev.get("btp"):
        return _dev_path(dev["btp"])
    hits = [h for h in sorted(glob.glob(
        os.path.join(baselib, "platforms", "*_OCF.btp")))
        if "MESH" not in os.path.basename(h)]
    if not hits:
        raise RuntimeError("airoc-btsdk: no OCF .btp in baselib platforms/")
    return hits[0]


def _pkg(name):
    """Install (if optional) and return a platform package directory."""
    platform = env.PioPlatform()
    path = platform.get_package_dir(name)
    if not path:
        installed = platform.install_package(name)
        path = installed if isinstance(installed, str) else \
            platform.get_package_dir(name)
    if not path:
        raise RuntimeError("airoc-btsdk: package %s not installed" % name)
    return path


# --- SDK locations -----------------------------------------------------------
mtb_shared = env.GetProjectOption("custom_airoc_mtb_shared", "")
if mtb_shared:
    sdk = _resolve(mtb_shared)
    baselib = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/baselib", chip_rev,
                                "*", "COMPONENT_" + chip_rev), "baselib")
    bsp = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/bsp",
                            "TARGET_" + dev["bsp"], "*"), "BSP")
    common = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/btsdk-common", "*"),
                  "btsdk-common")
    include = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/btsdk-include", "*"),
                   "btsdk-include")
    btstack = _one(os.path.join(sdk, "btstack", "*"), "btstack")
    ble = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/libraries/btsdk-ble", "*"),
               "btsdk-ble")
    tools_root = _one(os.path.join(sdk, "wiced_btsdk/dev-kit/btsdk-tools", "*"),
                      "btsdk-tools")
else:
    baselib = os.path.join(_pkg(dev["baselib_pkg"]), "COMPONENT_" + chip_rev)
    bsp = _pkg(dev["bsp_pkg"])
    common = _pkg("framework-airoc-btsdk-common")
    include = _pkg("framework-airoc-btsdk-include")
    btstack = _pkg("framework-airoc-btstack")
    ble = _pkg("framework-airoc-btsdk-ble")
    tools_root = _pkg("framework-airoc-btsdk-tools")
    for what, path in (("baselib", baselib), ("BSP", bsp)):
        if not os.path.isdir(path):
            raise RuntimeError("airoc-btsdk: %s missing at %s" % (what, path))

baselib_root = os.path.dirname(baselib)


def _patch_lib_paths():
    """Patch libs from baselib make/recipe/defines.mk
    (CY_<chip>_APP_PATCH_LIBS) -- linking every prebuilt .a collides."""
    import re
    names = []
    defines_mk = os.path.join(baselib, "make", "recipe", "defines.mk")
    if os.path.exists(defines_mk):
        with open(defines_mk) as f:
            for line in f:
                m = re.match(r"CY_%s_APP_PATCH_LIBS\s*\+=\s*(\S+)" % chip_rev,
                             line.strip())
                if m:
                    names.append(m.group(1))
    if not names:
        names = [os.path.basename(p) for p in sorted(glob.glob(
            os.path.join(baselib, "libraries", "prebuilt", "*.a")))]
    return [os.path.join(baselib, "libraries", "prebuilt", n)
            for n in names]
app = _resolve(env.subst("$PROJECT_SRC_DIR"))

# --- toolchain ---------------------------------------------------------------
gcc_bin = env.GetProjectOption("custom_airoc_gcc", "")
if gcc_bin:
    gcc_bin = _resolve(gcc_bin)
else:
    gcc_bin = os.path.join(_pkg("toolchain-gccarmnoneeabi"), "bin")
env.Replace(
    CC=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    CXX=os.path.join(gcc_bin, "arm-none-eabi-g++"),
    LINK=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    AR=os.path.join(gcc_bin, "arm-none-eabi-ar"),
    AS=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    OBJCOPY=os.path.join(gcc_bin, "arm-none-eabi-objcopy"),
    GDB=os.path.join(gcc_bin, "arm-none-eabi-gdb"),
)

# --- debug vs release ----------------------------------------------------------
# `build_type = debug` in platformio.ini (pio debug) compiles in the SWD
# pin mux + spar_debug_continue busy-wait (ENABLE_DEBUG, 002-20504) at
# -Og.  custom_airoc_enable_debug = 1/0 overrides either way.
build_type = env.GetProjectOption("build_type", "release").lower()
enable_debug = env.GetProjectOption(
    "custom_airoc_enable_debug", "1" if build_type == "debug" else "0") == "1"
opt = "-Og" if enable_debug else "-Os"

includes = [
    app,
    os.path.join(app, "COMPONENT_btstack_v1"),
    baselib_root,
    baselib,
    os.path.join(baselib, "WICED"),
    os.path.join(baselib, "WICED", "common"),
    os.path.join(baselib, "include"),
    os.path.join(baselib, "include", "hal"),
    os.path.join(baselib, "include", "internal"),
    os.path.join(baselib, "include", "stack"),
    os.path.join(baselib, "internal"),
    os.path.join(baselib, "internal", chip_rev),
    bsp,
    os.path.join(bsp, "COMPONENT_bsp_design_modus"),
    include,
    btstack,
    os.path.join(btstack, "wiced_include"),
    common,
    os.path.join(app, "generated"),
]
includes = [p for p in includes if os.path.isdir(p)]

bsp_macro = dev["bsp"].replace("-", "_")
defines = [
    "-DWICED_BT_TRACE_ENABLE",
    "-DWICED_HCI_TRANSPORT_UART=1", "-DWICED_HCI_TRANSPORT_SPI=2",
    "-DWICED_HCI_TRANSPORT=1", "-DUSE_32K_EXTERNAL_LPO=1",
    "-DDO_RF_CALIBRATION", "-DHCI_UART_MAX_BAUD=4000000",
    "-DHCI_UART_DEFAULT_BAUD=3000000", "-DKITPROG3_USE_2_STOP_BITS",
    "-DCY_PLATFORM_SWDCK=" + dev.get("swdck", "WICED_P02"),
    "-DCY_PLATFORM_SWDIO=" + dev.get("swdio", "WICED_P03"),
    "-DSS_LOCATION=0x%X" % dev["ss"], "-DVS_LOCATION=0x%X" % dev["vs"],
    "-DDS_LOCATION=0x%X" % dev["ds"], "-DDS2_LOCATION=0x%X" % dev["ds2"],
    "-DCYW%s=1" % chip_rev, "-DBCM%s=1" % chip_rev,
    "-DBCM%s=1" % dev["chip"], "-DCYW%s=1" % dev["chip"],
    "-DCHIP=%s" % dev["chip"], "-DAPP_CHIP=%s" % dev["chip"],
    "-DOTA_CHIP=%s" % dev["chip"],
    "-DCHIP_REV_A_%s=1" % chip_rev, "-DCOMPILER_ARM",
    "-DSPAR_APP_SETUP=" + dev.get("app_setup", "application_setup"),
    "-D__TARGET_CPU_" + dev.get("cpu_define", "CORTEX_M4"),
    "-D__ARMCC_VERSION=400677",
    "-DPLATFORM=%s" % bsp_macro, "-D%s" % bsp_macro,
    "-DCY_PATCH_ENTRIES_BASE=31",
    "-DWICED_SDK_MAJOR_VER=4", "-DWICED_SDK_MINOR_VER=8",
    "-DWICED_SDK_REV_NUMBER=0", "-DWICED_SDK_BUILD_NUMBER=5022",
    "-DSPAR_CRT_SETUP=spar_crt_setup",
    "-DCOMPONENT_%s" % chip_rev,
    "-DCOMPONENT_SOFTFP", "-DCOMPONENT_bsp_design_modus",
    "-DCOMPONENT_btstack_v1", "-DCY_SUPPORTS_DEVICE_VALIDATION",
    "-D%s" % dev["device"],
]
for _extra in dev.get("extra_defines", []):
    defines.append("-D" + _extra)
dev_name = env.GetProjectOption("custom_airoc_dev_name", "")
if dev_name:
    defines.append('-DDEV_NAME=\\"%s\\"' % dev_name)
if enable_debug:
    defines.append("-DENABLE_DEBUG=1")

cflag_file = _dev_path(dev.get(
    "cflag", "internal/%s/gcc/%s.cflag" % (chip_rev, chip_rev)))
cflags = [
    "-mfloat-abi=soft", "-mlong-calls", "-ffreestanding", "-fshort-wchar",
    "-g3", "-funsigned-char", "-ffunction-sections", "-Wall",
    "-Wno-strict-aliasing", "-mcpu=" + dev["cpu"], "-mthumb",
    "-mlittle-endian", opt, "-std=gnu11",
    "-Wno-unused-variable", "-Wno-unused-function",
]
if os.path.exists(cflag_file):
    cflags.append("@" + cflag_file)
pins = env.GetProjectOption("custom_airoc_pins", os.path.join(app, "airoc_pins.h"))
if pins and not os.path.isabs(pins):
    pins = _resolve(pins)
if pins and os.path.exists(pins):
    cflags += ["-include", pins]
env.Append(CCFLAGS=cflags + defines + ["-I" + p for p in includes])

# --- sources -------------------------------------------------------------------
custom_sources = env.GetProjectOption("custom_airoc_sources", "")
if custom_sources:
    sources = [env.File(_resolve(s.strip()))
               for s in custom_sources.split(",") if s.strip()]
else:
    patterns = [os.path.join(app, "*.c"),
                os.path.join(app, "COMPONENT_*", "*.c"),
                os.path.join(app, "generated", "*.c")]
    found = []
    for pat in patterns:
        found += sorted(glob.glob(pat))
    sources = [env.File(p) for p in found]
if not sources:
    raise RuntimeError("airoc-btsdk: no application sources under %s "
                       "(expected src/*.c; or set custom_airoc_sources)" % app)
# Pin definitions: generated from the BSP design.modus by
# builder/pins/gen_cycfg_pins.py (Device Configurator replacement;
# cycfg_pins.c/.h, cycfg_routing.h, cycfg.c/.h into the build dir).
# Override with custom_airoc_platform_pins = <path>|none, where
# <path> is either a .c file providing the platform_* symbols
# itself or a design.modus to generate from instead of the BSP's.
pins_opt = env.GetProjectOption("custom_airoc_platform_pins", "")
if pins_opt.lower() != "none":
    if pins_opt and not pins_opt.endswith(".modus"):
        pins_src = _resolve(pins_opt)
        if not os.path.exists(pins_src):
            raise RuntimeError(
                "airoc-btsdk: custom_airoc_platform_pins not found: %s"
                % pins_src)
        sources.append(env.File(pins_src))
    else:
        design = _resolve(pins_opt) if pins_opt else os.path.join(
            bsp, "COMPONENT_bsp_design_modus", "design.modus")
        if not os.path.exists(design):
            raise RuntimeError(
                "airoc-btsdk: no design.modus at %s (set "
                "custom_airoc_platform_pins to a design.modus, a .c "
                "file, or none)" % design)
        sys.path.insert(0, os.path.join(platform_dir, "builder", "pins"))
        import gen_cycfg_pins
        _mpn, _pins = gen_cycfg_pins.parse_design(design)
        _gen_dir = os.path.join(env.subst("$BUILD_DIR"), "generated")
        os.makedirs(_gen_dir, exist_ok=True)
        for _name, _text in sorted(gen_cycfg_pins.generate(
                _mpn, _pins, os.path.basename(design)).items()):
            with open(os.path.join(_gen_dir, _name), "w") as _f:
                _f.write(_text)
        env.Append(CPPPATH=[_gen_dir])
        sources.append(env.File(os.path.join(_gen_dir, "cycfg_pins.c")))
        sources.append(env.File(os.path.join(_gen_dir, "cycfg.c")))

# lib_installer.c: generated by SDK bt_gen_lib_installer.bash from the
# prebuilt patch libraries (recipe.mk CY_RECIPE_GENSRC).
_build_dir = env.subst("$BUILD_DIR")
os.makedirs(_build_dir, exist_ok=True)
_lib_installer = os.path.join(_build_dir, "lib_installer.c")
if os.path.exists(_lib_installer):
    os.remove(_lib_installer)
_patch_libs = _patch_lib_paths()
subprocess.check_call([
    shutil.which("bash") or "/bin/sh", "--norc", "--noprofile",
    os.path.join(baselib, "make", "scripts", "bt_gen_lib_installer.bash"),
    "--shell=/bin",
    "--scripts=" + os.path.join(baselib, "make", "scripts"),
    "--out=" + _lib_installer,
] + _patch_libs)
sources.append(env.File(_lib_installer))

# SDK platform sources every BTSDK app links.
for extra in (os.path.join(baselib, "WICED", "common", "spar_setup.c"),
              os.path.join(baselib, "platforms", "wiced_platform.c"),
              os.path.join(common, "factory_config_read.c"),
              os.path.join(common, "wiced_bt_utils.c")):
    if os.path.exists(extra):
        sources.append(env.File(extra))
    else:
        print("airoc-btsdk: WARNING SDK source missing: %s" % extra)

# --- libraries -------------------------------------------------------------------
libs_file = os.path.join(env.subst("$PROJECT_DIR"), "sdk_libs.txt")
if os.path.exists(libs_file):
    with open(libs_file) as f:
        libs = [line.strip() for line in f if line.strip()]
else:
    libs = _patch_lib_paths()
    libs += sorted(glob.glob(os.path.join(ble, "**", "*.a"), recursive=True))
if not libs:
    raise RuntimeError("airoc-btsdk: no prebuilt SDK libraries found")

# --- linker ----------------------------------------------------------------------
ld_opt = env.GetProjectOption("custom_airoc_linker_script", "")
if ld_opt:
    ld = _resolve(ld_opt)
elif os.path.exists(os.path.join(env.subst("$PROJECT_DIR"), "firmware.ld")):
    ld = os.path.join(env.subst("$PROJECT_DIR"), "firmware.ld")
elif dev.get("ld_defs"):
    # SDK linker script is generated by bt_pre_build.bash from the
    # patch symbols + BSP flash/RAM defines (recipe.mk CY_RECIPE_PREBUILD).
    build_dir = env.subst("$BUILD_DIR")
    os.makedirs(build_dir, exist_ok=True)
    ld = os.path.join(build_dir, "firmware.ld")
    if os.path.exists(ld):
        os.remove(ld)
    btp = _platform_btp()
    subprocess.check_call([
        shutil.which("bash") or "/bin/sh", "--norc", "--noprofile",
        os.path.join(baselib, "make", "scripts", "bt_pre_build.bash"),
        "--shell=/bin",
        "--scripts=" + os.path.join(baselib, "make", "scripts"),
        "--defs=BTP=%s %s" % (btp, dev["ld_defs"]),
        "--patch=" + _dev_path(dev.get(
            "patch_sym", "internal/%s/patches/patch.sym" % chip_rev)),
        "--ld=" + ld,
    ])
else:
    ld = _one(os.path.join(baselib, "**", "*.ld"), "linker script")
patch_sym = _dev_path(dev.get("patch_sym",
    "internal/%s/patches/patch.sym" % chip_rev))
mapfile = env.subst("$BUILD_DIR/${PROGNAME}.map")

linkflags = ["-mcpu=" + dev["cpu"], "-mthumb", "-mlittle-endian",
             "-Wl,-A,thumb", "-nostartfiles", "-Wl,--gc-sections",
             "-Wl,--entry=spar_crt_setup", "-Wl,--no-warn-mismatch",
             "-T" + ld, "-Wl,-Map=" + mapfile]
if os.path.exists(patch_sym):
    linkflags.append("-Wl,--just-symbols=" + patch_sym)
env.Append(LINKFLAGS=linkflags)
env.Replace(AIROC_LIBS=" ".join(libs))
env.Replace(LINKCOM="$LINK $LINKFLAGS -o $TARGET $SOURCES "
                    "-Wl,--start-group $AIROC_LIBS -Wl,--end-group")

# --- post-build: CGS -> download HEX (SDK helper, as an SCons action) -------------
app_name = env.GetProjectOption("custom_airoc_app_name", "firmware")
download_hex = os.path.join(env.subst("$BUILD_DIR"), app_name + "_download.hex")
bdaddr = env.GetProjectOption("custom_airoc_bdaddr", dev["bdaddr"])
bash = shutil.which("bash") or "/bin/sh"


def _platform_file(pattern, exclude=None):
    hits = [h for h in sorted(glob.glob(os.path.join(baselib, "platforms", pattern)))
            if not exclude or os.path.basename(h) != exclude]
    if not hits:
        raise RuntimeError("airoc-btsdk: no %s in baselib platforms/" % pattern)
    return hits[0]




def _tools_dir():
    import platform as _platform
    sub = {"Linux": "Linux64", "Darwin": "OSX"}.get(_platform.system(),
                                                    "Windows")
    cand = os.path.join(tools_root, sub)
    return cand if os.path.isdir(cand) else tools_root


def _postbuild(target, source, env):
    builddir = env.subst("$BUILD_DIR")
    elf = str(target[0])
    _ld_dest = os.path.join(builddir, app_name + ".ld")
    if os.path.abspath(ld) != os.path.abspath(_ld_dest):
        shutil.copyfile(ld, _ld_dest)
    if dev.get("cgs"):
        cgslist = " ".join(_dev_path(c) for c in dev["cgs"])
    else:
        cgslist = (os.path.join(baselib, "internal", chip_rev,
                                "patches", "patch.cgs")
                   + " " + _platform_file("*.cgs",
                                          exclude="static_patch.cgs"))
    args = [
        bash, "--norc", "--noprofile",
        os.path.join(baselib, "make", "scripts", "bt_post_build.bash"),
        "--shell=" + bash,
        "--cross=" + os.path.join(gcc_bin, "arm-none-eabi-"),
        "--scripts=" + os.path.join(baselib, "make", "scripts"),
        "--tools=" + _tools_dir(),
        "--builddir=" + builddir,
        "--elfname=" + os.path.basename(elf),
        "--appname=" + app_name,
        "--appver=0x00000000",
        "--hdf=" + _dev_path(dev.get(
            "hdf", "internal/%s/configdef%s.hdf" % (chip_rev, chip_rev))),
        "--entry=spar_crt_setup.entry",
        "--cgslist=" + cgslist,
        "--cgsargs=-O DLConfigBD_ADDRBase:" + bdaddr,
    ]
    # --sscgs only where the baselib actually ships a static-section CGS
    # (on-chip-flash parts); SFLASH/RAM recipes do not pass it.
    if dev.get("sscgs"):
        args.append("--sscgs=" + _dev_path(dev["sscgs"]))
    elif glob.glob(os.path.join(baselib, "platforms", "static_patch.cgs")):
        args.append("--sscgs=" + _platform_file("static_patch.cgs"))
    args += [
        "--btp=" + _platform_btp(),
        "--chip=" + chip_rev,
        "--target=" + dev["bsp"],
        "--id=" + (_dev_path(dev["idfile"]) if dev.get("idfile")
                   else _platform_file("*IDFILE*.txt")),
        "--overridebaudfile=" + (
            os.path.join(baselib, "platforms", "BAUDRATEFILE.txt")
            if os.path.exists(os.path.join(baselib, "platforms",
                                           "BAUDRATEFILE.txt"))
            else "/dev/null"),
        "--minidriver=" + _dev_path(dev.get(
            "minidriver_rel", "platforms/" + dev["minidriver"])),
    ]
    subprocess.check_call(args)
    if not os.path.exists(download_hex):
        raise RuntimeError("airoc-btsdk: post-build produced no %s"
                           % download_hex)


env["AIROC_POSTBUILD"] = _postbuild
env["AIROC_DOWNLOAD_HEX"] = download_hex
env["AIROC_SOURCES"] = sources
env["AIROC_DEVICE"] = dev
