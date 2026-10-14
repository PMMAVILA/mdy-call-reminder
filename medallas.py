# =====================================================
# MDY CALL REMINDER - MEDALLAS (imagenes y animaciones en Tkinter)
# =====================================================
# Assets en assets/medallas/ (generados por tools/medallas/):
#   <id>.png              256x256 estatica
#   <id>_bloqueada.png    256x256 gris con candado (aun no ganada)
#   <id>_brillo.png       tira de 24 cuadros de 128x128 (destello en bucle)
#   <id>_desbloqueo.png   tira de 30 cuadros de 192x192 (al ganarla)
# Tkinter no reproduce GIF con transparencia real ni APNG, asi que las
# animaciones son tiras de cuadros PNG que se recortan con PIL y se pasan
# por un tk.Label con after().
import os

from PIL import Image, ImageTk

import kpi_rachas

CUADROS_BRILLO = 24
CUADROS_DESBLOQUEO = 30
MS_BRILLO = 70
MS_DESBLOQUEO = 40

_cache = {}


def _ruta(base_dir, nombre):
    return os.path.join(base_dir, "assets", "medallas", nombre)


def _abrir(base_dir, nombre):
    clave = ("img", base_dir, nombre)
    if clave not in _cache:
        try:
            _cache[clave] = Image.open(_ruta(base_dir, nombre)).convert("RGBA")
        except Exception:
            _cache[clave] = None
    return _cache[clave]


def imagen(base_dir, medalla_id, tam, bloqueada=False):
    """ImageTk de la medalla estatica (o bloqueada) al tamano pedido, o None."""
    nombre = f"{medalla_id}_bloqueada.png" if bloqueada else f"{medalla_id}.png"
    clave = ("tk", base_dir, nombre, tam)
    if clave not in _cache:
        im = _abrir(base_dir, nombre)
        _cache[clave] = ImageTk.PhotoImage(im.resize((tam, tam), Image.LANCZOS)) if im else None
    return _cache[clave]


def _cuadros(base_dir, medalla_id, tipo, tam):
    clave = ("cuadros", base_dir, medalla_id, tipo, tam)
    if clave not in _cache:
        tira = _abrir(base_dir, f"{medalla_id}_{tipo}.png")
        n = CUADROS_BRILLO if tipo == "brillo" else CUADROS_DESBLOQUEO
        if tira is None:
            _cache[clave] = []
        else:
            lado = tira.height
            _cache[clave] = [ImageTk.PhotoImage(tira.crop((i * lado, 0, (i + 1) * lado, lado))
                                                .resize((tam, tam), Image.LANCZOS)) for i in range(n)]
    return _cache[clave]


class MedallaAnimada:
    """Pone una medalla en 'label' (tk.Label) y la anima.
    modo="brillo": bucle con pausa entre destellos. modo="desbloqueo": una
    vez, y al terminar queda en el ultimo cuadro y llama a al_terminar."""

    def __init__(self, label, base_dir, medalla_id, tam, modo="brillo", al_terminar=None):
        self.label = label
        self.modo = modo
        self.al_terminar = al_terminar
        self.cuadros = _cuadros(base_dir, medalla_id, modo, tam)
        self.i = 0
        self._job = None
        if not self.cuadros:
            est = imagen(base_dir, medalla_id, tam)
            if est is not None:
                label.configure(image=est)
                label.image = est
            return
        self._paso()

    def _paso(self):
        try:
            if not self.label.winfo_exists():
                return
            cuadro = self.cuadros[self.i]
            self.label.configure(image=cuadro)
            self.label.image = cuadro
        except Exception:
            return
        self.i += 1
        if self.i >= len(self.cuadros):
            if self.modo == "desbloqueo":
                if self.al_terminar:
                    self.al_terminar()
                return
            self.i = 0
            demora = 1600   # pausa entre un destello y el siguiente
        else:
            demora = MS_BRILLO if self.modo == "brillo" else MS_DESBLOQUEO
        self._job = self.label.after(demora, self._paso)

    def detener(self):
        if self._job is not None:
            try:
                self.label.after_cancel(self._job)
            except Exception:
                pass
            self._job = None


def nombre(medalla_id):
    m = kpi_rachas.MEDALLAS_POR_ID.get(medalla_id)
    return m[1] if m else medalla_id


def descripcion(medalla_id):
    m = kpi_rachas.MEDALLAS_POR_ID.get(medalla_id)
    return m[2] if m else ""


# -----------------------------------------------------
# Medallas ya vistas (para mostrar el desbloqueo una sola vez)
# -----------------------------------------------------

def clave_logro(medalla_id, fecha):
    return f"{medalla_id}|{fecha.isoformat()}"


def logros_nuevos(logros, vistos):
    """Logros (medalla, fecha) que el agente todavia no vio, del mas viejo
    al mas nuevo. 'vistos' es un set de clave_logro()."""
    return [l for l in sorted(logros, key=lambda x: x[1]) if clave_logro(*l) not in vistos]
