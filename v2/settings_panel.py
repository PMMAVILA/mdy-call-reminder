"""
Panel de ajustes (tkinter) — MDY Call Reminder v2.

Estilo del Call Reminder original (paleta jade, tema claro, tipografía Archivo).
Guarda en `config.json` (solo configuración; sin datos personales).

Secciones:
  - Detección de voz: sensibilidad agente/cliente con medidor de barras, y el
    toggle de detección por loopback del cliente.
  - Sistema: selección del proceso que usa el audio (+ "Detectar usando el
    micrófono ahora") y selección por ventana abierta.
  - VAD: parámetros del WebRTC VAD.
  - Alertas (🔒 admin) y Avisos (🔒 admin): tiempos de overlay e interruptores.
    Solo un administrador puede modificarlos (evita que el agente desactive el
    sistema). Se desbloquean con una contraseña de administrador.
"""

import hashlib
import sys

try:
    from . import config, audio_core, fonts, runtime
except ImportError:  # ejecutado como script suelto
    import config
    import audio_core
    import fonts
    import runtime


PAL = {
    "bg": "#F4F8F5", "card": "#FFFFFF", "card_alt": "#EDF3EE",
    "text": "#16301F", "text_dim": "#5C8B71", "text_muted": "#8AA898",
    "border": "#DCE7DE", "accent": "#188A5C", "accent_dim": "#12704A",
    "on_accent": "#FFFFFF", "warning": "#C6821E",
}

F_TITULO = ("Archivo ExtraBold", 13)
F_SEC = ("Archivo SemiBold", 11)
F_TAB = ("Archivo SemiBold", 10)
F_LABEL = ("Archivo", 10)
F_BTN = ("Archivo SemiBold", 10)
F_SMALL = ("Archivo", 8)

# --- Mapa sensibilidad (nivel 1..12) <-> umbral de silencio ---
# Más sensible = detecta voz más baja = umbral MÁS BAJO.
SENS_N = 12
SENS_UMBRAL_MAX = 0.030   # nivel 1  (menos sensible)
SENS_UMBRAL_MIN = 0.004   # nivel 12 (más sensible)


def _nivel_a_umbral(n):
    frac = (max(1, min(SENS_N, n)) - 1) / (SENS_N - 1)
    return round(SENS_UMBRAL_MAX - frac * (SENS_UMBRAL_MAX - SENS_UMBRAL_MIN), 4)


def _umbral_a_nivel(u):
    try:
        frac = (SENS_UMBRAL_MAX - float(u)) / (SENS_UMBRAL_MAX - SENS_UMBRAL_MIN)
    except Exception:
        frac = 0.5
    return max(1, min(SENS_N, round(frac * (SENS_N - 1)) + 1))


def _hash(p):
    return hashlib.sha256((p or "").encode("utf-8")).hexdigest()


class _BarraSensibilidad:
    """Medidor de barras clicable (menos/más sensible), como el v1."""

    def __init__(self, parent, nivel):
        import tkinter as tk
        self.n = SENS_N
        self.nivel = max(1, min(self.n, int(nivel)))
        self._bw, self._gap, self._h = 13, 4, 30
        ancho = self.n * (self._bw + self._gap)
        self.cv = tk.Canvas(parent, width=ancho, height=self._h, bg=PAL["card"],
                            highlightthickness=0, bd=0, cursor="hand2")
        self.cv.bind("<Button-1>", self._click)
        self.cv.bind("<B1-Motion>", self._click)
        self._dibujar()

    def _click(self, e):
        self.nivel = max(1, min(self.n, int(e.x / (self._bw + self._gap)) + 1))
        self._dibujar()

    def _dibujar(self):
        self.cv.delete("all")
        for i in range(self.n):
            x = i * (self._bw + self._gap)
            alto = self._h * (0.35 + 0.65 * i / (self.n - 1))
            y0 = self._h - alto
            color = PAL["accent"] if i < self.nivel else PAL["card_alt"]
            self.cv.create_rectangle(x, y0, x + self._bw, self._h, fill=color,
                                     outline=color)

    def get(self):
        return self.nivel

    def grid(self, **kw):
        self.cv.grid(**kw)

    def pack(self, **kw):
        self.cv.pack(**kw)


