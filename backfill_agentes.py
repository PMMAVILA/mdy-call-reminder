# =====================================================
# BACKFILL AGENTES - script independiente, se corre UNA VEZ
# =====================================================
# Que hace: copia los agentes que ya existen HOY en la hoja de Sheets
# hacia la tabla "agentes" de Supabase. Es el paso 2 de la seccion 4 de
# MIGRACION_SUPABASE.md para el dominio Agentes.
#
# IMPORTANTE sobre la contraseña: en Sheets la columna "Contrasena" ya
# guarda el HASH (SHA-256), no la contraseña en texto plano - nadie tiene
# acceso a la contraseña real, ni siquiera este script. Por eso este
# backfill copia ese hash TAL CUAL a la columna contrasena_hash de
# Supabase, sin pasar por crear_agente()/hash_password() de
# datos_supabase.py (esas funciones estan pensadas para un alta nueva con
# contraseña en texto plano, y volverian a hashear un hash ya hecho -
# resultado incorrecto, rompería el login si algun dia se cortan las
# lecturas de Agentes a Supabase).
#
# Es SEGURO correrlo mas de una vez: hace upsert por "usuario" (la clave
# primaria), asi que un agente que ya este en Supabase no se duplica,
# solo se vuelve a escribir igual (o se actualiza si cambio algo en
# Sheets desde la ultima corrida).
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde estan
#      call_reminder_auth.json, supabase_config.json, mdy_call_reminder.py
#      y datos_supabase.py.
#   2) Corre:  python backfill_agentes.py
#   3) Pega la salida completa para revisarla (no muestra ninguna
#      contraseña ni hash en pantalla).
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds
from mdy_call_reminder import (
    conectar_hoja_agentes, listar_agentes, rol_de_registro,
    campanas_asignadas_de_registro, clave_pendiente_de_cambio,
)


def main():
    print("1) Conectando a la hoja de Sheets 'Agentes'...")
    worksheet = conectar_hoja_agentes()
    if worksheet is None:
        print("   ERROR: no se pudo conectar (revisa call_reminder_auth.json en esta carpeta).")
        sys.exit(1)
    registros = listar_agentes(worksheet)
    print(f"   OK - {len(registros)} agente(s) encontrados en Sheets.")
    if not registros:
        print("\nNo hay nada que copiar. Fin.")
        return

    print("\n2) Conectando a Supabase...")
    if not ds.SUPABASE_DISPONIBLE:
        print("   ERROR: falta la libreria - corre 'pip install supabase'.")
        sys.exit(1)
    cliente = ds.conectar_supabase()
    if cliente is None:
        print("   ERROR: no se pudo conectar (revisa supabase_config.json en esta carpeta).")
        sys.exit(1)
    print("   OK.")

    print(f"\n3) Copiando {len(registros)} agente(s) a Supabase (con el hash de contraseña tal cual, sin re-hashear)...")
    ok = 0
    fallidos = []
    for registro in registros:
        usuario = str(registro.get("Usuario", "")).strip()
        if not usuario:
            continue
        fila_supabase = {
            "usuario": usuario,
            "nombre_agente": str(registro.get("Nombre del Agente", "")).strip(),
            "campana": str(registro.get("Campana", "")).strip(),
            "contrasena_hash": str(registro.get("Contrasena", "")).strip(),
            "debe_cambiar_clave": clave_pendiente_de_cambio(registro),
            "rol": rol_de_registro(registro),
            "campanas_asignadas": campanas_asignadas_de_registro(registro),
            "activo": True,
        }
        fecha_alta = str(registro.get("Fecha de Alta", "")).strip()
        if fecha_alta:
            fila_supabase["fecha_alta"] = fecha_alta
        try:
            cliente.table("agentes").upsert(fila_supabase).execute()
            ok += 1
            print(f"   OK - {usuario!r} (rol={fila_supabase['rol']}, campana={fila_supabase['campana']!r})")
        except Exception as e:
            fallidos.append(usuario)
            print(f"   ERROR - {usuario!r}: {e}")

    print(f"\n4) Verificando en Supabase...")
    en_supabase = {a["usuario"] for a in ds.listar_agentes(cliente, incluir_inactivos=True)}
    usuarios_sheets = {str(r.get("Usuario", "")).strip() for r in registros if str(r.get("Usuario", "")).strip()}
    faltantes = usuarios_sheets - en_supabase

    print()
    if faltantes:
        print(f"BACKFILL INCOMPLETO: {len(faltantes)} agente(s) no quedaron en Supabase: {sorted(faltantes)}")
        sys.exit(1)
    else:
        print(f"BACKFILL COMPLETO: los {len(usuarios_sheets)} agentes de Sheets ya estan en Supabase.")


if __name__ == "__main__":
    main()
