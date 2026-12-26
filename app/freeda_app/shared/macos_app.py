"""Give a pywebview widget a real macOS app-bundle identity.

macOS labels a Dock tile from the process's *on-disk* bundle, so a plain
``python script.py`` inherits the shared Homebrew ``Python.app`` and the Dock
shows the generic rocket labelled "Python". Renaming the bundle in memory is not
enough - the label comes from disk.

``Identity.adopt`` copies the tiny, relocatable hosting ``Python.app`` under
``~/Library/Application Support/Freeda/`` as a rebranded ``<name>.app`` and
``exec``s into it. ``exec`` keeps the PID and process group, so a launcher's
running-process tracking is unaffected, and the Dock shows our name and icon from
the first frame. ``Identity.prepare`` is the fallback (in-memory rename + icon)
for when the bundle cannot be built, and ``Identity.on_gui_ready`` re-applies the
icon once the pywebview event loop is up.

Everything here is best-effort: off macOS, or on any failure, the widget simply
keeps running in place.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

APP_SUPPORT_ROOT = Path.home() / "Library" / "Application Support" / "Freeda"


def _host_python_app() -> Optional[Path]:
    """The ``Python.app`` bundle hosting this interpreter, if there is one."""
    try:
        from Foundation import NSBundle
        path = Path(NSBundle.mainBundle().bundlePath())
    except Exception:  # noqa: BLE001 - PyObjC ships with pywebview on macOS
        return None
    if path.suffix == ".app" and (path / "Contents" / "MacOS").is_dir():
        return path
    return None


def _bundle_executable(app: Path) -> Optional[Path]:
    """The executable declared by an app bundle's ``Info.plist``."""
    import plistlib

    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, ValueError):
        return None
    exe = app / "Contents" / "MacOS" / (info.get("CFBundleExecutable") or "Python")
    return exe if exe.is_file() else None


