# -*- mode: python ; coding: utf-8 -*-
import os
import sys

sys.path.insert(0, SPECPATH)
from intrapaint.util.platform_tag import PLATFORM_TAG

# Bundled files keep their place in the package, so RESOURCE_ROOT (intrapaint/util/shared_constants.py) resolves to
# `intrapaint/` in the bundle too.
RESOURCES_DIR = 'intrapaint/resources'
# Only this platform's libmypaint. As binaries, PyInstaller also collects the libraries they link against.
LIBMYPAINT_DIR = f'intrapaint/lib/{PLATFORM_TAG}'

a = Analysis(
    ['IntraPaint.py'],
    pathex=[],
    binaries=[(f'{LIBMYPAINT_DIR}/*', LIBMYPAINT_DIR)],
    datas=[(RESOURCES_DIR, RESOURCES_DIR)],
    hiddenimports=['intrapaint.tools.mypaint_brush_tool', 'intrapaint.tools.fill_tool',
                   'intrapaint.tools.magic_wand_tool', 'sd_backend_client'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['Cython', 'setuptools', 'pyximport', 'PySide6.QtNetwork', 'PySide6.QtDBus'],
    noarchive=False,
    optimize=1,
)
if sys.platform.startswith('linux'):
    # Bundle only what the system can't be relied on to provide. libmypaint's json-c stays in, because not every
    # distro has the version it needs.
    a.exclude_system_libraries(list_of_exceptions=['libjson-c*'])

# Qt plugins IntraPaint never loads, which PySide6's hook collects anyway. libqvnc and libqtuiotouchplugin link
# libQt6Network, so dropping them removes nothing else; the virtual keyboard plugin keeps QtNetwork in the bundle.
# The PDF image-format plugin and QtSvg stay, because IntraPaint reads PDFs and SVG icons.
UNUSED_QT_PLUGINS = {'qvnc', 'qtuiotouchplugin'}


def _is_unused_qt_plugin(dest_name):
    stem = os.path.splitext(os.path.basename(dest_name))[0]
    return stem.removeprefix('lib') in UNUSED_QT_PLUGINS and 'plugins' in dest_name.replace('\\', '/').split('/')


a.binaries = TOC([entry for entry in a.binaries if not _is_unused_qt_plugin(entry[0])])
pyz = PYZ(a.pure)

# PyInstaller doesn't support Splash on macOS.
splash_items = []
if sys.platform.startswith(('win', 'linux')):
    splash = Splash(
        f'{RESOURCES_DIR}/IntraPaint_banner.jpg',
        binaries=a.binaries,
        datas=a.datas,
        text_pos=None,
        text_size=12,
        minify_script=True,
        always_on_top=True,
    )
    splash_items = [splash, splash.binaries]

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    *splash_items,
    [],
    name='IntraPaint',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[f'{RESOURCES_DIR}/icons/app_icon.png'],
)