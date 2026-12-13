# Build from the desktop/ directory:
#   pyinstaller --clean --noconfirm IPSGM.spec
# Keep this spec dependency-driven: PyInstaller's PySide6 hooks collect only
# the Qt modules and platform plugins reached from qt_main.py.
from pathlib import Path
import os

ROOT = Path(SPECPATH)

a = Analysis(
    [str(ROOT / "qt_main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "migrations"), "migrations"),
        (str(ROOT / "assets" / "ipsgm_icon.png"), "assets"),
        (str(ROOT / "assets" / "ipsgm_icon.ico"), "assets"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # The production Qt launcher does not use the retained CustomTkinter
    # rollback UI. Excluding Tk also prevents its unused runtime being bundled.
    excludes=[
        "tkinter",
        "_tkinter",
        "customtkinter",
        "darkdetect",
        "PySide6.Qt3DAnimation",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DExtras",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DRender",
        "PySide6.QtBluetooth",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtGraphs",
        "PySide6.QtHttpServer",
        "PySide6.QtLocation",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtNetworkAuth",
        "PySide6.QtNfc",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtPositioning",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.QtRemoteObjects",
        "PySide6.QtScxml",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtSpatialAudio",
        "PySide6.QtTest",
        "PySide6.QtWebChannel",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebSockets",
        "PySide6.QtXml",
    ],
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
    # Strip ELF debug symbols on Linux; Windows ignores this option.
    strip=(os.name != "nt"),
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
