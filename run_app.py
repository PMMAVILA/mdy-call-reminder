"""Lanzador para empaquetar la app con PyInstaller (importa el paquete v2)."""
import sys

from v2 import app

if __name__ == "__main__":
    sys.exit(app.main())
