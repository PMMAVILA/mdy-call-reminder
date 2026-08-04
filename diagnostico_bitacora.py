# =====================================================
# DIAGNOSTICO BITACORA - script independiente
# =====================================================
# Que hace: se conecta a la hoja de Bitacora y a la hoja de Agentes con las
# MISMAS credenciales que usa la app, y muestra:
#   1) El valor EXACTO (con repr, para ver caracteres invisibles) de la
#      columna "Usuario" en la hoja de AGENTES para el usuario que indiques.
#   2) Los valores EXACTOS de la columna "Usuario" de TODAS las filas de la
#      hoja de BITACORA (para comparar contra el de arriba).
#   3) Si hay coincidencia exacta, coincidencia solo con strip().lower(), o
#      ninguna coincidencia.
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde esta
#      call_reminder_auth.json (normalmente junto al .py o .exe original).
#   2) Corre:  python diagnostico_bitacora.py NOMBRE_DE_USUARIO
#      (el usuario con el que el asesor afectado inicia sesion)
#   3) Pega la salida completa para revisarla.
# =====================================================

import sys
import os
import gspread
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

JSON_KEY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "call_reminder_auth.json")
AGENTS_SPREADSHEET_ID = "1Uupi9Sq0xZckf9wojLUU3vJ3_p-B4X2PwinuYHL8w1I"
BITACORA_SPREADSHEET_ID = "1J4k98qmgRAIgfXazveLiK6Y1p6_2pbm3onqR50qc-OY"
BITACORA_HOJA_NOMBRE = "Bitacora"


def main():
    if len(sys.argv) < 2:
        print("Uso: python diagnostico_bitacora.py NOMBRE_DE_USUARIO")
        sys.exit(1)
    usuario_consulta = sys.argv[1]

    if not os.path.exists(JSON_KEY_FILE):
        print(f"ERROR: no se encontro {JSON_KEY_FILE}")
        print("Copia este script a la misma carpeta que call_reminder_auth.json")
        sys.exit(1)

    creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
    gc = gspread.authorize(creds)

    print("=" * 60)
    print("1) BUSCANDO USUARIO EN HOJA DE AGENTES")
    print("=" * 60)
    sheet_agentes = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    ws_agentes = sheet_agentes.get_worksheet(0)
    header_agentes = ws_agentes.row_values(1)
    print(f"Encabezado real en hoja de Agentes: {header_agentes!r}")

    registros_agentes = ws_agentes.get_all_records()
    encontrado = None
    for r in registros_agentes:
        valor_usuario = r.get("Usuario", "")
        if str(valor_usuario).strip().lower() == usuario_consulta.strip().lower():
            encontrado = valor_usuario
            print(f"  Coincidencia (strip/lower) en fila de agentes.")
            print(f"  Valor EXACTO en columna 'Usuario': {valor_usuario!r}")
            print(f"  Tipo de dato: {type(valor_usuario)}")
            break
    if encontrado is None:
        print(f"  NO se encontro ningun agente que matchee '{usuario_consulta}' "
              f"(ni siquiera con strip/lower).")
        print("  Usuarios disponibles en la hoja de Agentes:")
        for r in registros_agentes:
            print(f"    - {r.get('Usuario', '')!r}")
        sys.exit(0)

    print()
    print("=" * 60)
    print("2) LEYENDO HOJA DE BITACORA")
    print("=" * 60)
    sheet_bitacora = gc.open_by_key(BITACORA_SPREADSHEET_ID)
    hojas = {ws.title: ws for ws in sheet_bitacora.worksheets()}
    print(f"Pestanas existentes en la spreadsheet de Bitacora: {list(hojas.keys())!r}")

    ws_bitacora = hojas.get(BITACORA_HOJA_NOMBRE)
    if ws_bitacora is None:
        print(f"ERROR: no existe una pestana llamada exactamente {BITACORA_HOJA_NOMBRE!r}.")
        print("Revisa si el nombre tiene mayusculas/espacios distintos arriba.")
        sys.exit(0)

    header_bitacora = ws_bitacora.row_values(1)
    print(f"Encabezado real en pestana Bitacora: {header_bitacora!r}")

    try:
        registros_bitacora = ws_bitacora.get_all_records()
    except Exception as e:
        print(f"ERROR al leer get_all_records() de Bitacora: {e}")
        print("(Esto explicaria una bitacora vacia: revisa encabezados duplicados/vacios)")
        sys.exit(0)

    print(f"Total de filas de datos leidas: {len(registros_bitacora)}")
    print()

    print("=" * 60)
    print(f"3) COMPARANDO 'Usuario' (login) = {encontrado!r}  vs  cada fila de Bitacora")
    print("=" * 60)

    valor_login_norm = str(encontrado).strip().lower()
    coincidencias_exactas = 0
    coincidencias_norm = 0
    valores_unicos_bitacora = set()

    for i, reg in enumerate(registros_bitacora):
        valor_fila = reg.get("Usuario", "<<CLAVE 'Usuario' NO EXISTE EN ESTA FILA>>")
        valores_unicos_bitacora.add(repr(valor_fila))
        es_exacta = (valor_fila == encontrado)
        es_norm = (str(valor_fila).strip().lower() == valor_login_norm)
        if es_exacta:
            coincidencias_exactas += 1
        if es_norm:
            coincidencias_norm += 1
        if i < 5 or es_norm:
            print(f"  Fila {i+2}: Usuario={valor_fila!r}  exacta={es_exacta}  norm={es_norm}")

    print()
    print(f"Valores UNICOS de la columna 'Usuario' en toda la hoja de Bitacora:")
    for v in sorted(valores_unicos_bitacora):
        print(f"   {v}")

    print()
    print(f"Coincidencias EXACTAS (==):                {coincidencias_exactas}")
    print(f"Coincidencias normalizadas (strip+lower):  {coincidencias_norm}")
    print()
    if coincidencias_norm == 0:
        print(">>> DIAGNOSTICO: El usuario logueado NO matchea NINGUNA fila de Bitacora.")
        print(">>> Esto confirma el bug: el valor de 'Usuario' usado para FILTRAR")
        print(">>> es distinto al valor de 'Usuario' usado para GUARDAR las filas.")
    else:
        print(">>> Hay coincidencias normalizadas. El filtro de usuario no es el problema;")
        print(">>> revisar filtro de FECHA o de NUMERO DE LLAMANTE en la vista.")


if __name__ == "__main__":
    main()
