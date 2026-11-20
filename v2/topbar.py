"""
Barra superior permanente (HUD) — MDY Call Reminder v2.

Una barra fina anclada arriba de la pantalla, siempre visible sobre las ventanas,
con el estilo del Call Reminder original (jade). Muestra:

  - Radares de voz AGENTE y CLIENTE (onda tipo electrocardiograma, en vivo).
  - Pill de estado: Escuchando / En silencio / En espera / Tiempo crítico /
    Muteado / Pausado (mismo criterio que el v1).
  - Proceso que usa el micrófono.
  - Botón "Configuración".

Es el Tk PRINCIPAL (hilo principal). Las alertas (pop-ups) y el panel de ajustes
se abren como ventanas hijas suyas vía una cola, para no usar varios Tk en hilos
distintos. No guarda nada.
"""

import queue

try:
    from . import demo_overlay, settings_panel, fonts, brand, mascota
except ImportError:  # ejecutado como script suelto
    import demo_overlay
    import settings_panel
    import fonts
    import brand
    import mascota

# Paleta CLARA (jade MDY) — pill flotante redondeado, tema claro.
PAL = {
    "card":        "#FFFFFF",
    "card_alt":    "#EDF3EE",
    "text":        "#16301F",
    "text_dim":    "#5C8B71",
    "text_muted":  "#8AA898",
    "border":      "#DCE7DE",
    "border_light":"#C7D6CB",
    "accent":      "#188A5C",
    "accent_dim":  "#12704A",
    "accent_dark": "#DCEEE3",
    "jade_light":  "#2FA876",
    "warning":     "#C6821E",
    "warning_dim": "#B5791A",
    "warning_light":"#FBF0DA",
    "danger":      "#C0433C",
    "danger_dark": "#8C2E27",
    "danger_light":"#FBE7E5",
}


def _rampa(x, pri, crit):
    """Nivel 0..1: calma hasta ~0, sube suave hasta 0.45 al llegar al primer
    aviso y a 1.0 en el crítico (y más allá)."""
    if x <= 0:
        return 0.0
    if x < pri:
        return 0.45 * (x / pri)
    return min(1.0, 0.45 + 0.55 * (x - pri) / max(1.0, crit - pri))

ALTO = 42              # alto del pill
GAP_TOP = 8            # separación desde el borde superior (flotante)
N_MUESTRAS = 40        # ancho del radar en muestras
RADAR_W = 110
RADAR_H = 24
R_NOTCH = 21           # radio de las esquinas (pill: ~alto/2)


class _AppBar:
    """Registra la barra como 'application desktop toolbar' de Windows
    (SHAppBarMessage) para que reserve una franja arriba: las ventanas
    maximizadas no quedan debajo. Solo Windows; si falla, queda solo topmost.
    No requiere permisos de administrador."""

    ABM_NEW, ABM_REMOVE, ABM_QUERYPOS, ABM_SETPOS = 0, 1, 2, 3
    ABE_TOP = 1

    def __init__(self, root, alto):
        self.root = root
        self.alto = alto
        self.ok = False
        self._hwnd = None
        self._shell = None
        self._ABD = None

    def registrar(self):
        try:
            import ctypes
            from ctypes import wintypes
        except Exception:
            return
        try:
            self.root.update_idletasks()
            user32 = ctypes.windll.user32
            self._shell = ctypes.windll.shell32
            GA_ROOT = 2
            self._hwnd = user32.GetAncestor(self.root.winfo_id(), GA_ROOT)

            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                            ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

            class APPBARDATA(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                            ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                            ("rc", RECT), ("lParam", wintypes.LPARAM)]

            self._RECT = RECT
            self._ABD = APPBARDATA

            abd = APPBARDATA()
            abd.cbSize = ctypes.sizeof(APPBARDATA)
            abd.hWnd = self._hwnd
            abd.uCallbackMessage = 0x0400 + 1   # WM_USER+1
            self._shell.SHAppBarMessage(self.ABM_NEW, ctypes.byref(abd))

            self._posicionar()
            self.ok = True
            import atexit
            atexit.register(self.remover)
        except Exception:
            self.ok = False

    def _posicionar(self):
        import ctypes
        user32 = ctypes.windll.user32
        ancho = user32.GetSystemMetrics(0)   # SM_CXSCREEN
        abd = self._ABD()
        abd.cbSize = ctypes.sizeof(self._ABD)
        abd.hWnd = self._hwnd
        abd.uEdge = self.ABE_TOP
        abd.rc.left, abd.rc.top, abd.rc.right, abd.rc.bottom = 0, 0, ancho, self.alto
        # Windows puede ajustar rc para no chocar con otras appbars.
        self._shell.SHAppBarMessage(self.ABM_QUERYPOS, ctypes.byref(abd))
        abd.rc.bottom = abd.rc.top + self.alto
        self._shell.SHAppBarMessage(self.ABM_SETPOS, ctypes.byref(abd))
        user32.MoveWindow(self._hwnd, abd.rc.left, abd.rc.top,
                          abd.rc.right - abd.rc.left, abd.rc.bottom - abd.rc.top, True)

    def remover(self):
        if not self.ok:
            return
        self.ok = False
        try:
            import ctypes
            abd = self._ABD()
            abd.cbSize = ctypes.sizeof(self._ABD)
            abd.hWnd = self._hwnd
            self._shell.SHAppBarMessage(self.ABM_REMOVE, ctypes.byref(abd))
        except Exception:
            pass


