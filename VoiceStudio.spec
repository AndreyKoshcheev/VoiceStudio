# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

project = Path(SPECPATH)
datas, binaries, hiddenimports = [], [], ['verify']
for package in ('piper', 'onnxruntime', 'imageio_ffmpeg', 'edge_tts', 'websockets'):
    package_datas, package_binaries, package_imports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_imports
for package in ('piper-tts', 'edge-tts'):
    datas += copy_metadata(package)

a = Analysis(
    [str(project/'src/boot.py')], pathex=[str(project/'src')], binaries=binaries,
    datas=datas, hiddenimports=hiddenimports, hookspath=[], hooksconfig={},
    runtime_hooks=[], excludes=['PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets',
    'PySide6.QtWebEngineQuick','PySide6.QtPdf','PySide6.QtPdfWidgets','tkinter','pytest'],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='VoiceStudio', debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          disable_windowed_traceback=False, icon=str(project/'app.ico'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='App')
