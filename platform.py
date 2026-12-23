import json
import os
import re
import shutil
import subprocess

from platformio.platform.base import PlatformBase


class PlatformairocPlatform(PlatformBase):
    def get_package_spec(self, name, version=None):
        # SDK packages: version is a git URL#tag, not a semver
        # requirement -- carry it as the spec URI.
        version = version or (self.packages.get(name) or {}).get("version", "")
        if name.startswith("framework-airoc-") and ".git" in version:
            from platformio.package.meta import PackageSpec
            return PackageSpec(name=name, uri=version)
        return super().get_package_spec(name, version)

    def install_package(self, name, spec=None, force=False):
        # Infineon BTSDK repos carry no package.json, so PlatformIO's
        # git-package installer rejects them.  Clone the pinned tag
        # into the packages dir ourselves and synthesize the manifest
        # + .piopm metadata pio expects.  SDK version selection stays
        # platform_packages pinning (version = git URL#tag).
        version = (self.packages.get(name) or {}).get("version", "")
        if spec is not None and getattr(spec, "uri", None):
            version = spec.uri
        if not name.startswith("framework-airoc-") or ".git" not in version:
            return super().install_package(name, spec=spec, force=force)
        url, _, tag = version.partition("#")
        packages_dir = self.config.get("platformio", "packages_dir")
        dest = os.path.join(packages_dir, name)
        marker = os.path.join(dest, ".airoc-sdk-tag")
        if not force and os.path.isdir(dest):
            try:
                with open(marker) as f:
                    if f.read().strip() == version:
                        return dest
            except OSError:
                pass
            shutil.rmtree(dest)
        print("airoc: installing %s (%s)" % (name, version))
        cmd = ["git", "clone", "--depth", "1"]
        if tag:
            cmd += ["--branch", tag]
        cmd += [url, dest]
        subprocess.check_call(cmd)
        parts = [x for x in re.findall(r"[0-9]+", tag)][:3]
        while len(parts) < 3:
            parts.append("0")
        semver = ".".join(parts)
        with open(os.path.join(dest, "package.json"), "w") as f:
            json.dump({"name": name, "version": semver}, f)
        with open(os.path.join(dest, ".piopm"), "w") as f:
            json.dump({
                "type": "framework",
                "name": name,
                "version": semver,
                "spec": {"owner": None, "id": None, "name": name,
                         "requirements": None, "uri": version},
            }, f)
        with open(marker, "w") as f:
            f.write(version + "\n")
        return dest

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
