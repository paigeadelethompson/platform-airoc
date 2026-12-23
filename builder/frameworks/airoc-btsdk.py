"""AIROC BTSDK framework for the platform-airoc PlatformIO platform.

Builds an AIROC Bluetooth SDK application with arm-none-eabi-gcc under SCons.
The SDK tree is a resolved ModusToolbox `mtb_shared` directory (see
tools/getlibs.py). No ModusToolbox make system is used.
"""
Import("env")

import glob
import os
import shutil
import subprocess


def _one(pattern):
    hits = sorted(glob.glob(pattern))
    if not hits:
        raise RuntimeError("airoc-btsdk: nothing matches %s" % pattern)
    return hits[0]


def _resolve(path):
    if not os.path.isabs(path):
        path = os.path.join(env.subst("$PROJECT_DIR"), path)
    return os.path.normpath(path)


sdk = _resolve(env.GetProjectOption("custom_airoc_mtb_shared"))
app = _resolve(env.subst("$PROJECT_SRC_DIR"))

baselib = _one(sdk + "/wiced_btsdk/dev-kit/baselib/20819A1/*/COMPONENT_20819A1")
baselib_root = os.path.dirname(baselib)
bsp = _one(sdk + "/wiced_btsdk/dev-kit/bsp/TARGET_CYW920819M2EVB-01/*")
common = _one(sdk + "/wiced_btsdk/dev-kit/btsdk-common/*")
include = _one(sdk + "/wiced_btsdk/dev-kit/btsdk-include/*")
btstack = _one(sdk + "/btstack/*")
ble = _one(sdk + "/wiced_btsdk/dev-kit/libraries/btsdk-ble/*")

gcc_bin = env.GetProjectOption(
    "custom_airoc_gcc", os.path.expanduser("~/.platformio/packages/toolchain-gccarmnoneeabi/bin"))
gcc_bin = _resolve(gcc_bin)
env.Replace(
    CC=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    CXX=os.path.join(gcc_bin, "arm-none-eabi-g++"),
    LINK=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    AR=os.path.join(gcc_bin, "arm-none-eabi-ar"),
    AS=os.path.join(gcc_bin, "arm-none-eabi-gcc"),
    OBJCOPY=os.path.join(gcc_bin, "arm-none-eabi-objcopy"),
)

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
    os.path.join(baselib, "internal", "20819A1"),
    bsp,
    os.path.join(bsp, "COMPONENT_bsp_design_modus"),
    include,
    btstack,
    os.path.join(btstack, "wiced_include"),
    common,
    os.path.join(app, "generated"),
]

defines = [
    "-DWICED_BT_TRACE_ENABLE", '-DDEV_NAME=\\"Hello\\"',
    "-DWICED_HCI_TRANSPORT_UART=1", "-DWICED_HCI_TRANSPORT_SPI=2",
    "-DWICED_HCI_TRANSPORT=1", "-DUSE_32K_EXTERNAL_LPO=1",
    "-DDO_RF_CALIBRATION", "-DHCI_UART_MAX_BAUD=4000000",
    "-DHCI_UART_DEFAULT_BAUD=3000000", "-DKITPROG3_USE_2_STOP_BITS",
    "-DCY_PLATFORM_SWDCK=WICED_P02", "-DCY_PLATFORM_SWDIO=WICED_P03",
    "-DSS_LOCATION=0x500000", "-DVS_LOCATION=0x500400",
    "-DDS_LOCATION=0x501400", "-DDS2_LOCATION=0x540000",
    "-DCYW20819A1=1", "-DBCM20819A1=1", "-DBCM20819=1", "-DCYW20819=1",
    "-DCHIP=20819", "-DAPP_CHIP=20819", "-DOTA_CHIP=20819",
    "-DCHIP_REV_A_20819A1=1", "-DCOMPILER_ARM",
    "-DSPAR_APP_SETUP=application_setup", "-D__TARGET_CPU_CORTEX_M4",
    "-D__ARMCC_VERSION=400677", "-DPLATFORM=CYW920819M2EVB_01",
    "-DCYW920819M2EVB_01", "-DCY_PATCH_ENTRIES_BASE=31",
    "-DWICED_SDK_MAJOR_VER=4", "-DWICED_SDK_MINOR_VER=8",
    "-DWICED_SDK_REV_NUMBER=0", "-DWICED_SDK_BUILD_NUMBER=5022",
    "-DSPAR_CRT_SETUP=spar_crt_setup", "-DCOMPONENT_20819A1",
    "-DCOMPONENT_SOFTFP", "-DCOMPONENT_bsp_design_modus",
    "-DCOMPONENT_btstack_v1", "-DCY_SUPPORTS_DEVICE_VALIDATION",
    "-DCYW20819A1KFBG",
]

# SWD hardware debugging (002-20504): ENABLE_DEBUG compiles in the SWD pin
# setup + attach busy-wait in wiced_platform_init (spar_utils.h). Off by
# default; set custom_airoc_enable_debug = 1 for debug builds. Note the
# app then pauses in the busy-wait loop until the debugger sets
# spar_debug_continue and continues it.
if env.GetProjectOption("custom_airoc_enable_debug", "0") == "1":
    defines.append("-DENABLE_DEBUG=1")

