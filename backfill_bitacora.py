# =====================================================
# BACKFILL BITACORA - script independiente, se corre UNA VEZ (o de nuevo
# cuando haga falta resincronizar)
# =====================================================
# Que hace: copia los registros que ya existen HOY en la hoja de Sheets
# "Bitacora" hacia la tabla de Supabase. Es el paso 2 de la seccion 4 de
# MIGRACION_SUPABASE.md para el dominio Bitacora.
#
# Nota: a diferencia de Agenda, Bitacora NO usa cifrado (ver
# MIGRACION_SUPABASE.md, correccion en la seccion "Estado actual") - los
# campos se copian en texto plano tal cual estan en Sheets, sin ningun
# procesamiento especial.
#
# Puente Sheets<->Supabase: cada registro se guarda con su numero de fila
# de Sheets en la columna "sheets_fila" (unique). Es SEGURO correrlo mas
# de una vez: hace upsert por esa columna, asi que un registro ya copiado
# se actualiza en vez de duplicarse.
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde estan
#      call_reminder_auth.json, supabase_config.json, mdy_call_reminder.py
#      y datos_supabase.py.
#   2) Corre:  python backfill_bitacora.py
#   3) Pega la salida completa para revisarla.
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds
from mdy_call_reminder import conectar_hoja_bitacora, listar_bitacora_todos


def main():
    print("1) Conectando a la hoja de Sheets 'Bitacora'...")
    worksheet = conectar_hoja_bitacora()
    if worksheet is None:
        print("   ERROR: no se pudo conectar (revisa call_reminder_auth.json en esta carpeta).")
        sys.exit(1)
    registros = listar_bitacora_todos(worksheet)
    print(f"   OK - {len(registros)} registro(s) encontrados en Sheets.")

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
        print("\nNo hay registros que copiar. Fin.")
        return

    print(f"\n3) Copiando {len(registros)} registro(s) a Supabase...")
    ok = 0
    fallidos = []
    for r in registros:
        fila_sheets = r["_fila"]
        fila_supabase = {
            "sheets_fila": fila_sheets,
            "usuario": str(r.get("Usuario", "")).strip(),
            "nombre_agente": str(r.get("Nombre del agente", "")).strip(),
            "sn_llamada": str(r.get("SN de llamada", "")).strip(),
            "motivo": str(r.get("Motivo de llamada", "")).strip(),
            "notas": str(r.get("Notas de la llamada", "")).strip(),
            "solucion": str(r.get("solucion", "")).strip(),
            "customer_id": str(r.get("Customer ID", "")).strip(),
        }
        fecha_guardado = str(r.get("Fecha y hora de guardado", "")).strip()
        if fecha_guardado:
            fila_supabase["fecha_guardado"] = fecha_guardado
        fecha_modificacion = str(r.get("Fecha de ultima modificacion", "")).strip()
        if fecha_modificacion:
            fila_supabase["fecha_modificacion"] = fecha_modificacion
        try:
            resp = cliente.table("bitacora").upsert(fila_supabase, on_conflict="sheets_fila").execute()
            id_supabase = resp.data[0]["id"] if resp.data else None
            if id_supabase is None:
                raise RuntimeError("upsert no devolvio id")
            ok += 1
            print(f"   OK - fila Sheets {fila_sheets} -> id Supabase {id_supabase} ({fila_supabase['usuario']})")
        except Exception as e:
            fallidos.append(fila_sheets)
            print(f"   ERROR - fila Sheets {fila_sheets}: {e}")

    print(f"\n4) Resumen: {ok} registro(s) copiados, {len(fallidos)} fallido(s).")
    if fallidos:
        print(f"   Filas de Sheets que fallaron: {fallidos}")
        sys.exit(1)
    print("\nBACKFILL COMPLETO.")


if __name__ == "__main__":
    main()
