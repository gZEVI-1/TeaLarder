# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller-профиль desktop-сборки Tea Larder 1.0.0.

По умолчанию собирается onedir (быстрый старт, понятная диагностика).
Один файл включается переменной окружения TEALARDER_ONEFILE=1.
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]
ONEFILE = os.environ.get("TEALARDER_ONEFILE") == "1"
CONSOLE = os.environ.get("TEALARDER_CONSOLE") == "1"

datas = [
    (str(ROOT / "Catalog" / "templates"), "Catalog/templates"),
    (str(ROOT / "Catalog" / "static"), "Catalog/static"),
    (str(ROOT / "staticfiles"), "staticfiles"),
    (str(ROOT / "deploy" / "tealarder-selfsigned.crt"), "deploy"),
    (str(ROOT / "packaging" / "pyinstaller" / "tealarder.ico"), "packaging/pyinstaller"),
    (str(ROOT / "logos-design" / "logo-light.png"), "logos-design"),
    (str(ROOT / "VERSION"), "."),
]

hiddenimports = [
    "tea_runtime",
    "tea_client",
    "desktop_showcase",
    "desktop_table",
    "waitress",
    "waitress.server",
    "waitress.task",
    "waitress.channel",
    "rest_framework",
    "rest_framework.authentication",
    "rest_framework.permissions",
    "corsheaders",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.db.backends.sqlite3",
    "keyring.backends.Windows",
    "qrcode.image.pil",
    "PIL._tkinter_finder",
]
hiddenimports += collect_submodules("Catalog")

a = Analysis(
    [str(ROOT / "tealarder_app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

# Django-хук складывает в пакет db.sqlite3 из корня проекта; личные данные
# и .env в поставку попадать не должны.
a.datas = [
    entry
    for entry in a.datas
    if Path(entry[0]).name not in {"db.sqlite3", ".env"}
]

pyz = PYZ(a.pure)

common = dict(
    name="TeaLarder",
    debug=os.environ.get("TEALARDER_BOOTLOADER_DEBUG") == "1",
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=CONSOLE,
    disable_windowed_traceback=False,
    icon=str(ROOT / "packaging" / "pyinstaller" / "tealarder.ico"),
    version=str(ROOT / "packaging" / "pyinstaller" / "version_info.txt"),
)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        runtime_tmpdir=None,
        **common,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        **common,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="TeaLarder",
    )