def _combo(parent, var, valores, width=38):
    from tkinter import ttk
    return ttk.Combobox(parent, textvariable=var, values=valores, width=width,
                        style="MDY.TCombobox", font=F_LABEL)


def _boton(parent, texto, cmd, primario=False):
    import tkinter as tk
    if primario:
        return tk.Button(parent, text=texto, font=F_BTN, bg=PAL["accent"],
                         fg=PAL["on_accent"], activebackground=PAL["accent_dim"],
                         activeforeground=PAL["on_accent"], relief="flat",
                         cursor="hand2", command=cmd)
    return tk.Button(parent, text=texto, font=F_BTN, bg=PAL["card_alt"],
                     fg=PAL["text_dim"], activebackground=PAL["border"],
                     relief="flat", cursor="hand2", command=cmd)


def abrir_panel(cfg=None, on_guardar=None, parent=None):
    """Abre el panel. `parent` → Toplevel (mismo Tk, hilo principal); None → Tk."""
    import tkinter as tk
    from tkinter import ttk, messagebox, simpledialog

    try:
        fonts.activar()
    except Exception:
        pass
    if cfg is None:
        cfg = config.cargar()

    propio = parent is None
    root = tk.Tk() if propio else tk.Toplevel(parent)
    root.title("Configuración · MDY Call Reminder")
    root.configure(bg=PAL["bg"])
    root.resizable(False, False)

    estilo = ttk.Style(root)
    try:
        estilo.theme_use("clam")
    except Exception:
        pass
    estilo.configure("TNotebook", background=PAL["bg"], borderwidth=0)
    estilo.configure("TNotebook.Tab", background=PAL["card_alt"], foreground=PAL["text_dim"],
                     padding=(14, 8), font=F_TAB, borderwidth=0)
    estilo.map("TNotebook.Tab", background=[("selected", PAL["card"])],
               foreground=[("selected", PAL["accent"])])
    estilo.configure("MDY.TCombobox", fieldbackground=PAL["card"], background=PAL["card"],
                     foreground=PAL["text"], arrowcolor=PAL["accent"])

    tk.Label(root, text="Configuración", font=F_TITULO, bg=PAL["bg"],
             fg=PAL["accent"]).pack(anchor="w", padx=16, pady=(14, 6))
    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=12, pady=4)

    def tab(titulo):
        f = tk.Frame(nb, bg=PAL["card"])
        nb.add(f, text=titulo)
        return f

    def etiqueta(parent, txt, fg=None, font=F_LABEL):
        return tk.Label(parent, text=txt, bg=PAL["card"], fg=fg or PAL["text"], font=font)

    # Acumuladores de lo editado
    estado = {"admin": False}
    v = {}  # clave -> getter()

    # ---------------- Detección de voz ----------------
    t_det = tab("Detección de voz")
    etiqueta(t_det, "Sensibilidad de voz del agente (micrófono)", PAL["text"],
             F_SEC).pack(anchor="w", padx=16, pady=(14, 2))
    bar_ag = _BarraSensibilidad(t_det, _umbral_a_nivel(cfg.get("umbral_silencio", 0.012)))
    bar_ag.pack(anchor="w", padx=16)
    fila = tk.Frame(t_det, bg=PAL["card"]); fila.pack(fill="x", padx=16)
    etiqueta(fila, "Menos sensible", PAL["text_muted"], F_SMALL).pack(side="left")
    etiqueta(fila, "Más sensible", PAL["accent"], F_SMALL).pack(side="right")

    etiqueta(t_det, "Sensibilidad de voz del cliente (audífono)", PAL["text"],
             F_SEC).pack(anchor="w", padx=16, pady=(14, 2))
    bar_cl = _BarraSensibilidad(t_det, _umbral_a_nivel(cfg.get("umbral_silencio_cliente", 0.012)))
    bar_cl.pack(anchor="w", padx=16)
    fila2 = tk.Frame(t_det, bg=PAL["card"]); fila2.pack(fill="x", padx=16)
    etiqueta(fila2, "Menos sensible", PAL["text_muted"], F_SMALL).pack(side="left")
    etiqueta(fila2, "Más sensible", PAL["accent"], F_SMALL).pack(side="right")

    var_aud = tk.BooleanVar(value=bool(cfg.get("usar_deteccion_audifono", True)))
    fila3 = tk.Frame(t_det, bg=PAL["card"]); fila3.pack(fill="x", padx=16, pady=(16, 10))
    etiqueta(fila3, "Detectar audífono para evitar falsas alertas (cliente hablando)",
             PAL["text"]).pack(side="left")
    tk.Checkbutton(fila3, variable=var_aud, bg=PAL["card"], activebackground=PAL["card"],
                   selectcolor=PAL["card"], highlightthickness=0, bd=0).pack(side="right")

    v["umbral_silencio"] = lambda: _nivel_a_umbral(bar_ag.get())
    v["umbral_silencio_cliente"] = lambda: _nivel_a_umbral(bar_cl.get())
    v["usar_deteccion_audifono"] = var_aud.get

    # ---------------- Sistema ----------------
    t_sys = tab("Sistema")
    etiqueta(t_sys, "Selecciona de la lista de procesos en ejecución", PAL["text_dim"],
             F_LABEL).pack(anchor="w", padx=16, pady=(14, 2))
    var_proc = tk.StringVar(value=str(cfg.get("proceso_monitoreado", "")))
    combo_proc = _combo(t_sys, var_proc, [])
    combo_proc.pack(anchor="w", padx=16)

    def _refrescar_procesos():
        try:
            combo_proc["values"] = audio_core.listar_procesos_activos()
        except Exception:
            combo_proc["values"] = []

    def _detectar_mic():
        try:
            procs = audio_core.procesos_usando_microfono()
        except Exception:
            procs = []
        activos = [p for p in procs if p.get("activo")] or procs
        if activos:
            var_proc.set(activos[0]["nombre"])
        else:
            messagebox.showinfo("Detección", "No se detectó ningún proceso usando el micrófono ahora.")

    fbp = tk.Frame(t_sys, bg=PAL["card"]); fbp.pack(anchor="e", padx=16, pady=(4, 2))
    _boton(fbp, " Actualizar lista ", _refrescar_procesos).pack(side="right")
    _boton(t_sys, "  \U0001f3a4  Detectar usando el micrófono ahora  ", _detectar_mic,
           primario=True).pack(fill="x", padx=16, pady=(6, 12), ipady=4)

    etiqueta(t_sys, "Selecciona de las ventanas abiertas actualmente", PAL["text_dim"],
             F_LABEL).pack(anchor="w", padx=16, pady=(4, 2))
    var_win = tk.StringVar(value=str(cfg.get("url_permitida", "")))
    combo_win = _combo(t_sys, var_win, [])
    combo_win.pack(anchor="w", padx=16)

    def _refrescar_ventanas():
        try:
            combo_win["values"] = audio_core.listar_titulos_ventana()
        except Exception:
            combo_win["values"] = []

    fbw = tk.Frame(t_sys, bg=PAL["card"]); fbw.pack(anchor="e", padx=16, pady=(4, 8))
    _boton(fbw, " Actualizar lista ", _refrescar_ventanas).pack(side="right")

    etiqueta(t_sys, "\U0001f512  “Iniciar con Windows” ahora está en Avisos (solo administrador).",
             PAL["text_muted"], F_SMALL).pack(anchor="w", padx=16, pady=(10, 8))
    _refrescar_procesos()
    _refrescar_ventanas()

    v["proceso_monitoreado"] = lambda: var_proc.get().strip()
    v["url_permitida"] = lambda: var_win.get().strip()

    # ---------------- VAD ----------------
    t_vad = tab("VAD")
    campos_vad = [
        ("usar_vad", "Usar WebRTC VAD (voz/no-voz)", "bool"),
        ("vad_agresividad", "Agresividad VAD agente (0-3)", "int"),
        ("vad_agresividad_cliente", "Agresividad VAD cliente (0-3)", "int"),
        ("vad_ventana_ms", "Ventana de decisión (ms)", "int"),
        ("vad_ratio_agente", "Ratio de voz agente (0-1)", "float"),
        ("vad_ratio_cliente", "Ratio de voz cliente (0-1)", "float"),
    ]
    _campos_simples(t_vad, campos_vad, cfg, v)

    # ---------------- Alertas (admin) ----------------
    t_al = tab("Alertas 🔒")
    campos_al = [
        ("primera_alerta_seg", "Silencio: primer aviso (s)", "int"),
        ("tiempo_critico_seg", "Silencio: crítico (s)", "int"),
        ("loop_alerta_critica_seg", "Silencio: repetición del crítico (s)", "int"),
        ("mute_primera_alerta_seg", "Mute: primer aviso (s)", "int"),
        ("mute_tiempo_critico_seg", "Mute: crítico (s)", "int"),
        ("mute_loop_alerta_critica_seg", "Mute: repetición del crítico (s)", "int"),
    ]
    # ---------------- Avisos (admin) ----------------
    t_av = tab("Avisos 🔒")
    campos_av = [
        ("autoarranque", "Iniciar automáticamente con Windows", "bool"),
        ("popup_activado", "Mostrar pop-up", "bool"),
        ("sonido_activado", "Reproducir sonido", "bool"),
        ("vibracion_activada", "Vibrar en crítico", "bool"),
    ]

    def _pedir_admin():
        """True si el usuario prueba ser administrador. Si no hay contraseña
        configurada, permite definirla la primera vez."""
        guardado = cfg.get("admin_hash", "") or config.DEFAULTS.get("admin_hash", "")
        if not guardado:
            p1 = simpledialog.askstring("Administrador",
                                        "No hay contraseña de administrador.\n"
                                        "Define una para proteger estos ajustes:",
                                        show="*", parent=root)
            if not p1:
                return False
            p2 = simpledialog.askstring("Administrador", "Confirma la contraseña:",
                                        show="*", parent=root)
            if p1 != p2:
                messagebox.showerror("Administrador", "No coinciden.")
                return False
            cfg["admin_hash"] = _hash(p1)
            config.guardar(cfg)
            return True
        intento = simpledialog.askstring("Administrador", "Contraseña de administrador:",
                                         show="*", parent=root)
        if intento is None:
            return False
        if _hash(intento) == guardado:
            return True
        messagebox.showerror("Administrador", "Contraseña incorrecta.")
        return False

    def _montar_bloqueado(tabf, campos):
        """Muestra candado + botón; al desbloquear, construye los campos."""
        cont = tk.Frame(tabf, bg=PAL["card"])
        cont.pack(fill="both", expand=True)

        def _construir():
            for w in cont.winfo_children():
                w.destroy()
            _campos_simples(cont, campos, cfg, v)

        def _desbloquear():
            if estado["admin"] or _pedir_admin():
                estado["admin"] = True
                _construir()

        if estado["admin"]:
            _construir()
        else:
            tk.Label(cont, text="\U0001f512", font=("Segoe UI Emoji", 26),
                     bg=PAL["card"], fg=PAL["warning"]).pack(pady=(28, 6))
            tk.Label(cont, text="Estos ajustes solo los modifica un administrador.",
                     font=F_LABEL, bg=PAL["card"], fg=PAL["text_dim"]).pack()
            tk.Label(cont, text="(Protege los tiempos/avisos para que no se desactive el sistema.)",
                     font=F_SMALL, bg=PAL["card"], fg=PAL["text_muted"]).pack(pady=(0, 10))
            _boton(cont, "  Desbloquear (administrador)  ", _desbloquear,
                   primario=True).pack(ipady=3)

    _montar_bloqueado(t_al, campos_al)
    _montar_bloqueado(t_av, campos_av)

    # ---------------- Guardar ----------------
    def _guardar():
        nuevo = dict(cfg)
        errores = []
        for clave, getter in v.items():
            try:
                nuevo[clave] = getter()
            except Exception:
                errores.append(clave)
        if errores:
            messagebox.showerror("Valores inválidos",
                                 "Revisa estos campos:\n- " + "\n- ".join(errores))
            return
        if config.guardar(nuevo):
            cfg.update(nuevo)
            try:
                runtime.configurar_autoarranque(bool(nuevo.get("autoarranque", True)))
            except Exception:
                pass
            if on_guardar:
                try:
                    on_guardar(nuevo)
                except Exception:
                    pass
            messagebox.showinfo("Configuración", "Cambios guardados.")
            root.destroy()
        else:
            messagebox.showerror("Configuración", "No se pudo guardar.")

    def _importar():
        from tkinter import filedialog
        ruta = filedialog.askopenfilename(
            parent=root, title="Importar configuración",
            filetypes=[("Configuración JSON", "*.json"), ("Todos", "*.*")])
        if not ruta:
            return
        datos = config.importar(ruta)
        if datos is None:
            messagebox.showerror("Importar", "No se pudo leer el archivo.")
            return
        nuevo = dict(cfg)
        nuevo.update(datos)   # solo ajustes de agente; los de admin no se tocan
        if config.guardar(nuevo):
            cfg.update(nuevo)
            if on_guardar:
                try:
                    on_guardar(nuevo)
                except Exception:
                    pass
            messagebox.showinfo(
                "Importar",
                f"Configuración importada ({len(datos)} ajustes).\n"
                "Los ajustes de administrador no se importan.")
            root.destroy()
        else:
            messagebox.showerror("Importar", "No se pudo guardar.")

    def _exportar():
        from tkinter import filedialog
        ruta = filedialog.asksaveasfilename(
            parent=root, title="Exportar configuración", defaultextension=".json",
            initialfile="mdy_call_reminder_config.json",
            filetypes=[("Configuración JSON", "*.json")])
        if not ruta:
            return
        if config.exportar(cfg, ruta):
            messagebox.showinfo("Exportar", "Configuración exportada.")
        else:
            messagebox.showerror("Exportar", "No se pudo exportar.")

    barra = tk.Frame(root, bg=PAL["bg"]); barra.pack(fill="x", padx=16, pady=(2, 6))
    _boton(barra, "  ✔  Guardar configuración  ", _guardar, primario=True).pack(
        side="right", padx=4, ipady=3)
    _boton(barra, "  Cancelar  ", root.destroy).pack(side="right", padx=4, ipady=3)
    _boton(barra, "  Importar…  ", _importar).pack(side="left", padx=4, ipady=3)
    _boton(barra, "  Exportar…  ", _exportar).pack(side="left", padx=4, ipady=3)
    tk.Label(root, text=f"Se guarda en: {config.CONFIG_PATH}", bg=PAL["bg"],
             fg=PAL["text_muted"], font=F_SMALL).pack(padx=16, pady=(0, 10), anchor="w")

    if propio:
        root.mainloop()
    else:
        root.transient(parent)
        root.lift()
        root.focus_force()


