"""platform-airoc SCons builder: pio run / -t upload / debug entry points.

Upload uses the platform-internal HCI tool (tools/cyw_hci.py); there is
no PlatformIO-native equivalent for the AIROC download protocol.  It is
invoked only through the upload target, with recovery reset + chip
erase defaults.  custom_upload_args appends flasher options
(e.g. --reset-method prompt, --no-erase).
"""
import os
import sys

from platformio.builder.tools.pioupload import AutodetectUploadPort
from SCons.Script import (AlwaysBuild, COMMAND_LINE_TARGETS, Default,
                          DefaultEnvironment)

env = DefaultEnvironment()
if "upload" in COMMAND_LINE_TARGETS:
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
    env.Replace(UPLOADCMD='fw-loader --update-kp3  # uses kp-firmware/KitProg3.cyacd; replace with built firmware.cyacd first, stock backed up')
else:
    env.Replace(UPLOADCMD=(
        '"%s" "%s" --port "$UPLOAD_PORT" --minidriver "%s" flash --image "%s" %s'
        % (sys.executable, os.path.join(platform_dir, "tools", "cyw_hci.py"),
           mini_path, image, extra)))

upload = env.Alias("upload", program,
                   env.VerboseAction("$UPLOADCMD", "Uploading AIROC firmware"))
AlwaysBuild(upload)
Default(program)