class TopBar:
    def __init__(self, cfg, abrir_config_fn=None, monitor=None):
        self.cfg = cfg
        self.abrir_config_fn = abrir_config_fn
        self.monitor = monitor
        self._niv_ag = 0.0
        self._niv_cl = 0.0
        self._proceso = ""
        self._cola = queue.Queue()
        self._buf_ag = [0.0] * N_MUESTRAS
        self._buf_cl = [0.0] * N_MUESTRAS
        self.root = None
        self._appbar = None
        self._visible = True   # se auto-oculta ante apps en pantalla completa

    # --- API usada desde los hilos del monitor (solo guarda/encola) ---
    def set_nivel_agente(self, n):
        self._niv_ag = float(n)

    def set_nivel_cliente(self, n):
        self._niv_cl = float(n)

    def set_proceso(self, texto, activo=None):
        self._proceso = texto or ""

    def solicitar_alerta(self, emoji, titulo, subtitulo, color, critico):
        """Sumidero de alertas (demo_overlay.set_alert_sink): se atiende en el
        hilo principal creando el toast como hija de la barra."""
        self._cola.put(("alerta", (emoji, titulo, subtitulo, color, critico)))

    # --- construcción y bucle (hilo principal) ---
    def run(self):
        try:
            import tkinter as tk
        except Exception:
            return False
        try:
            fonts.activar()
        except Exception:
            pass

        self.root = tk.Tk()
        root = self.root
        try:
            root.overrideredirect(True)
        except Exception:
            pass
        root.attributes("-topmost", True)
        sw = root.winfo_screenwidth()
        w = min(980, int(sw * 0.8))        # pill centrado: no cubre las esquinas
        self._notch_w = w
        x = (sw - w) // 2
        root.geometry(f"{w}x{ALTO}+{x}+{GAP_TOP}")   # flotante, con espacio arriba
        root.configure(bg=PAL["card"])
        # Recorta la ventana a un pill (todas las esquinas redondeadas).
        root.after(60, self._aplicar_region)

        cont = tk.Frame(root, bg=PAL["card"])
        cont.pack(fill="both", expand=True)

        # Marca (izquierda): mascota animada interactiva + nombre.
        marca = tk.Frame(cont, bg=PAL["card"])
        marca.pack(side="left", padx=(26, 8))
        self.mascota = mascota.Mascota(marca, PAL, 32, con_diadema=True)
        self.mascota.pack(side="left", padx=(0, 8))
        tk.Label(marca, text="MDY Call Reminder", font=("Archivo SemiBold", 10),
                 bg=PAL["card"], fg=PAL["text"]).pack(side="left")

        # Botón configuración (derecha): ícono tabler si hay Pillow.
        self._cfg_icon = brand.icono_tk("settings", PAL["text_dim"], 15)
        if self._cfg_icon is not None:
            tk.Button(cont, image=self._cfg_icon, text="  Configuración",
                      compound="left", font=("Archivo SemiBold", 9), bg=PAL["card_alt"],
                      fg=PAL["text_dim"], relief="flat", cursor="hand2",
                      activebackground=PAL["border"],
                      command=lambda: self._cola.put(("config", ()))).pack(
                          side="right", padx=(6, 30), pady=5)
        else:
            tk.Button(cont, text="⚙  Configuración", font=("Archivo SemiBold", 9),
                      bg=PAL["card_alt"], fg=PAL["text_dim"], relief="flat", cursor="hand2",
                      activebackground=PAL["border"],
                      command=lambda: self._cola.put(("config", ()))).pack(
                          side="right", padx=(6, 30), pady=5)

        # Pill de estado (derecha)
        self.pill = tk.Label(cont, text="—", font=("Archivo SemiBold", 9),
                             bg=PAL["accent_dark"], fg=PAL["accent_dim"], padx=12, pady=3)
        self.pill.pack(side="right", padx=6)

        # Contador de tiempo (espera / mute) a la izquierda del pill
        self.lbl_tiempo = tk.Label(cont, text="", font=("Archivo SemiBold", 10),
                                   bg=PAL["card"], fg=PAL["text_dim"])
        self.lbl_tiempo.pack(side="right", padx=6)

        # Proceso (derecha, tenue)
        self.lbl_proc = tk.Label(cont, text="", font=("Archivo", 8),
                                 bg=PAL["card"], fg=PAL["text_muted"])
        self.lbl_proc.pack(side="right", padx=6)

        # Radares (centro-izquierda)
        radares = tk.Frame(cont, bg=PAL["card"])
        radares.pack(side="left", padx=18)
        self.cv_ag = self._radar(radares, "Agente", PAL["accent"])
        self.cv_cl = self._radar(radares, "Cliente", PAL["jade_light"])

        self._tick()
        self._appbar = None   # el notch flota (no reserva espacio como una AppBar)
        root.after(900, self._check_pantalla_completa)  # auto-ocultar en full-screen
        root.mainloop()
        return True

    def _aplicar_region(self):
        """Recorta la ventana a un pill (todas las esquinas redondeadas, estilo
        Dynamic Island). No-op fuera de Windows (queda rectangular)."""
        try:
            import ctypes
        except Exception:
            return
        try:
            w, h, r = self._notch_w, ALTO, R_NOTCH
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetAncestor(self.root.winfo_id(), 2)
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, 2 * r, 2 * r)
            ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    # ------- Auto-ocultar ante apps en pantalla completa (RDP, juegos, video) -------
    def _check_pantalla_completa(self):
        """Si una ventana en pantalla completa pasa al frente, oculta la barra
        (como la barra de tareas de Windows) para no tapar sus controles; la
        restaura al salir. No-op fuera de Windows."""
        root = self.root
        if root is None or not root.winfo_exists():
            return
        try:
            fs = self._hay_pantalla_completa()
            if fs and self._visible:
                self._ocultar()
            elif not fs and not self._visible:
                self._mostrar()
        except Exception:
            pass
        root.after(900, self._check_pantalla_completa)

    def _hay_pantalla_completa(self):
        try:
            import ctypes
            from ctypes import wintypes
        except Exception:
            return False
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return False
        try:
            if hwnd == u.GetAncestor(self.root.winfo_id(), 2):  # nuestra propia barra
                return False
        except Exception:
            pass
        buf = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, buf, 256)
        if buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Button"):
            return False  # escritorio / barra de tareas
        rect = wintypes.RECT()
        if not u.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        sw = u.GetSystemMetrics(0)   # SM_CXSCREEN
        sh = u.GetSystemMetrics(1)   # SM_CYSCREEN
        # Cubre toda la pantalla (con pequeña tolerancia por bordes).
        return (rect.left <= 0 and rect.top <= 0
                and rect.right >= sw and rect.bottom >= sh)

    def _ocultar(self):
        self._visible = False
        try:
            if self._appbar:
                self._appbar.remover()   # libera el espacio reservado
        except Exception:
            pass
        try:
            self.root.withdraw()
        except Exception:
            pass

    def _mostrar(self):
        self._visible = True
        try:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
        except Exception:
            pass
        try:
            self._aplicar_region()   # re-recorta el notch por si se perdió
        except Exception:
            pass

    def _radar(self, parent, titulo, color):
        import tkinter as tk
        caja = tk.Frame(parent, bg=PAL["card"])
        caja.pack(side="left", padx=8)
        tk.Label(caja, text=titulo, font=("Archivo", 8), bg=PAL["card"],
                 fg=PAL["text_dim"]).pack(side="left", padx=(0, 6))
        cv = tk.Canvas(caja, width=RADAR_W, height=RADAR_H, bg=PAL["card_alt"],
                       highlightthickness=0, bd=0)
        cv.pack(side="left")
        cv._color = color
        return cv

    def _dibujar_onda(self, canvas, buffer, color):
        """Onda tipo electrocardiograma punteada (igual que el Call Reminder)."""
        if not canvas.winfo_exists():
            return
        canvas.delete("onda")
        w = canvas.winfo_width() or RADAR_W
        h = canvas.winfo_height() or RADAR_H
        centro_y = h / 2
        n = len(buffer)
        if n < 2:
            return
        paso_x = w / (n - 1)
        amplitud = (h / 2) * 0.85
        techo = 0.06
        pts = []
        for i, nivel in enumerate(buffer):
            x = i * paso_x
            inten = max(0.0, min(nivel / techo, 1.0))
            signo = 1 if i % 2 == 0 else -1
            y = centro_y - inten * amplitud * signo
            pts.extend([x, y])
        canvas.create_line(*pts, fill=color, width=2, smooth=True, dash=(4, 3),
                           tags="onda")

    def _estado(self):
        """(texto, bg, fg) del pill, con la misma prioridad que el v1."""
        m = self.monitor
        if m is None:
            return ("—", PAL["card_alt"], PAL["text_dim"])
        try:
            if getattr(m, "_pausado", None) is not None and m._pausado.is_set():
                return ("Pausado", PAL["card_alt"], PAL["text_dim"])
            if getattr(m, "en_mute", False):
                return ("Muteado", PAL["warning_light"], PAL["warning_dim"])
            if getattr(m, "en_silencio", False) and getattr(m, "contando_activo", False):
                gracia = self.cfg.get("tiempo_espera_inicio_conteo", 10)
                seg = max(0.0, getattr(m, "segundos_silencio_bruto", 0.0) - gracia)
                if seg >= self.cfg.get("tiempo_critico_seg", 60):
                    return ("Tiempo crítico", PAL["danger_light"], PAL["danger_dark"])
                if seg >= self.cfg.get("primera_alerta_seg", 30):
                    return ("En espera", PAL["warning_light"], PAL["warning_dim"])
                return ("En silencio", PAL["card_alt"], PAL["text_dim"])
            return ("Escuchando", PAL["accent_dark"], PAL["accent_dim"])
        except Exception:
            return ("—", PAL["card_alt"], PAL["text_dim"])

    def _tick(self):
        root = self.root
        if root is None or not root.winfo_exists():
            return
        # Atender acciones encoladas (alertas, config) en el hilo principal.
        try:
            while True:
                accion, args = self._cola.get_nowait()
                self._atender(accion, args)
        except queue.Empty:
            pass
        # Radares
        self._buf_ag = self._buf_ag[1:] + [self._niv_ag]
        self._buf_cl = self._buf_cl[1:] + [self._niv_cl]
        self._dibujar_onda(self.cv_ag, self._buf_ag, self.cv_ag._color)
        self._dibujar_onda(self.cv_cl, self._buf_cl, self.cv_cl._color)
        # Estado + proceso + contador de tiempo (espera/mute)
        txt, bg, fg = self._estado()
        self.pill.config(text=txt, bg=bg, fg=fg)
        self.lbl_proc.config(text=(f"mic: {self._proceso}" if self._proceso else ""))
        self.lbl_tiempo.config(text=self._texto_tiempo(), fg=fg)
        try:
            m = self.monitor
            muteado = bool(getattr(m, "en_mute", False))
            # Enaap llora cuando el silencio llega a crítico
            triste = False
            if m is not None and not muteado and getattr(m, "en_silencio", False) \
                    and getattr(m, "contando_activo", False):
                gracia = self.cfg.get("tiempo_espera_inicio_conteo", 10)
                seg = max(0.0, getattr(m, "segundos_silencio_bruto", 0.0) - gracia)
                triste = seg >= self.cfg.get("tiempo_critico_seg", 60)
            self.mascota.actualizar(self._agitacion(), muteado=muteado, triste=triste)
        except Exception:
            pass
        root.after(80, self._tick)

    def _agitacion(self):
        """0..1 según cuánto llevan elevados los tiempos de silencio/mute."""
        m = self.monitor
        if m is None:
            return 0.0
        try:
            if getattr(m, "en_mute", False):
                return _rampa(getattr(m, "segundos_mute", 0.0),
                              self.cfg.get("mute_primera_alerta_seg", 120),
                              self.cfg.get("mute_tiempo_critico_seg", 300))
            if getattr(m, "en_silencio", False):
                return _rampa(getattr(m, "segundos_silencio_bruto", 0.0),
                              self.cfg.get("primera_alerta_seg", 30),
                              self.cfg.get("tiempo_critico_seg", 60))
        except Exception:
            pass
        return 0.0

    def _texto_tiempo(self):
        """Contador en vivo: tiempo muteado o en silencio/espera (desde 0)."""
        m = self.monitor
        if m is None:
            return ""
        try:
            if getattr(m, "en_mute", False):
                seg = getattr(m, "segundos_mute", 0.0)
                return f"\U0001f507 {int(seg) // 60}:{int(seg) % 60:02d}"
            if getattr(m, "en_silencio", False):
                seg = getattr(m, "segundos_silencio_bruto", 0.0)
                return f"⏱ {int(seg) // 60}:{int(seg) % 60:02d}"
        except Exception:
            pass
        return ""

    def _atender(self, accion, args):
        import sys
        import tkinter as tk
        if accion == "alerta":
            try:
                top = tk.Toplevel(self.root)
                demo_overlay.construir_toast(top, *args)
            except Exception:
                self._log(sys.exc_info(), "alerta")
        elif accion == "config":
            if self.abrir_config_fn:
                try:
                    self.abrir_config_fn(self.root)
                except Exception:
                    self._log(sys.exc_info(), "config")

    def _log(self, exc_info, origen):
        try:
            from . import errores
        except ImportError:
            try:
                import errores
            except Exception:
                return
        try:
            errores.registrar(*exc_info, origen="topbar:" + origen)
        except Exception:
            pass
