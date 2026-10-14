# =====================================================
# MDY CALL REMINDER - CARGA MASIVA DE USUARIOS (Excel)
# =====================================================
# Alta de muchos usuarios a la vez desde una plantilla de Excel. Cada fila
# se crea igual que con "Nuevo agente" (crear_agente): queda con
# "debe cambiar clave" y la base le arma sola su cuenta de acceso.
# Se respetan las mismas reglas que en pantalla: un Supervisor/Ejecutivo
# solo crea Agentes y Supervisores de sus campanas; solo Master crea
# Ejecutivos/Masters.
#
#   generar_plantilla()  Excel con hoja Usuarios (listas desplegables de
#                        Rol y Campana) e Instrucciones.
#   leer_archivo()       .xlsx o .csv -> filas.
#   validar()            revisa cada fila y dice que se creara o por que no.
#   abrir_carga_masiva() la ventana (vista previa, crear, guardar resultado).
import csv
import os
import re
import tkinter as tk
from datetime import datetime

COLUMNAS = ["Usuario", "Nombre completo", "Campaña", "Rol", "Contraseña inicial"]
ROLES = ["Agente", "Supervisor", "Ejecutivo", "Master"]
_PATRON_USUARIO = re.compile(r"^[A-Za-z0-9._-]{2,40}$")
MIN_CLAVE = 4
MAX_FILAS = 500


class ErrorArchivo(Exception):
    """El archivo no tiene el formato de la plantilla; el mensaje es para el usuario."""


def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _normalizar_rol(texto):
    t = _texto(texto).lower()
    for r in ROLES:
        if t and r.lower().startswith(t[:5]):
            return r
    return None


def _clave_columna(nombre):
    t = _texto(nombre).lower()
    t = t.replace("ñ", "n").replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
    if t.startswith("usuario"):
        return "usuario"
    if t.startswith("nombre"):
        return "nombre"
    if t.startswith("campana"):
        return "campana"
    if t.startswith("rol"):
        return "rol"
    if t.startswith("contrasena") or t.startswith("clave"):
        return "clave"
    return None


# -----------------------------------------------------
# Plantilla
# -----------------------------------------------------

