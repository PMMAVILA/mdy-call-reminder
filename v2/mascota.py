"""
Mascota animada — MDY Call Reminder v2.

Una carita que vive dentro del pill: tranquila y feliz cuando todo va bien, y
cada vez más alterada a medida que sube el tiempo de silencio/mute. Se puede
interactuar con el clic:

  - clic izquierdo  -> caricia  (se pone feliz)
  - clic derecho    -> golpe    (se sobresalta)

Dibujada con primitivas de Canvas (sin imágenes), así que no necesita Pillow.
"""

import math


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lerp(h1, h2, f):
    f = max(0.0, min(1.0, f))
    a, b = _rgb(h1), _rgb(h2)
    return "#%02X%02X%02X" % tuple(round(a[i] + (b[i] - a[i]) * f) for i in range(3))


class Mascota:
    OJO = "#14241A"

    def __init__(self, parent, pal, tam=32):
        import tkinter as tk
        self.pal = pal
        self.tam = tam
        self.cv = tk.Canvas(parent, width=tam, height=tam, highlightthickness=0,
                            bd=0, bg=pal["card"], cursor="hand2")
        self.cv.bind("<Button-1>", lambda e: self._reaccion("caricia"))
        self.cv.bind("<Button-3>", lambda e: self._reaccion("golpe"))
        self.agit = 0.0          # 0..1, lo fija la barra desde el estado
        self._t = 0
        self._reac = None
        self._reac_fin = 0

    def pack(self, **kw):
        self.cv.pack(**kw)

    def _reaccion(self, tipo):
        self._reac = tipo
        self._reac_fin = self._t + 16   # ~1.3 s a 80 ms/frame

    def actualizar(self, agit):
        self.agit = max(0.0, min(1.0, agit))
        self._t += 1
        self._dibujar()

    def _dibujar(self):
        cv = self.cv
        if not cv.winfo_exists():
            return
        cv.delete("all")
        T = self.tam
        cx = cy = T / 2
        t = self._t
        reac = self._reac if (self._reac and t < self._reac_fin) else None
        if self._reac and t >= self._reac_fin:
            self._reac = None

        # Color del cuerpo: verde (calma) -> ámbar -> rojo (alterado)
        if self.agit < 0.5:
            col = _lerp(self.pal["accent"], self.pal["warning"], self.agit / 0.5)
        else:
            col = _lerp(self.pal["warning"], self.pal["danger"], (self.agit - 0.5) / 0.5)

        # Temblor cuando está muy alterado o recibe un golpe
        shake = 0.0
        if self.agit > 0.6:
            shake = math.sin(t * 1.7) * self.agit * 2.2
        if reac == "golpe":
            shake += math.sin(t * 3.2) * 2.6

        # Respiración / squish feliz
        sy = 1.0 + 0.05 * math.sin(t * 0.35)
        if reac == "caricia":
            sy = 0.86 + 0.06 * math.sin(t * 2.1)

        ox = cx + shake
        r = T * 0.40
        ry = r * sy

        # Cuerpo
        cv.create_oval(ox - r, cy - ry, ox + r, cy + ry, fill=col, outline="")

        # Ojos
        ex = r * 0.45
        ey = cy - ry * 0.10
        ew = T * 0.072
        parpadea = (t % 36) >= 34
        if reac == "caricia":                     # ojos felices ^ ^
            for s in (-1, 1):
                cv.create_arc(ox + s * ex - 4, ey - 4, ox + s * ex + 4, ey + 4,
                              start=20, extent=140, style="arc", outline=self.OJO, width=2)
        elif reac == "golpe" or self.agit > 0.8:  # ojos muy abiertos (susto)
            for s in (-1, 1):
                cv.create_oval(ox + s * ex - ew - 1, ey - ew - 1,
                               ox + s * ex + ew + 1, ey + ew + 1, fill=self.OJO, outline="")
        elif parpadea:
            for s in (-1, 1):
                cv.create_line(ox + s * ex - 3, ey, ox + s * ex + 3, ey, fill=self.OJO, width=2)
        else:
            for s in (-1, 1):
                cv.create_oval(ox + s * ex - ew, ey - ew, ox + s * ex + ew, ey + ew,
                               fill=self.OJO, outline="")

        # Boca
        my = cy + ry * 0.38
        if reac == "caricia":                     # sonrisa grande
            cv.create_arc(ox - 6, my - 6, ox + 6, my + 4, start=200, extent=140,
                          style="arc", outline=self.OJO, width=2)
        elif self.agit < 0.3:                     # sonrisa suave
            cv.create_arc(ox - 5, my - 5, ox + 5, my + 3, start=200, extent=140,
                          style="arc", outline=self.OJO, width=2)
        elif self.agit < 0.7:                     # neutral
            cv.create_line(ox - 4, my, ox + 4, my, fill=self.OJO, width=2)
        else:                                     # boca abierta
            cv.create_oval(ox - 3, my - 2, ox + 3, my + 5, fill=self.OJO, outline="")

        # Corazón al acariciar
        if reac == "caricia":
            cv.create_text(ox + r * 0.9, cy - ry * 0.9, text="♥",
                           fill=self.pal["danger"], font=("Segoe UI", 8))
