import os
import shutil

from platformio.platform.base import PlatformBase


class PlatformairocPlatform(PlatformBase):
    def configure_debug_session(self, debug_config):
        # Attach-only SWD: board JSON carries init_cmds (halt +
        # spar_debug_continue=1), no load/reset.  Here we only resolve
        # the OpenOCD config path and executable.
        server = debug_config.server or {}
        if "arguments" in server:
            openocd_dir = os.path.join(self.get_dir(), "tools", "openocd")
            server["arguments"] = [
                arg.replace("$PLATFORM_OPENOCD_DIR", openocd_dir)
                for arg in server["arguments"]
            ]
        if server.get("executable") == "openocd" and not shutil.which("openocd"):
            try:
                pkg = self.get_package_dir("tool-openocd")
            except Exception:
                self.install_package("tool-openocd")
                pkg = self.get_package_dir("tool-openocd")
            for cand in (os.path.join(pkg, "bin", "openocd"),
                         os.path.join(pkg, "openocd")):
                if os.path.exists(cand):
                    server["executable"] = cand
                    break
