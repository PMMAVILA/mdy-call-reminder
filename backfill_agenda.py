# =====================================================
# BACKFILL AGENDA + AGENDA_SEGUIMIENTO - script independiente, se corre
# UNA VEZ (o de nuevo cuando haga falta resincronizar)
# =====================================================
# Que hace: copia los recordatorios que ya existen HOY en la hoja de
# Sheets (AGENDA + AGENDA_SEGUIMIENTO) hacia las tablas de Supabase. Es
# el paso 2 de la seccion 4 de MIGRACION_SUPABASE.md para el dominio
# Agenda.
#
# IMPORTANTE sobre "Contacto": en Sheets ese campo YA esta cifrado
# (Fernet). Este script lo copia TAL CUAL a Supabase, sin descifrar ni
# volver a cifrar - por eso NO pasa por datos_supabase.crear_recordatorio()
# (esa funcion cifra el valor que recibe, y volveria a cifrar un valor ya
# cifrado, quedando ilegible para siempre). En su lugar hace un insert
# directo a la tabla, igual que el resto de los campos (preservando
# status/notificado/fecha de creacion originales en vez de resetearlos
# como hace un alta nueva).
#
# Puente Sheets<->Supabase: cada recordatorio se guarda con su numero de
# fila de Sheets en la columna "sheets_fila" (unique). Es SEGURO correrlo
# mas de una vez: hace upsert por esa columna, asi que un recordatorio ya
# copiado se actualiza en vez de duplicarse. Los seguimientos de cada
# recordatorio se borran y se vuelven a insertar en cada corrida (son
# comentarios, no tiene sentido intentar un upsert fila por fila ahi).
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde estan
#      call_reminder_auth.json, supabase_config.json, mdy_call_reminder.py
#      y datos_supabase.py.
#   2) Corre:  python backfill_agenda.py
#   3) Pega la salida completa para revisarla.
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds
from mdy_call_reminder import (
    conectar_hoja_agenda, conectar_hoja_seguimiento,
    listar_recordatorios_todos, listar_seguimientos,
)


def _bool_notificado(valor):
    return str(valor or "").strip().lower() in ("si", "yes", "true", "1")


def main():
    print("1) Conectando a la hoja de Sheets 'AGENDA'...")
    worksheet_agenda = conectar_hoja_agenda()
    if worksheet_agenda is None:
        print("   ERROR: no se pudo conectar (revisa call_reminder_auth.json en esta carpeta).")
        sys.exit(1)
    recordatorios = listar_recordatorios_todos(worksheet_agenda)
    print(f"   OK - {len(recordatorios)} recordatorio(s) encontrados en Sheets.")

    print("\n2) Conectando a la hoja de Sheets 'AGENDA_SEGUIMIENTO'...")
    worksheet_seguimiento = conectar_hoja_seguimiento()
    if worksheet_seguimiento is None:
        print("   ERROR: no se pudo conectar.")
        sys.exit(1)
    print("   OK.")

    print("\n3) Conectando a Supabase...")
    if not ds.SUPABASE_DISPONIBLE:
        print("   ERROR: falta la libreria - corre 'pip install supabase'.")
        sys.exit(1)
    cliente = ds.conectar_supabase()
    if cliente is None:
        print("   ERROR: no se pudo conectar (revisa supabase_config.json en esta carpeta).")
        sys.exit(1)
    print("   OK.")

    if not recordatorios:
        print("\nNo hay recordatorios que copiar. Fin.")
        return

    print(f"\n4) Copiando {len(recordatorios)} recordatorio(s) a Supabase...")
    ok = 0
    fallidos = []
    total_seguimientos = 0
    for r in recordatorios:
        fila_sheets = r["_fila"]
        fila_supabase = {
            "sheets_fila": fila_sheets,
            "usuario": str(r.get("Usuario", "")).strip(),
            "nombre_agente": str(r.get("Nombre del agente", "")).strip(),
            "tipo_seguimiento": str(r.get("Tipo de seguimiento", "")).strip(),
            "notas_evento": str(r.get("Notas del evento", "")).strip(),
            "notificado": _bool_notificado(r.get("Notificado")),
            "status": str(r.get("Status", "")).strip() or "Pendiente",
            "enlace_evidencia": str(r.get("Enlace evidencia", "")).strip(),
            "titulo": str(r.get("Titulo", "")).strip(),
            "customer_id": str(r.get("Customer ID", "")).strip(),
            "contacto": str(r.get("Contacto", "")).strip(),  # YA cifrado en Sheets, se copia tal cual
            "asunto": str(r.get("Asunto", "")).strip(),
            "nro_sot": str(r.get("Nro de SOT", "")).strip(),
            "motivo": str(r.get("Motivo", "")).strip(),
            "detalle": str(r.get("Detalle", "")).strip(),
            "prioridad": str(r.get("Prioridad", "")).strip(),
            "asignado_por": str(r.get("Asignado por", "")).strip(),
        }
        try:
            fila_supabase["anticipacion_minutos"] = int(float(r.get("Anticipacion (minutos)", 0) or 0))
        except Exception:
            fila_supabase["anticipacion_minutos"] = 0
        if r.get("_fecha_dt") is not None:
            fila_supabase["fecha_hora_evento"] = r["_fecha_dt"].isoformat()
        fecha_creacion = str(r.get("Fecha de creacion", "")).strip()
        if fecha_creacion:
            fila_supabase["fecha_creacion"] = fecha_creacion
        try:
            resp = cliente.table("agenda").upsert(fila_supabase, on_conflict="sheets_fila").execute()
            id_supabase = resp.data[0]["id"] if resp.data else None
            if id_supabase is None:
                raise RuntimeError("upsert no devolvio id")
            ok += 1
            print(f"   OK - fila Sheets {fila_sheets} -> id Supabase {id_supabase} "
                 f"({fila_supabase['usuario']}, {fila_supabase['status']})")
        except Exception as e:
            fallidos.append(fila_sheets)
            print(f"   ERROR - fila Sheets {fila_sheets}: {e}")
            continue

        seguimientos = listar_seguimientos(worksheet_seguimiento, fila_sheets)
        cliente.table("agenda_seguimiento").delete().eq("fila_agenda", id_supabase).execute()
        for s in seguimientos:
            try:
                cliente.table("agenda_seguimiento").insert({
                    "fila_agenda": id_supabase,
                    "usuario": str(s.get("Usuario", "")).strip(),
                    "nombre_agente": str(s.get("Nombre del agente", "")).strip(),
                    "fecha_hora": str(s.get("Fecha y hora", "")).strip() or None,
                    "comentario": str(s.get("Comentario", "")).strip(),
                }).execute()
                total_seguimientos += 1
            except Exception as e:
                print(f"      ERROR al copiar un seguimiento de la fila {fila_sheets}: {e}")

    print(f"\n5) Resumen: {ok} recordatorio(s) copiados, {len(fallidos)} fallido(s), "
         f"{total_seguimientos} seguimiento(s) copiados.")
    if fallidos:
        print(f"   Filas de Sheets que fallaron: {fallidos}")
        sys.exit(1)
    print("\nBACKFILL COMPLETO.")


if __name__ == "__main__":
    main()
