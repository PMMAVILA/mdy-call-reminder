# Override del hook de pyinstaller-hooks-contrib para webrtcvad.
#
# El hook contrib hace copy_metadata('webrtcvad'), pero en Windows el paquete
# se instala como "webrtcvad-wheels" (el módulo se llama webrtcvad, pero la
# distribución/metadata es webrtcvad-wheels). Eso hace que copy_metadata falle
# con PackageNotFoundError y aborte el build. Este hook, al estar en
# --additional-hooks-dir, tiene precedencia y reemplaza al contrib: copia la
# metadata del nombre correcto (o ninguna, sin romper).
from PyInstaller.utils.hooks import copy_metadata

datas = []
for _dist in ("webrtcvad-wheels", "webrtcvad"):
    try:
        datas = copy_metadata(_dist)
        break
    except Exception:
        datas = []
