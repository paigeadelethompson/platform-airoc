import os

from platformio.platform.base import PlatformBase


class PlatformairocPlatform(PlatformBase):
    def configure_debug_session(self, debug_config):
        # Replace the $PLATFORM_OPENOCD_DIR placeholder in the board's
        # debug server arguments with this platform's tools/openocd dir.
        server = debug_config.server or {}
        if "arguments" in server:
            openocd_dir = os.path.join(self.get_dir(), "tools", "openocd")
            server["arguments"] = [
                arg.replace("$PLATFORM_OPENOCD_DIR", openocd_dir)
                for arg in server["arguments"]
            ]
