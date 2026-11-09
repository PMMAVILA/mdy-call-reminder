"""
Pantalla de carga (animación de apertura) — MDY Call Reminder v2.

Recrea el splash del Call Reminder original en tkinter puro: isotipo
ecualizador de 5 barras animado, título, "Iniciando..." con puntos que laten y
una barra de progreso que recorre. Dura ~2.6 s y luego se cierra. Si falta
Pillow, no se muestra (la app arranca directo).
"""

import time

try:
    from . import brand, fonts
except ImportError:  # ejecutado como script suelto
    import brand
    import fonts

DURACION = 2.6


def _rrect(cv, x1, y1, x2, y2, r, color):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    cv.create_polygon(pts, smooth=True, fill=color, outline="")


def mostrar(duracion=DURACION):
    """Muestra el splash (bloqueante) durante `duracion` segundos y cierra."""
    if not brand.disponible():
        return
    try:
        import tkinter as tk
    except Exception:
        return
    try:
        fonts.activar()
    except Exception:
        pass

    jd = brand.COLORS["jade_dark"]
    root = tk.Tk()
    try:
        root.overrideredirect(True)
    except Exception:
        pass
    root.attributes("-topmost", True)
    W, H = 380, 340
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{W}x{H}+{(sw - W) // 2}+{(sh - H) // 2}")
    root.configure(bg=jd)

    lbl_iso = tk.Label(root, bg=jd)
    lbl_iso.pack(pady=(34, 16))
    tk.Label(root, text="MDY Call Reminder", bg=jd, fg="#FFFFFF",
             font=("Archivo ExtraBold", 16)).pack()

    fila = tk.Frame(root, bg=jd)
    fila.pack(pady=(8, 0))
    tk.Label(fila, text="Iniciando", bg=jd, fg=brand.COLORS["splash_sub"],
             font=("Archivo", 10)).pack(side="left")
    puntos = []
    for _ in range(3):
        l = tk.Label(fila, text=".", bg=jd, fg=brand.COLORS["splash_sub"],
                     font=("Archivo SemiBold", 10))
        l.pack(side="left")
        puntos.append(l)

    cv = tk.Canvas(root, width=220, height=6, bg=jd, highlightthickness=0)
    cv.pack(pady=(22, 0))
    tk.Label(root, text="Preparando micrófono y detección...", bg=jd,
             fg=brand.COLORS["splash_hint"], font=("Archivo", 8)).pack(pady=(10, 0))

    estado = {"img": None}
    t0 = time.time()

    def tick():
        if not root.winfo_exists():
            return
        t = time.time() - t0
        fases = [brand.fase_eq(t, d) for d in (0.3, 0.1, 0.0, 0.2, 0.4)]
        img = brand.isotipo_carga_tk(fases, 120)
        if img is not None:
            estado["img"] = img          # mantiene la referencia (anti-GC)
            lbl_iso.configure(image=img)
        for i, l in enumerate(puntos):
            l.configure(fg=brand.color_dot(brand.fase_dot(t, i * 0.2)))
        cv.delete("all")
        wtrack = 220
        _rrect(cv, 0, 1, wtrack, 5, 2, brand._mezclar(jd, "#FFFFFF", 0.12))
        slider = 0.35 * wtrack
        x1 = (-0.6 + ((t % 1.4) / 1.4) * 2.2) * wtrack
        _rrect(cv, x1, 1, x1 + slider, 5, 2, brand.COLORS["jade_light"])
        if t >= duracion:
            try:
                root.destroy()
            except Exception:
                pass
            return
        root.after(40, tick)

    tick()
    root.mainloop()


if __name__ == "__main__":
    mostrar()
