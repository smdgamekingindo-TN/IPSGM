# Build from the desktop/ directory:
#   pyinstaller --clean --noconfirm IPSGM.spec
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)
linux = sys.platform.startswith("linux")
# Windows keeps the legacy switch. Linux ships the Qt entry point only.
ctk_datas, ctk_binaries, ctk_hiddenimports = ([], [], []) if linux else collect_all("customtkinter")

a = Analysis(
    [str(ROOT / ("qt_main.py" if linux else "main.py"))],
    pathex=[str(ROOT)],
    binaries=ctk_binaries,
    datas=ctk_datas + [(str(ROOT / "assets" / "points"), "assets/points"), (str(ROOT / "ipsgm/ui/qml"), "ipsgm/ui/qml"), (str(ROOT / "assets" / "andhra_polytechnic.jpg"), "assets"), (str(ROOT / "migrations"), "migrations"), (str(ROOT / "assets" / "ipsgm_icon.png"), "assets"), (str(ROOT / "assets" / "ipsgm_icon.ico"), "assets")],
    hiddenimports=ctk_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "_tkinter", "customtkinter", "darkdetect", "PIL.ImageTk",
              "PIL.AvifImagePlugin", "PIL._avif"] if linux else [],
    noarchive=False,
)

if linux:
    # Fusion uses Qt's own widgets and file dialogs. Keep the X11, Wayland,
    # offscreen, and image plugins, without the optional GTK desktop theme.
    gtk_only = ("libgtk-3.", "libgdk-3.", "libgailutil-3.", "libglycin-")
    a.binaries = [
        entry for entry in a.binaries
        if not Path(entry[0]).name.startswith(gtk_only)
        and not entry[0].endswith("/libqgtk3.so")
    ]
    a.datas = [entry for entry in a.datas if "/translations/" not in entry[0]]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="IPSGM",
    icon=str(ROOT / "assets" / "ipsgm_icon.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=linux,
    upx=not linux,
    console=False,
    disable_windowed_traceback=False,
)