def generar_plantilla(ruta, campanas, roles=None):
    """Crea la plantilla .xlsx. campanas: las que puede usar quien carga."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    roles = roles or ["Agente", "Supervisor"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Usuarios"
    ws.append(COLUMNAS)
    relleno = PatternFill("solid", fgColor="1B8A5A")
    for celda in ws[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = relleno
        celda.alignment = Alignment(horizontal="center")
    for col, ancho in zip("ABCDE", (16, 34, 22, 14, 20)):
        ws.column_dimensions[col].width = ancho
    ws.freeze_panes = "A2"

    listas = wb.create_sheet("Listas")
    for i, r in enumerate(roles, 1):
        listas.cell(row=i, column=1, value=r)
    for i, c in enumerate(campanas, 1):
        listas.cell(row=i, column=2, value=c)
    listas.sheet_state = "hidden"
    dv_rol = DataValidation(type="list", formula1=f"=Listas!$A$1:$A${max(len(roles), 1)}", allow_blank=True)
    dv_rol.error = "Elige un rol de la lista."
    ws.add_data_validation(dv_rol)
    dv_rol.add(f"D2:D{MAX_FILAS + 1}")
    if campanas:
        dv_cam = DataValidation(type="list", formula1=f"=Listas!$B$1:$B${len(campanas)}", allow_blank=True)
        dv_cam.error = "Elige una campaña de la lista."
        ws.add_data_validation(dv_cam)
        dv_cam.add(f"C2:C{MAX_FILAS + 1}")

    ins = wb.create_sheet("Instrucciones")
    ins.column_dimensions["A"].width = 110
    lineas = [
        "CARGA MASIVA DE USUARIOS - MDY Call Reminder",
        "",
        "1. Completa la hoja 'Usuarios': una fila por persona, desde la fila 2. No cambies los encabezados.",
        "2. Usuario: sin espacios, 2 a 40 caracteres (letras, números, punto, guion o guion bajo). Ej.: E3072236",
        "3. Nombre completo: como aparecerá en el app. Ej.: ANA MARIA TORRES DIAZ",
        "4. Campaña: elígela de la lista (solo aparecen las que puedes administrar).",
        f"5. Rol: {', '.join(roles)}.",
        f"6. Contraseña inicial: mínimo {MIN_CLAVE} caracteres. Si la dejas vacía se usa la contraseña "
        "por defecto que indiques en el app.",
        "   Cada usuario deberá cambiarla en su primer inicio de sesión.",
        "7. En el app: Gestionar agentes -> Carga masiva -> Elegir archivo. Verás una vista previa con lo que",
        "   se creará y los errores de cada fila antes de confirmar.",
        "",
        "Importante: este archivo contiene contraseñas. Bórralo cuando termines la carga.",
    ]
    for i, t in enumerate(lineas, 1):
        ins.cell(row=i, column=1, value=t)
    ins["A1"].font = Font(bold=True, size=13)
    wb.save(ruta)
    return ruta


# -----------------------------------------------------
# Lectura y validacion
# -----------------------------------------------------

def leer_archivo(ruta):
    """[{"fila", "usuario", "nombre", "campana", "rol", "clave"}] desde .xlsx o .csv."""
    ext = os.path.splitext(ruta)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
        except Exception as e:
            raise ErrorArchivo(f"No se pudo abrir el archivo: {e}")
        hoja = wb["Usuarios"] if "Usuarios" in wb.sheetnames else wb.worksheets[0]
        crudas = [list(f) for f in hoja.iter_rows(values_only=True)]
    elif ext == ".csv":
        with open(ruta, newline="", encoding="utf-8-sig") as f:
            muestra = f.read(2048)
            f.seek(0)
            sep = ";" if muestra.count(";") > muestra.count(",") else ","
            crudas = list(csv.reader(f, delimiter=sep))
    else:
        raise ErrorArchivo("Usa la plantilla en .xlsx (o un .csv con las mismas columnas).")
    cab = None
    for i, f in enumerate(crudas[:10]):
        claves = [_clave_columna(c) for c in f]
        if "usuario" in claves and "nombre" in claves:
            cab = (i, claves)
            break
    if cab is None:
        raise ErrorArchivo("No se encontraron los encabezados de la plantilla (Usuario, Nombre completo, ...).")
    i_cab, claves = cab
    faltan = [c for c in ("usuario", "nombre", "campana", "rol") if c not in claves]
    if faltan:
        raise ErrorArchivo("A la plantilla le faltan columnas: " + ", ".join(faltan))
    filas = []
    for n, f in enumerate(crudas[i_cab + 1:], start=i_cab + 2):
        d = {k: _texto(f[j]) if j < len(f) else "" for j, k in enumerate(claves) if k}
        if not any(d.values()):
            continue
        d["fila"] = n
        d.setdefault("clave", "")
        filas.append(d)
    if len(filas) > MAX_FILAS:
        raise ErrorArchivo(f"El archivo tiene {len(filas)} filas; el máximo por carga es {MAX_FILAS}.")
    return filas


def validar(filas, campanas, roles_permitidos, existentes, clave_por_defecto=""):
    """Devuelve las filas con "rol"/"campana" normalizados, "clave" final y
    "errores" (lista vacia = se puede crear).
    campanas: {nombre_en_minusculas: nombre} de las campanas que puede usar.
    existentes: set de usuarios (minusculas) que ya existen."""
    vistos = {}
    out = []
    for f in filas:
        r = dict(f)
        errores = []
        usuario = r.get("usuario", "")
        if not usuario:
            errores.append("falta el usuario")
        elif not _PATRON_USUARIO.match(usuario):
            errores.append("usuario inválido (sin espacios; letras, números, . _ -)")
        elif usuario.lower() in existentes:
            errores.append("ese usuario ya existe")
        elif usuario.lower() in vistos:
            errores.append(f"usuario repetido (fila {vistos[usuario.lower()]})")
        if usuario:
            vistos.setdefault(usuario.lower(), r["fila"])
        if not r.get("nombre"):
            errores.append("falta el nombre")
        rol = _normalizar_rol(r.get("rol")) or ("Agente" if not r.get("rol") else None)
        if rol is None:
            errores.append(f"rol desconocido: {r.get('rol')}")
        elif rol not in roles_permitidos:
            errores.append(f"no puedes crear el rol {rol}")
        r["rol"] = rol or r.get("rol", "")
        campana_txt = r.get("campana", "")
        if campana_txt:
            canonica = campanas.get(campana_txt.lower())
            if canonica is None:
                errores.append(f"campaña no permitida o inexistente: {campana_txt}")
            else:
                r["campana"] = canonica
        elif rol not in ("Ejecutivo", "Master"):
            errores.append("falta la campaña")
        clave = r.get("clave") or clave_por_defecto
        if len(clave) < MIN_CLAVE:
            errores.append(f"contraseña de menos de {MIN_CLAVE} caracteres" if clave
                           else "falta la contraseña (y no hay una por defecto)")
        r["clave"] = clave
        r["errores"] = errores
        out.append(r)
    return out


def guardar_resultado(ruta, filas):
    """Excel con usuario, nombre, campana, rol, contrasena inicial y estado
    (para entregar las credenciales a cada persona)."""
    import openpyxl
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resultado"
    ws.append(["Usuario", "Nombre completo", "Campaña", "Rol", "Contraseña inicial", "Estado"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for f in filas:
        ws.append([f.get("usuario"), f.get("nombre"), f.get("campana"), f.get("rol"),
                   f.get("clave") if f.get("estado") == "Creado" else "", f.get("estado", "")])
    for col, ancho in zip("ABCDEF", (16, 34, 22, 14, 20, 40)):
        ws.column_dimensions[col].width = ancho
    wb.save(ruta)
    return ruta


# -----------------------------------------------------
# Ventana
# -----------------------------------------------------

def abrir_carga_masiva(ctx, padre):
    """ctx: C, F, boton_moderno, configurar_ventana, combobox_moderno,
    campo_entry_moderno, messagebox, filedialog, root, y ademas:
      campanas()          {minusculas: nombre} que puede usar quien carga
      roles_permitidos    lista de roles que puede crear
      existentes()        set de usuarios (minusculas) ya registrados
      crear(fila) -> bool crea un usuario
      al_terminar()       refresca la lista de quien abrio la ventana."""
    from kpi_dashboard import _en_hilo, _lbl, _relato, _tabla, _tarjeta, _ventana
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Carga masiva de usuarios", 1080, 760, padre)
    _lbl(cuerpo, "CARGA MASIVA DE USUARIOS", ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"]).pack(
        anchor="w", padx=18, pady=(14, 0))
    _lbl(cuerpo, "Alta de varios usuarios desde Excel", ctx, ("Archivo ExtraBold", 18), bg=C["bg"]).pack(
        anchor="w", padx=18)
    _relato(cuerpo, ctx, "1) Descarga la plantilla y complétala (una fila por persona).  2) Elige el archivo: "
                         "verás qué se creará y qué filas tienen errores.  3) Confirma. Cada usuario deberá "
                         "cambiar su contraseña en su primer inicio de sesión.")
    pasos = tk.Frame(cuerpo, bg=C["bg"])
    pasos.pack(fill="x", padx=18, pady=(0, 6))
    _lbl(pasos, "Contraseña por defecto (si la fila no trae una)", ctx, ctx.F["label_bold"], bg=C["bg"]).pack(
        side="left")
    e_clave = ctx.campo_entry_moderno(pasos, ancho=16, fondo_blanco=True)
    e_clave.pack(side="left", padx=8)
    lista = tk.Frame(cuerpo, bg=C["bg"])
    lista.pack(fill="both", expand=True)
    pie = tk.Frame(cuerpo, bg=C["bg"])
    pie.pack(fill="x", padx=18, pady=(6, 16))
    lbl_estado = _lbl(pie, "", ctx, ctx.F["label"], C["text_dim"], bg=C["bg"], justify="left", wraplength=520)
    lbl_estado.pack(side="left")
    estado = {"filas": [], "crudas": [], "ruta": None, "creadas": None}

    def descargar_plantilla():
        ruta = ctx.filedialog.asksaveasfilename(parent=win, title="Guardar plantilla", defaultextension=".xlsx",
                                                initialfile="plantilla_usuarios_mdy.xlsx",
                                                filetypes=[("Excel", "*.xlsx")])
        if not ruta:
            return
        try:
            generar_plantilla(ruta, sorted(ctx.campanas().values(), key=str.lower), ctx.roles_permitidos)
            lbl_estado.configure(text=f"Plantilla guardada en {ruta}", fg=C["text_dim"])
        except Exception as e:
            ctx.messagebox.showerror("Plantilla", f"No se pudo guardar la plantilla: {e}", parent=win)

    def pintar():
        for w in lista.winfo_children():
            w.destroy()
        filas = estado["filas"]
        if not filas:
            return
        ok = [f for f in filas if not f["errores"]]
        card = _tarjeta(lista, ctx, fill="both", expand=True, padx=18, pady=6)
        titulo = (f"{len(ok)} de {len(filas)} filas listas para crear" if estado["creadas"] is None
                  else f"Se crearon {estado['creadas']} de {len(ok)} usuarios")
        _lbl(card, titulo, ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
        datos = [{"fila": f["fila"], "usuario": f.get("usuario"), "nombre": f.get("nombre"),
                  "campana": f.get("campana"), "rol": f.get("rol"),
                  "estado": f.get("estado") or ("Listo" if not f["errores"] else "; ".join(f["errores"]))}
                 for f in filas]
        _tabla(card, ctx, [("fila", "Fila"), ("usuario", "Usuario"), ("nombre", "Nombre"),
                           ("campana", "Campaña"), ("rol", "Rol"), ("estado", "Estado")], datos, alto=12,
               resaltar=lambda d: None if d["estado"] in ("Listo", "Creado") else "alerta",
               anchos={"fila": 50, "usuario": 110, "nombre": 230, "campana": 130, "rol": 90, "estado": 280})

    def elegir():
        ruta = ctx.filedialog.askopenfilename(parent=win, title="Elegir archivo de usuarios",
                                              filetypes=[("Excel o CSV", "*.xlsx *.xlsm *.csv")])
        if not ruta:
            return
        lbl_estado.configure(text="Revisando el archivo...", fg=C["text_dim"])

        def trabajo():
            crudas = leer_archivo(ruta)
            estado["contexto"] = (ctx.campanas(), ctx.existentes())
            return crudas, validar(crudas, estado["contexto"][0], ctx.roles_permitidos, estado["contexto"][1],
                                   e_clave.get().strip())

        def listo(res):
            crudas, filas = res
            estado.update(crudas=crudas, ruta=ruta, creadas=None)
            mostrar_validacion(filas)

        def fallo(e):
            lbl_estado.configure(text=str(e), fg=C["warning_dim"])
        _en_hilo(ctx, trabajo, listo, fallo)

    def mostrar_validacion(filas):
        estado["filas"] = filas
        malas = sum(1 for f in filas if f["errores"])
        lbl_estado.configure(text=(f"{len(filas) - malas} listas, {malas} con errores (no se crearán). "
                                   "Corrige el Excel y vuelve a elegirlo, o confirma para crear las listas.")
                             if malas else f"Las {len(filas)} filas están listas.",
                             fg=C["warning_dim"] if malas else C["text_dim"])
        pintar()

    def revalidar(_e=None):
        # La contrasena por defecto cambia que filas quedan listas: se vuelve
        # a validar sin releer el archivo (mientras no se haya creado nada).
        if estado["crudas"] and estado["creadas"] is None and estado.get("contexto"):
            campanas, existentes = estado["contexto"]
            mostrar_validacion(validar(estado["crudas"], campanas, ctx.roles_permitidos, existentes,
                                       e_clave.get().strip()))

    e_clave.bind("<KeyRelease>", revalidar)

    def crear():
        ok = [f for f in estado["filas"] if not f["errores"] and not f.get("estado")]
        if not ok:
            lbl_estado.configure(text="No hay filas listas para crear.", fg=C["warning_dim"])
            return
        if not ctx.messagebox.askyesno("Carga masiva", f"¿Crear {len(ok)} usuario(s)?", parent=win):
            return
        lbl_estado.configure(text=f"Creando {len(ok)} usuario(s)...", fg=C["text_dim"])

        def trabajo():
            n = 0
            for f in ok:
                if ctx.crear(f):
                    f["estado"] = "Creado"
                    n += 1
                else:
                    f["estado"] = "No se pudo crear (¿ya existe en otra campaña?)"
            return n

        def listo(n):
            estado["creadas"] = n
            lbl_estado.configure(text=(f"Se crearon {n} de {len(ok)}. Guarda el resultado para entregar las "
                                       "credenciales; luego borra el Excel con contraseñas."),
                                 fg=C["text_dim"] if n == len(ok) else C["warning_dim"])
            pintar()
            if ctx.al_terminar:
                ctx.al_terminar()
        _en_hilo(ctx, trabajo, listo)

    def guardar():
        if estado["creadas"] is None:
            lbl_estado.configure(text="Primero crea los usuarios.", fg=C["warning_dim"])
            return
        ruta = ctx.filedialog.asksaveasfilename(
            parent=win, title="Guardar resultado", defaultextension=".xlsx",
            initialfile=f"usuarios_creados_{datetime.now():%Y%m%d_%H%M}.xlsx", filetypes=[("Excel", "*.xlsx")])
        if ruta:
            guardar_resultado(ruta, estado["filas"])
            lbl_estado.configure(text=f"Resultado guardado en {ruta}", fg=C["text_dim"])

    ctx.boton_moderno(pasos, "Descargar plantilla", descargar_plantilla, primario=False, ancho=18).pack(
        side="right")
    ctx.boton_moderno(pasos, "Elegir archivo", elegir, ancho=16).pack(side="right", padx=8)
    ctx.boton_moderno(pie, "Guardar resultado", guardar, primario=False, ancho=18).pack(side="right")
    ctx.boton_moderno(pie, "Crear usuarios", crear, ancho=16).pack(side="right", padx=8)
    return win