def _make_icns(icon: Path, dest: Path) -> bool:
    """Bake a PNG into ``dest`` (.icns) with ``iconutil``; best effort."""
    import subprocess
    import tempfile

    try:
        from PIL import Image
    except Exception:  # noqa: BLE001 - Pillow's native extension may be unavailable
        Image = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "icon.iconset"
            iconset.mkdir()
            for size in (16, 32, 128, 256, 512):
                for scale, suffix in ((1, ""), (2, "@2x")):
                    target = iconset / f"icon_{size}x{size}{suffix}.png"
                    if Image is not None:
                        with Image.open(icon) as source:
                            source.convert("RGBA").resize((size * scale, size * scale)).save(target)
                    else:
                        done = subprocess.run(
                            ["sips", "-s", "format", "png", "-z", str(size * scale), str(size * scale),
                             str(icon), "--out", str(target)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                        )
                        if done.returncode != 0 or not target.is_file():
                            return False
            done = subprocess.run(
                ["iconutil", "-c", "icns", str(iconset), "-o", str(dest)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            return done.returncode == 0 and dest.is_file()
    except Exception:  # noqa: BLE001 - a missing icon must never break playback
        return False


@dataclass(frozen=True)
class Identity:
    """One widget's macOS Dock identity: its name, bundle id and icon."""

    name: str
    bundle_id: str
    icons: Sequence[str] = ()
    script: str = ""          # the entry script (pass ``__file__``)
    support_root: Path = APP_SUPPORT_ROOT

    # -- paths -------------------------------------------------------------
    @property
    def entry_script(self) -> Path:
        return Path(self.script or (sys.argv[0] if sys.argv else "")).resolve()

    @property
    def app_path(self) -> Path:
        return self.support_root / f"{self.name}.app"

    @property
    def _marker(self) -> Path:
        return self.support_root / f".{self.bundle_id}.source"

    def icon_path(self) -> Optional[Path]:
        """The first existing icon beside the entry script or at the repo root.

        Entry scripts migrated into freeda_app/surfaces while the generated
        icon PNGs are written at the checkout root by scripts/icons/*.
        """
        here = self.entry_script.parent
        try:
            from freeda_app.paths import assets_dir, repo_root

            roots = (here, assets_dir(), repo_root())
        except Exception:
            roots = (here,)
        for name in self.icons:
            for base in roots:
                candidate = base / name
                if candidate.is_file():
                    return candidate
        return None

    # -- bundle build / re-exec -------------------------------------------
    def _build(self, src: Path) -> None:
        """Copy ``src`` (the hosting Python.app) to ``app_path`` and rebrand it."""
        import plistlib
        import shutil

        target = self.app_path
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp, symlinks=True)

        info_path = tmp / "Contents" / "Info.plist"
        info = plistlib.loads(info_path.read_bytes())
        info["CFBundleName"] = self.name
        info["CFBundleDisplayName"] = self.name
        info["CFBundleIdentifier"] = self.bundle_id
        info.setdefault("CFBundleExecutable", "Python")

        icon = self.icon_path()
        if icon is not None:
            resources = tmp / "Contents" / "Resources"
            resources.mkdir(parents=True, exist_ok=True)
            if _make_icns(icon, resources / "app.icns"):
                info["CFBundleIconFile"] = "app.icns"

        info_path.write_bytes(plistlib.dumps(info))
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)

    def adopt(self, extra_args: Sequence[str] = ()) -> None:
        """Re-exec inside a real ``<name>.app`` so the Dock shows our name."""
        if sys.platform != "darwin":
            return
        try:
            from Foundation import NSBundle
            current = Path(NSBundle.mainBundle().bundlePath())
        except Exception:  # noqa: BLE001
            return
        target = self.app_path
        try:
            if current.resolve() == target.resolve():
                return  # already running as our app
        except Exception:  # noqa: BLE001
            pass

        src = _host_python_app()
        if src is None:
            return

        try:
            stamp = f"{src}|{(src / 'Contents' / 'Info.plist').stat().st_mtime}"
        except OSError:
            stamp = str(src)
        try:
            fresh = self._marker.read_text().strip() == stamp
        except OSError:
            fresh = False

        exe = _bundle_executable(target) if target.exists() else None
        if exe is None or not fresh:
            try:
                self._build(src)
                self._marker.write_text(stamp)
            except Exception:  # noqa: BLE001 - fall back to running in place
                return
            exe = _bundle_executable(target)
            if exe is None:
                return

        env = dict(os.environ)
        site = next((p for p in sys.path if p.endswith("site-packages")), None)
        if site:
            parts = [site] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
            env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
        script = str(self.entry_script)
        try:
            os.execve(str(exe), [str(exe), script, *extra_args], env)
        except OSError:
            return  # running in place still gets the runtime icon

    # -- runtime fallbacks -------------------------------------------------
    def set_icon(self) -> None:
        icon = self.icon_path()
        if icon is None:
            return
        try:
            from AppKit import NSApplication, NSImage
        except Exception:  # noqa: BLE001 - PyObjC ships with pywebview on macOS
            return
        image = NSImage.alloc().initWithContentsOfFile_(str(icon))
        if image is None:
            return
        image.setSize_((128.0, 128.0))
        NSApplication.sharedApplication().setApplicationIconImage_(image)

    def retitle_menu(self) -> None:
        """Point the application menu at our name."""
        try:
            from AppKit import NSApplication
        except Exception:  # noqa: BLE001
            return
        menu = NSApplication.sharedApplication().mainMenu()
        if menu is not None and menu.numberOfItems() > 0:
            item = menu.itemAtIndex_(0)
            if item is not None:
                item.setTitle_(self.name)

    def prepare(self) -> None:
        """Rename the in-memory bundle and set the icon before the GUI starts.

        Fallback for when ``adopt`` could not build the bundle: rename the
        in-memory bundle *before* anything touches AppKit, because macOS freezes
        the name when the ``NSApplication`` is created.
        """
        if sys.platform != "darwin":
            return
        try:
            from Foundation import NSBundle
            bundle = NSBundle.mainBundle()
            for info in (bundle.localizedInfoDictionary(), bundle.infoDictionary()):
                if info is not None:
                    info["CFBundleName"] = self.name
                    info["CFBundleDisplayName"] = self.name
        except Exception:  # noqa: BLE001 - a cosmetic rename, never fatal
            pass
        self.set_icon()

    def on_gui_ready(self) -> None:
        """pywebview start callback; runs off-thread, so hop to the main one."""
        if sys.platform != "darwin":
            return

        def _apply() -> None:
            self.set_icon()
            self.retitle_menu()

        try:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(_apply)
        except Exception:  # noqa: BLE001
            _apply()
