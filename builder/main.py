"""platform-airoc SCons builder: pio run / -t upload / debug entry points.

Upload uses the platform-internal HCI tool (tools/cyw_hci.py); there is
no PlatformIO-native equivalent for the AIROC download protocol.  It is
invoked only through the upload target, with recovery reset + chip
erase defaults.  custom_upload_args appends flasher options
(e.g. --reset-method prompt, --no-erase).  board=psoc5lp instead
uploads the built .cyacd via builder/psoc5lp/bootloader_host.py
(stock HID bootloader, app slot from custom_psoc5lp_app_slot).
"""
import os
import sys

from platformio.builder.tools.pioupload import AutodetectUploadPort
from SCons.Script import (AlwaysBuild, COMMAND_LINE_TARGETS, Default,
                          DefaultEnvironment)

env = DefaultEnvironment()
if "upload" in COMMAND_LINE_TARGETS and env.subst("$BOARD") != "psoc5lp":
    # psoc5lp upload is USB HID (bootloader_host.py), no serial port.
    AutodetectUploadPort(env)
env.Replace(PROGNAME="firmware")

platform_dir = env.PioPlatform().get_dir()
sys.path.insert(0, os.path.join(platform_dir, "builder"))
from devices import DEVICES

board_name = env.subst("$BOARD")
framework = "psoc5lp.py" if board_name == "psoc5lp" else "airoc-btsdk.py"
env.SConscript(os.path.join(platform_dir, "builder", "frameworks",
                            framework), exports="env")

program = env.Program("$BUILD_DIR/${PROGNAME}.elf", env.get("AIROC_SOURCES", []))
env.Replace(FIRMWARE=program)
if env.get("AIROC_POSTBUILD"):
    env.AddPostAction(program, env.Action(env["AIROC_POSTBUILD"],
                                          "Generating AIROC download image"))

# Upload image: explicit custom_upload_image wins (prebuilt HEX projects),
# otherwise the post-build download HEX from this build.
image = env.GetProjectOption("custom_upload_image", "")
if image:
    if not os.path.isabs(image) and not image.startswith("$"):
        image = os.path.join(env.subst("$PROJECT_DIR"), image)
else:
    image = env.get("AIROC_DOWNLOAD_HEX", "")

board = env.subst("$BOARD")
dev = DEVICES.get(board, {})
mini_path = os.path.join(platform_dir, "tools", "minidrivers",
                         dev.get("minidriver",
                                 "minidriver-20819A1-uart-patchram.hex"))
extra = env.GetProjectOption("custom_upload_args", "")

if board_name == "psoc5lp":
    # Program the built .cyacd through the stock HID bootloader into
    # its app slot (custom_psoc5lp_app_slot; slot 2 keeps stock
    # KitProg3 in app1).  bootloader_host.py slot-validates the
    # image before opening the device and refuses to overwrite the
    # active app.  custom_upload_args appends host options
    # (e.g. --set-active-first, --report-id N).
    _slot = env.get("PSOC5LP_APP_SLOT")
    env.Replace(UPLOADCMD=(
        '"%s" "%s" "$BUILD_DIR/${PROGNAME}.cyacd"%s %s'
        % (sys.executable,
           os.path.join(platform_dir, "builder", "psoc5lp",
                        "bootloader_host.py"),
           " --slot %d" % _slot if _slot else "", extra)))
else:
    env.Replace(UPLOADCMD=(
        '"%s" "%s" --port "$UPLOAD_PORT" --minidriver "%s" flash --image "%s" %s'
        % (sys.executable, os.path.join(platform_dir, "tools", "cyw_hci.py"),
           mini_path, image, extra)))

upload = env.Alias("upload", program,
                   env.VerboseAction("$UPLOADCMD", "Uploading AIROC firmware"))
AlwaysBuild(upload)
Default(program)
