import os
import sys

from platformio.builder.tools.pioupload import AutodetectUploadPort
from SCons.Script import AlwaysBuild, Default, DefaultEnvironment

env = DefaultEnvironment()
AutodetectUploadPort(env)
env.Replace(PROGNAME="firmware")

platform_dir = env.PioPlatform().get_dir()
env.SConscript(os.path.join(platform_dir, "builder", "frameworks", "airoc-btsdk.py"),
               exports="env")

program = env.Program("$BUILD_DIR/${PROGNAME}.elf", env.get("AIROC_SOURCES", []))
env.Replace(FIRMWARE=program)
if env.get("AIROC_POSTBUILD"):
    env.AddPostAction(program, env.Action(env["AIROC_POSTBUILD"],
                                         "Generating AIROC download image"))

image = env.GetProjectOption("custom_upload_image",
                             env.get("AIROC_DOWNLOAD_HEX", "firmware/app.hex"))
if image and not image.startswith("/") and not image.startswith("$"):
    image = os.path.join(env.subst("$PROJECT_DIR"), image)
extra = env.GetProjectOption("custom_upload_args", "")

board = env.subst("$BOARD")
minidriver = ("minidriver-20820A1-uart-patchram.hex" if board == "cyw20820"
              else "minidriver-20819A1-uart-patchram.hex")
mini_path = os.path.join(platform_dir, "tools", "minidrivers", minidriver)

env.Replace(
    UPLOADCMD=('%s "%s" --port "$UPLOAD_PORT" --minidriver "%s" flash --image "%s" %s') %
              (sys.executable,
               os.path.join(platform_dir, "tools", "cyw_hci.py"), mini_path, image, extra)
)

upload = env.Alias("upload", program, env.VerboseAction("$UPLOADCMD", "Uploading CYW208xx firmware"))
AlwaysBuild(upload)
Default(program)
