"""Punto de entrada único (lo usa el AppImage).

  SkimNotes.AppImage                     -> interfaz gráfica
  SkimNotes.AppImage archivo.pdf         -> interfaz gráfica con ese archivo
  SkimNotes.AppImage skimnotes VERBO ... -> herramienta skimnotes
  SkimNotes.AppImage skimpdf VERBO ...   -> herramienta skimpdf
  (también funciona con enlaces simbólicos llamados skimnotes / skimpdf)
"""

import os
import sys


def main():
    argv = list(sys.argv)
    prog = os.path.basename(os.environ.get("ARGV0", argv[0]))
    for name in ("skimnotes", "skimpdf"):
        if prog == name:
            return _run(name, [name] + argv[1:])
    if len(argv) > 1 and argv[1] in ("skimnotes", "skimpdf"):
        return _run(argv[1], argv[1:])
    if len(argv) > 1 and argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    from .gui import main as gui_main
    return gui_main(argv)


def _run(name, argv):
    if name == "skimnotes":
        from .cli_skimnotes import main as m
    else:
        from .cli_skimpdf import main as m
    return m(argv)


if __name__ == "__main__":
    sys.exit(main())
