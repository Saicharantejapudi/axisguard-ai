# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec file for building standalone Windows executable of AxisGuard."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files

project_root = Path(SPECPATH)

mp_datas, mp_binaries, mp_hiddenimports = collect_all("mediapipe")
ctk_datas = collect_data_files("customtkinter")

datas = [
    *mp_datas,
    *ctk_datas,
    (str(project_root / "assets"), "assets"),
]

models_dir = project_root / "models"
if models_dir.is_dir():
    for task_file in models_dir.glob("*.task"):
        datas.append((str(task_file), "models"))

hiddenimports = [
    *mp_hiddenimports,
    "pystray._win32",
    "PIL._tkinter_finder",
    "winotify",
    "pygame",
]

excludes = [
    "pytest",
    "IPython",
    "jupyter",
    "notebook",
    "tkinter.test",
]

a = Analysis(
    [str(project_root / "axisguard" / "__main__.py")],
    pathex=[str(project_root)],
    binaries=mp_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AxisGuard",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=False,
    icon=str(project_root / "assets" / "axisguard.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AxisGuard",
)
