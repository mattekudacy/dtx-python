# PyInstaller recipe for the installed app. Run from the repository root:
#   uv run pyinstaller --noconfirm packaging/drumfreaks.spec
import sys
from importlib.metadata import version
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = Path(SPECPATH).parent
VERSION = version("drumgame")
ICON = str(ROOT / "build" / "icon.png")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT), str(ROOT / "tools")],
    datas=collect_data_files("drumgame") + collect_data_files("certifi") + copy_metadata("drumgame"),
    # mido picks its backend by name at run time, so it is not found by itself
    hiddenimports=["mido.backends.rtmidi", "_cffi_backend"],
    excludes=["tkinter", "imageio_ffmpeg", "pytest"],
)
if sys.platform.startswith("linux"):
    # These must be the player's own: older copies stop newer graphics drivers and
    # sound servers from loading.
    system = ("libasound.so", "libstdc++.so", "libgcc_s.so")
    a.binaries = [b for b in a.binaries if not Path(b[0]).name.startswith(system)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="DrumFreaks",
    icon=ICON,
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="DrumFreaks")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="DrumFreaks.app",
        icon=ICON,
        bundle_identifier="io.github.mattekudacy.drumfreaks",
        version=VERSION,
        info_plist={
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.music-games",
        },
    )
