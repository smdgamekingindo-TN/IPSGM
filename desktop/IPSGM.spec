# Build from the desktop/ directory:
#   pyinstaller --clean --noconfirm IPSGM.spec
# The packaged production application now launches through the PySide6 entry point.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)
qt_datas, qt_binaries, qt_hiddenimports = collect_all("PySide6")

a = Analysis(
    [str(ROOT / "qt_main.py")],
    pathex=[str(ROOT)],
    binaries=qt_binaries,
    datas=qt_datas + [
        (str(ROOT / "migrations"), "migrations"),
        (str(ROOT / "assets" / "ipsgm_icon.png"), "assets"),
        (str(ROOT / "assets" / "ipsgm_icon.ico"), "assets"),
    ],
    hiddenimports=qt_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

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
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
