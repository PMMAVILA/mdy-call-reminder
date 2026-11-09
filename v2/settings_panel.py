"""
Panel de ajustes (tkinter) — MDY Call Reminder v2.

Edita la configuración (umbrales, VAD, proceso objetivo, alertas, interruptores)
y la guarda en el `config.json` local (ver config.py). Solo configuración; no
toca ni guarda datos de cliente/agente. Estilo del Call Reminder original
(paleta jade, tema claro, tipografía Archivo).

Uso:
    python -m v2.settings_panel          # abrir el panel suelto
o desde la app, con el menú "Configuración" de la bandeja.
"""

import sys

try:
    from . import config, audio_core, fonts
except ImportError:  # ejecutado como script suelto
    import config
    import audio_core
    import fonts


# Paleta del Call Reminder original (tema claro, jade).
PAL = {
    "bg":        "#F4F8F5",
    "card":      "#FFFFFF",
    "card_alt":  "#EDF3EE",
    "text":      "#16301F",
    "text_dim":  "#5C8B71",
    "text_muted":"#8AA898",
    "border":    "#DCE7DE",
    "accent":    "#188A5C",
    "accent_dim":"#12704A",
    "on_accent": "#FFFFFF",
}

# (clave, etiqueta, tipo) por pestaña. tipo: float|int|bool|str|proceso
PESTANAS = [
    ("Detección", [
        ("umbral_silencio", "Sensibilidad de voz del agente (0-1)", "float"),
        ("umbral_silencio_cliente", "Sensibilidad de voz del cliente (0-1)", "float"),
        ("tiempo_espera_inicio_conteo", "Gracia antes de contar silencio (s)", "int"),
        ("usar_deteccion_audifono", "Escuchar al cliente por loopback", "bool"),
    ]),
    ("VAD", [
        ("usar_vad", "Usar WebRTC VAD (voz/no-voz)", "bool"),
        ("vad_agresividad", "Agresividad VAD agente (0-3)", "int"),
        ("vad_agresividad_cliente", "Agresividad VAD cliente (0-3)", "int"),
        ("vad_ventana_ms", "Ventana de decisión (ms)", "int"),
        ("vad_ratio_agente", "Ratio de voz agente (0-1)", "float"),
        ("vad_ratio_cliente", "Ratio de voz cliente (0-1)", "float"),
    ]),
    ("Enfoque", [
        ("proceso_monitoreado", "Proceso a monitorear (.exe)", "proceso"),
        ("url_permitida", "URL permitida (título de ventana)", "str"),
    ]),
    ("Alertas", [
        ("primera_alerta_seg", "Silencio: primer aviso (s)", "int"),
        ("tiempo_critico_seg", "Silencio: crítico (s)", "int"),
        ("loop_alerta_critica_seg", "Silencio: repetición del crítico (s)", "int"),
        ("mute_primera_alerta_seg", "Mute: primer aviso (s)", "int"),
        ("mute_tiempo_critico_seg", "Mute: crítico (s)", "int"),
        ("mute_loop_alerta_critica_seg", "Mute: repetición del crítico (s)", "int"),
    ]),
    ("Avisos", [
        ("popup_activado", "Mostrar pop-up", "bool"),
        ("sonido_activado", "Reproducir sonido", "bool"),
        ("vibracion_activada", "Vibrar en crítico", "bool"),
    ]),
]

F_TITULO = ("Archivo ExtraBold", 13)
F_TAB = ("Archivo SemiBold", 10)
F_LABEL = ("Archivo", 10)
F_BTN = ("Archivo SemiBold", 10)
F_SMALL = ("Archivo", 8)


def _entry(tab, var):
    import tkinter as tk
    return tk.Entry(tab, textvariable=var, width=28, font=F_LABEL,
                    bg=PAL["card"], fg=PAL["text"], relief="flat",
                    highlightthickness=1, highlightbackground=PAL["border"],
                    highlightcolor=PAL["accent"], insertbackground=PAL["text"])


