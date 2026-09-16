# =====================================================
# BACKFILL EVENTOS/TME - script independiente, se corre UNA VEZ
# =====================================================
# Que hace: copia los eventos que ya existen HOY en la hoja principal de
# Sheets (TME/eventos) hacia la tabla "eventos" de Supabase. Es el paso 2
# de la seccion 4 de MIGRACION_SUPABASE.md para el ultimo dominio del
# plan.
#
# Es el dominio con mas volumen historico tipico (cada llamada en espera,
# cada mute, cada inicio de sesion genera una fila) - esta corrida puede
# tardar mas que las de los otros dominios, dependiendo de cuantas filas
# haya acumuladas.
#
# A diferencia de Agenda/Bitacora, Eventos es "append-only puro": ninguna
# fila se edita despues de creada (el campo "estado"/"sustento_evidencia"
# se guarda pero no se lee en ningun lado hoy, ver MIGRACION_SUPABASE.md),
# asi que no hace falta ningun puente sheets_fila<->id para este dominio.
#
# A diferencia de los otros backfills de este proyecto, este NO es
# idempotente: "eventos" no tiene ninguna clave natural para hacer upsert
# (a diferencia de "sheets_fila" en Agenda/Bitacora), asi que volver a
# correr este script DUPLICARIA todos los eventos ya copiados. Pensado
# para correrse UNA SOLA VEZ. Si hace falta repetirlo (ej. se corto a
# mitad de camino), borrar primero los eventos ya copiados en Supabase.
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde estan
#      call_reminder_auth.json, supabase_config.json, mdy_call_reminder.py
#      y datos_supabase.py.
#   2) Corre:  python backfill_eventos.py
#   3) Pega la salida completa para revisarla.
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds
from mdy_call_reminder import conectar_sheets, listar_eventos, _valor_evento


def main():
    print("1) Conectando a la hoja de Sheets de Eventos/TME...")
    worksheet = conectar_sheets()
    if worksheet is None:
        print("   ERROR: no se pudo conectar (revisa call_reminder_auth.json en esta carpeta).")
        sys.exit(1)
    registros = listar_eventos(worksheet)
    print(f"   OK - {len(registros)} evento(s) encontrados en Sheets.")

    print("\n2) Conectando a Supabase...")
    if not ds.SUPABASE_DISPONIBLE:
        print("   ERROR: falta la libreria - corre 'pip install supabase'.")
        sys.exit(1)
    cliente = ds.conectar_supabase()
    if cliente is None:
        print("   ERROR: no se pudo conectar (revisa supabase_config.json en esta carpeta).")
        sys.exit(1)
    print("   OK.")

    if not registros:
        print("\nNo hay eventos que copiar. Fin.")
        return

    print(f"\n3) Copiando {len(registros)} evento(s) a Supabase (esto puede tardar)...")
    ok = 0
    fallidos = 0
    filas_supabase = []
    for r in registros:
        status = str(_valor_evento(r, "status")).strip()
        try:
            duracion = float(_valor_evento(r, "tiempo_espera") or 0)
        except Exception:
            duracion = 0.0
        filas_supabase.append({
            "usuario": str(_valor_evento(r, "usuario")).strip(),
            "nombre_agente": str(_valor_evento(r, "nombre_agente")).strip(),
            "campana": str(_valor_evento(r, "campana")).strip(),
            "fecha_hora": str(_valor_evento(r, "fecha_hora")).strip() or None,
            "status": status,
            "tiempo_espera": duracion,
            "estado": "PENDIENTE" if status == "ESPERA" else "",
            "sustento_evidencia": "",
        })

    # Insertados en bloques (evita mandar decenas de miles de filas en un
    # solo pedido HTTP si hay mucho historial acumulado).
    TAMANO_BLOQUE = 500
    for i in range(0, len(filas_supabase), TAMANO_BLOQUE):
        bloque = filas_supabase[i:i + TAMANO_BLOQUE]
        try:
            cliente.table("eventos").insert(bloque).execute()
            ok += len(bloque)
            print(f"   OK - bloque {i} a {i + len(bloque) - 1} ({len(bloque)} eventos)")
        except Exception as e:
            fallidos += len(bloque)
            print(f"   ERROR - bloque {i} a {i + len(bloque) - 1}: {e}")

    print(f"\n4) Resumen: {ok} evento(s) copiados, {fallidos} fallido(s) (en bloque).")
    if fallidos:
        sys.exit(1)
    print("\nBACKFILL COMPLETO.")


if __name__ == "__main__":
    main()