cflags = [
    "-mfloat-abi=soft", "-mlong-calls", "-ffreestanding", "-fshort-wchar",
    "-g3", "-funsigned-char", "-ffunction-sections", "-Wall",
    "-Wno-strict-aliasing", "-mcpu=cortex-m4", "-mthumb", "-mlittle-endian",
    "-Os", "-std=gnu11", "-Wno-unused-variable", "-Wno-unused-function",
    "@" + os.path.join(baselib, "internal", "20819A1", "gcc", "20819A1.cflag"),
]

env.Append(CCFLAGS=cflags + defines + ["-I" + p for p in includes])

sources = [
    env.File(os.path.join(app, "hello_sensor.c")),
    env.File(os.path.join(app, "COMPONENT_btstack_v1", "hello_sensor_gatt.c")),
    env.File(os.path.join(app, "COMPONENT_btstack_v1", "wiced_bt_cfg.c")),
    env.File(os.path.join(app, "generated", "lib_installer.c")),
    env.File(os.path.join(app, "cycfg_pins.c")),
    env.File(os.path.join(baselib, "WICED", "common", "spar_setup.c")),
    env.File(os.path.join(baselib, "platforms", "wiced_platform.c")),
    env.File(os.path.join(common, "factory_config_read.c")),
    env.File(os.path.join(common, "wiced_bt_utils.c")),
]

libs_file = os.path.join(env.subst("$PROJECT_DIR"), "sdk_libs.txt")
if os.path.exists(libs_file):
    with open(libs_file) as f:
        libs = [line.strip() for line in f if line.strip()]
else:
    libs = sorted(glob.glob(os.path.join(baselib, "libraries", "prebuilt", "*.a")))
    libs += sorted(glob.glob(os.path.join(ble, "**", "*.a"), recursive=True))

ld = _resolve(env.GetProjectOption("custom_airoc_linker_script", "firmware.ld"))
patch_sym = os.path.join(baselib, "internal", "20819A1", "patches", "patch.sym")
mapfile = env.subst("$BUILD_DIR/${PROGNAME}.map")

env.Append(
    LINKFLAGS=(
        ["-mcpu=cortex-m4", "-mthumb", "-mlittle-endian", "-Wl,-A,thumb",
         "-nostartfiles", "-Wl,--gc-sections",
         "-Wl,--entry=spar_crt_setup", "-Wl,--no-warn-mismatch",
         "-Wl,--just-symbols=" + patch_sym,
         "-T" + ld, "-Wl,-Map=" + mapfile]
    )
)

env.Replace(AIROC_LIBS=" ".join(libs))
env.Replace(LINKCOM="$LINK $LINKFLAGS -o $TARGET $SOURCES -Wl,--start-group $AIROC_LIBS -Wl,--end-group")

# ---------------------------------------------------------------------------
# Post-build: CGS -> download HEX/HCD (the SDK's own helper, no make)
# ---------------------------------------------------------------------------
app_name = "BLE_HelloSensor"
download_hex = os.path.join(env.subst("$BUILD_DIR"), app_name + "_download.hex")
bdaddr = env.GetProjectOption("custom_airoc_bdaddr", "20819A100000")
tools_root = _one(sdk + "/wiced_btsdk/dev-kit/btsdk-tools/*")
bash = shutil.which("bash") or "/bin/sh"


def _postbuild(target, source, env):
    builddir = env.subst("$BUILD_DIR")
    elf = str(target[0])
    shutil.copyfile(ld, os.path.join(builddir, app_name + ".ld"))
    args = [
        bash, "--norc", "--noprofile",
        os.path.join(baselib, "make", "scripts", "bt_post_build.bash"),
        "--shell=" + bash,
        "--cross=" + os.path.join(gcc_bin, "arm-none-eabi-"),
        "--scripts=" + os.path.join(baselib, "make", "scripts"),
        "--tools=" + tools_root,
        "--builddir=" + builddir,
        "--elfname=" + os.path.basename(elf),
        "--appname=" + app_name,
        "--appver=0x00000000",
        "--hdf=" + os.path.join(baselib, "internal", "20819A1", "configdef20819A1.hdf"),
        "--entry=spar_crt_setup.entry",
        "--cgslist=" + os.path.join(baselib, "internal", "20819A1", "patches", "patch.cgs")
        + " " + os.path.join(baselib, "platforms", "CYW208XXA1.cgs"),
        "--cgsargs=-O DLConfigBD_ADDRBase:" + bdaddr,
        "--sscgs=" + os.path.join(baselib, "platforms", "static_patch.cgs"),
        "--btp=" + os.path.join(baselib, "platforms", "208XX_OCF.btp"),
        "--chip=20819A1",
        "--target=CYW920819M2EVB-01",
        "--id=" + os.path.join(baselib, "platforms", "CYW208XXA1_IDFILE.txt"),
        "--overridebaudfile=/dev/null",
        "--minidriver=" + os.path.join(baselib, "platforms",
                                       "minidriver-20819A1-uart-patchram.hex"),
    ]
    subprocess.check_call(args)


env["AIROC_POSTBUILD"] = _postbuild
env["AIROC_DOWNLOAD_HEX"] = download_hex

env.Replace(AIROC_SOURCES=sources)
