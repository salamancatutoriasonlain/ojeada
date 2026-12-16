"""Punto de entrada de los ejecutables de Windows y macOS (PyInstaller)."""
import os
import sys

if getattr(sys, "frozen", False):
    base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    if sys.platform.startswith("win"):
        # tema y escala de GTK razonables en Windows
        os.environ.setdefault("GTK_CSD", "0")
    elif sys.platform == "darwin":
        # las apps gráficas del Mac no heredan el PATH de la terminal: TeX y Homebrew
        extra = ["/Library/TeX/texbin", "/opt/homebrew/bin", "/usr/local/bin"]
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", "/usr/bin:/bin")] + extra)

from ojeada.app import main  # noqa: E402

sys.exit(main())
