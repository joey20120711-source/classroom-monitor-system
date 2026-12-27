# -*- mode: python ; coding: utf-8 -*-
"""Slim PyInstaller spec for Classroom Monitor v5.0.

- Collects MediaPipe runtime graphs/models + local pose tflite models
- Bundles locales/ and models/ while keeping data/ external for safe upgrades
- Excludes unused heavy packages (jax, jaxlib, scipy, pandas, torch, tensorflow)
"""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

mp_datas = collect_data_files('mediapipe')

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=mp_datas + [
        ('locales', 'locales'),
        ('models', 'models'),
        ('models/pose_detection.tflite', 'mediapipe/modules/pose_detection'),
        ('models/pose_landmark_lite.tflite', 'mediapipe/modules/pose_landmark'),
    ],
    hiddenimports=[
        'mediapipe.python.solutions.face_detection',
        'mediapipe.python.solutions.face_mesh',
        'mediapipe.python.solutions.hands',
        'mediapipe.python.solutions.pose',
        'reportlab.pdfbase.cidfonts',
        'reportlab.graphics.charts.lineplots',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'jax', 'jaxlib', 'scipy', 'pandas',
        'pytest', 'IPython', 'notebook', 'torch', 'tensorflow',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ClassMonitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='ClassMonitor',
)
