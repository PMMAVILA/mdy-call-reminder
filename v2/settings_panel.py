"""
Panel de ajustes (tkinter) — MDY Call Reminder v2.

Edita la configuración (umbrales, VAD, proceso objetivo, alertas, interruptores)
y la guarda en el `config.json` local (ver config.py). Solo configuración; no
toca ni guarda datos de cliente/agente.

Uso:
    python -m v2.settings_panel          # abrir el panel suelto
o desde la app, con el menú "Configuración" de la bandeja.
"""

import sys

try:
    from . import config, audio_core
except ImportError:  # ejecutado como script suelto
    import config
    import audio_core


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


def abrir_panel(cfg=None, on_guardar=None):
    """Abre el panel. `cfg` es el dict a editar (si None, se carga de disco).
    `on_guardar(nuevo)` se llama tras guardar (p.ej. para refrescar la app viva).
    """
    import tkinter as tk
    from tkinter import ttk, messagebox

    if cfg is None:
        cfg = config.cargar()

    root = tk.Tk()
    root.title("MDY Call Reminder v2 — Configuración")
    root.configure(bg="#F4F8F5")
    root.resizable(False, False)

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=10, pady=10)

    vars_por_clave = {}
    tipos = {}

    # Procesos que usan el micrófono ahora (para el combo del proceso objetivo).
    try:
        procesos = [p["nombre"] for p in audio_core.procesos_usando_microfono()]
    except Exception:
        procesos = []

    for titulo, campos in PESTANAS:
        tab = tk.Frame(nb, bg="#FFFFFF")
        nb.add(tab, text=titulo)
        for fila, (clave, etiqueta, tipo) in enumerate(campos):
            tk.Label(tab, text=etiqueta, bg="#FFFFFF", fg="#16301F",
                     anchor="w").grid(row=fila, column=0, sticky="w", padx=10, pady=6)
            tipos[clave] = tipo
            valor = cfg.get(clave, config.DEFAULTS.get(clave))
            if tipo == "bool":
                var = tk.BooleanVar(value=bool(valor))
                tk.Checkbutton(tab, variable=var, bg="#FFFFFF").grid(
                    row=fila, column=1, sticky="w", padx=10)
            elif tipo == "proceso":
                var = tk.StringVar(value=str(valor))
                combo = ttk.Combobox(tab, textvariable=var, values=procesos, width=28)
                combo.grid(row=fila, column=1, sticky="w", padx=10)
            else:
                var = tk.StringVar(value=str(valor))
                tk.Entry(tab, textvariable=var, width=30).grid(
                    row=fila, column=1, sticky="w", padx=10)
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
                else:  # str / proceso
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

    barra = tk.Frame(root, bg="#F4F8F5")
    barra.pack(fill="x", padx=10, pady=(0, 10))
    tk.Button(barra, text="  Guardar  ", bg="#188A5C", fg="white", relief="flat",
              command=_guardar).pack(side="right", padx=4)
    tk.Button(barra, text="  Cancelar  ", bg="#DCE7DE", fg="#16301F", relief="flat",
              command=root.destroy).pack(side="right", padx=4)
    tk.Label(root, text=f"Se guarda en: {config.CONFIG_PATH}", bg="#F4F8F5",
             fg="#5C8B71", font=("Segoe UI", 8)).pack(padx=10, pady=(0, 8), anchor="w")

    root.mainloop()


def main():
    abrir_panel()
    return 0


if __name__ == "__main__":
    sys.exit(main())
