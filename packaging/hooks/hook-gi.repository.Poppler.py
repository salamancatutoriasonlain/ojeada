# Recoge la biblioteca de introspección de Poppler (Poppler-0.18.typelib) y sus DLL/dylib.
try:
    from PyInstaller.utils.hooks.gi import GiModuleInfo

    def hook(hook_api):
        info = GiModuleInfo("Poppler", "0.18")
        if not info.available:
            return
        binaries, datas, hiddenimports = info.collect_typelib_data()
        hook_api.add_datas(datas)
        hook_api.add_binaries(binaries)
        hook_api.add_imports(*hiddenimports)
except ImportError:  # PyInstaller antiguo
    from PyInstaller.utils.hooks import get_gi_typelibs
    binaries, datas, hiddenimports = get_gi_typelibs("Poppler", "0.18")