def abrir_panel(cfg=None, on_guardar=None, parent=None):
    """Abre el panel. `cfg` es el dict a editar (si None, se carga de disco).
    `on_guardar(nuevo)` se llama tras guardar (p.ej. para refrescar la app viva).
    `parent`: si se pasa, el panel es un Toplevel de esa ventana (mismo Tk, hilo
    principal) y no corre su propio mainloop; si es None, crea su propio Tk.
    """
    import tkinter as tk
    from tkinter import ttk, messagebox

    try:
        fonts.activar()
    except Exception:
        pass

    if cfg is None:
        cfg = config.cargar()

    propio = parent is None
    root = tk.Tk() if propio else tk.Toplevel(parent)
    root.title("MDY Call Reminder v2 — Configuración")
    root.configure(bg=PAL["bg"])
    root.resizable(False, False)

    estilo = ttk.Style(root)
    try:
        estilo.theme_use("clam")
    except Exception:
        pass
    estilo.configure("TNotebook", background=PAL["bg"], borderwidth=0)
    estilo.configure("TNotebook.Tab", background=PAL["card_alt"], foreground=PAL["text_dim"],
                     padding=(16, 8), font=F_TAB, borderwidth=0)
    estilo.map("TNotebook.Tab",
               background=[("selected", PAL["card"])],
               foreground=[("selected", PAL["accent"])])
    estilo.configure("MDY.TCombobox", fieldbackground=PAL["card"], background=PAL["card"],
                     foreground=PAL["text"], bordercolor=PAL["border"], arrowcolor=PAL["accent"])

    tk.Label(root, text="Configuración", font=F_TITULO, bg=PAL["bg"],
             fg=PAL["accent"]).pack(anchor="w", padx=16, pady=(14, 6))

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=12, pady=4)

    vars_por_clave = {}
    tipos = {}

    try:
        procesos = [p["nombre"] for p in audio_core.procesos_usando_microfono()]
    except Exception:
        procesos = []

    for titulo, campos in PESTANAS:
        tab = tk.Frame(nb, bg=PAL["card"])
        nb.add(tab, text=titulo)
        tab.columnconfigure(0, weight=1)
        for fila, (clave, etiqueta, tipo) in enumerate(campos):
            tk.Label(tab, text=etiqueta, bg=PAL["card"], fg=PAL["text"], font=F_LABEL,
                     anchor="w").grid(row=fila, column=0, sticky="w", padx=(16, 10), pady=7)
            tipos[clave] = tipo
            valor = cfg.get(clave, config.DEFAULTS.get(clave))
            if tipo == "bool":
                var = tk.BooleanVar(value=bool(valor))
                tk.Checkbutton(tab, variable=var, bg=PAL["card"], activebackground=PAL["card"],
                               selectcolor=PAL["card"], highlightthickness=0, bd=0).grid(
                    row=fila, column=1, sticky="w", padx=(0, 16))
            elif tipo == "proceso":
                var = tk.StringVar(value=str(valor))
                ttk.Combobox(tab, textvariable=var, values=procesos, width=26,
                             style="MDY.TCombobox", font=F_LABEL).grid(
                    row=fila, column=1, sticky="w", padx=(0, 16))
            else:
                var = tk.StringVar(value=str(valor))
                _entry(tab, var).grid(row=fila, column=1, sticky="w", padx=(0, 16), ipady=3)
            vars_por_clave[clave] = var

    def _guardar():
        nuevo = dict(cfg)
        errores = []
        for clave, var in vars_por_clave.items():
            tipo = tipos[clave]
            try:
                if tipo == "bool":
                    nuevo[clave] = bool(var.get())
                elif tipo == "int":
                    nuevo[clave] = int(float(var.get()))
                elif tipo == "float":
                    nuevo[clave] = float(var.get())
                else:
                    nuevo[clave] = var.get().strip()
            except Exception:
                errores.append(clave)
        if errores:
            messagebox.showerror("Valores inválidos",
                                 "Revisa estos campos (deben ser números):\n- "
                                 + "\n- ".join(errores))
            return
        if config.guardar(nuevo):
            cfg.update(nuevo)
            if on_guardar:
                try:
                    on_guardar(nuevo)
                except Exception:
                    pass
            messagebox.showinfo("Configuración", "Cambios guardados.")
            root.destroy()
        else:
            messagebox.showerror("Configuración", "No se pudo guardar.")

    barra = tk.Frame(root, bg=PAL["bg"])
    barra.pack(fill="x", padx=16, pady=(2, 6))
    tk.Button(barra, text="  Guardar  ", font=F_BTN, bg=PAL["accent"], fg=PAL["on_accent"],
              activebackground=PAL["accent_dim"], activeforeground=PAL["on_accent"],
              relief="flat", cursor="hand2", command=_guardar).pack(side="right", padx=4, ipady=2)
    tk.Button(barra, text="  Cancelar  ", font=F_BTN, bg=PAL["card_alt"], fg=PAL["text_dim"],
              activebackground=PAL["border"], relief="flat", cursor="hand2",
              command=root.destroy).pack(side="right", padx=4, ipady=2)
    tk.Label(root, text=f"Se guarda en: {config.CONFIG_PATH}", bg=PAL["bg"],
             fg=PAL["text_muted"], font=F_SMALL).pack(padx=16, pady=(0, 10), anchor="w")

    if propio:
        root.mainloop()          # ventana independiente
    else:
        root.transient(parent)   # modal ligera sobre la barra; sin mainloop propio
        root.lift()
        root.focus_force()


def main():
    abrir_panel()
    return 0


if __name__ == "__main__":
    sys.exit(main())
