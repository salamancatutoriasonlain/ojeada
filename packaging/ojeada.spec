# -*- mode: python ; coding: utf-8 -*-
# Empaquetado de Ojeada con PyInstaller para Windows (MSYS2) y macOS (Homebrew).
#   pyinstaller --noconfirm packaging/ojeada.spec
import os
import sys

HERE = os.path.dirname(os.path.abspath(SPEC))          # noqa: F821
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from ojeada import __version__  # noqa: E402

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

binaries = []
if IS_WIN:
    # ayudantes de GLib para lanzar procesos (voz, SyncTeX, editor de LaTeX)
    bindir = os.path.dirname(sys.executable)
    for name in os.listdir(bindir):
        if name.startswith("gspawn-") and name.endswith(".exe"):
            binaries.append((os.path.join(bindir, name), "."))

a = Analysis(                                           # noqa: F821
    [os.path.join(HERE, "ojeada_launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=[(os.path.join(ROOT, "data", "ojeada.svg"), "data"), (os.path.join(ROOT, "COPYING"), ".")],
    hiddenimports=["ojeada", "ojeada.app", "ojeada.window", "ojeada.organizer", "ojeada.catalog_render",
                   "ojeada.catalog_dialogs", "ojeada.features", "ojeada.selftest", "skimnotes_linux",
                   "gi.repository.Gtk", "gi.repository.Gdk", "gi.repository.GdkPixbuf", "gi.repository.Gio",
                   "gi.repository.GLib", "gi.repository.GObject", "gi.repository.Pango",
                   "gi.repository.PangoCairo", "gi.repository.Poppler", "cairo", "pikepdf", "PIL.Image"],
    hookspath=[os.path.join(HERE, "hooks")],
    hooksconfig={"gi": {"icons": ["Adwaita", "hicolor"], "themes": ["Adwaita"], "languages": ["es", "en"],
                        "module-versions": {"Gtk": "3.0", "Gdk": "3.0", "Poppler": "0.18"}}},
    excludes=["tkinter", "test", "unittest", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)                                       # noqa: F821

exe = EXE(                                              # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Ojeada",
    console=False,
    icon=os.path.join(HERE, "windows", "ojeada.ico") if IS_WIN else os.path.join(HERE, "macos", "ojeada.icns"),
    version=None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Ojeada", upx=False)  # noqa: F821

if IS_MAC:
    app = BUNDLE(                                       # noqa: F821
        coll,
        name="Ojeada.app",
        icon=os.path.join(HERE, "macos", "ojeada.icns"),
        bundle_identifier="org.ojeada.Ojeada",
        version=__version__,
        info_plist={
            "CFBundleName": "Ojeada",
            "CFBundleDisplayName": "Ojeada",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "NSHumanReadableCopyright": "© 2026 Cuco R. Estampa · GPL 3",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": os.environ.get("OJEADA_MACOS_MIN", "11.0"),
            "LSApplicationCategoryType": "public.app-category.productivity",
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Documento PDF",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["com.adobe.pdf"],
                "CFBundleTypeExtensions": ["pdf"],
            }],
        },
    )