def _campos_simples(parent, campos, cfg, v):
    """Construye filas etiqueta+control para (clave, etiqueta, tipo) y registra
    getters en `v`. tipo: int|float|bool|str."""
    import tkinter as tk
    for fila, (clave, etiqueta, tipo) in enumerate(campos):
        tk.Label(parent, text=etiqueta, bg=PAL["card"], fg=PAL["text"], font=F_LABEL,
                 anchor="w").grid(row=fila, column=0, sticky="w", padx=(16, 10), pady=7)
        valor = cfg.get(clave, config.DEFAULTS.get(clave))
        if tipo == "bool":
            var = tk.BooleanVar(value=bool(valor))
            tk.Checkbutton(parent, variable=var, bg=PAL["card"], activebackground=PAL["card"],
                           selectcolor=PAL["card"], highlightthickness=0, bd=0).grid(
                row=fila, column=1, sticky="w", padx=(0, 16))
            v[clave] = var.get
        else:
            var = tk.StringVar(value=str(valor))
            tk.Entry(parent, textvariable=var, width=14, font=F_LABEL, bg=PAL["card"],
                     fg=PAL["text"], relief="flat", highlightthickness=1,
                     highlightbackground=PAL["border"], highlightcolor=PAL["accent"],
                     insertbackground=PAL["text"]).grid(row=fila, column=1, sticky="w",
                                                        padx=(0, 16), ipady=3)
            if tipo == "int":
                v[clave] = (lambda vr=var: int(float(vr.get())))
            elif tipo == "float":
                v[clave] = (lambda vr=var: float(vr.get()))
            else:
                v[clave] = (lambda vr=var: vr.get().strip())


def main():
    abrir_panel()
    return 0


if __name__ == "__main__":
    sys.exit(main())
