# Build from the desktop/ directory:
#   pyinstaller --clean --noconfirm IPSGM.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)
ctk_datas, ctk_binaries, ctk_hiddenimports = collect_all("customtkinter")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=ctk_binaries,
    datas=ctk_datas + [(str(ROOT / "migrations"), "migrations"), (str(ROOT / "assets" / "ipsgm_icon.png"), "assets"), (str(ROOT / "assets" / "ipsgm_icon.ico"), "assets")],
    hiddenimports=ctk_hiddenimports,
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
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)
