# gi.repository.Poppler no existe como archivo: se registra como módulo en tiempo de ejecución.
def pre_safe_import_module(api):
    api.add_runtime_module(api.module_name)
