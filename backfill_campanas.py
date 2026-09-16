# =====================================================
# BACKFILL CAMPANAS - script independiente, se corre UNA VEZ
# =====================================================
# Que hace: copia las campanas que ya existen HOY en la hoja de Sheets
# ("Campanas", dentro del libro de Agentes) hacia la tabla "campanas" de
# Supabase. Es el paso 2 de la seccion 4 de MIGRACION_SUPABASE.md para el
# dominio Campanas - sin este backfill, el desplegable de campanas
# apareceria vacio en Supabase aunque en Sheets ya haya varias cargadas.
#
# Es SEGURO correrlo mas de una vez: crear_campana() hace upsert por
# nombre, asi que una campana que ya este en Supabase no se duplica ni
# falla, solo se vuelve a escribir igual.
#
# Como usarlo:
#   1) Copia este archivo a la MISMA carpeta donde estan
#      call_reminder_auth.json, supabase_config.json, mdy_call_reminder.py
#      y datos_supabase.py.
#   2) Corre:  python backfill_campanas.py
#   3) Pega la salida completa para revisarla.
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds
from mdy_call_reminder import conectar_hoja_campanas, listar_campanas


def main():
    print("1) Conectando a la hoja de Sheets 'Campanas'...")
    worksheet = conectar_hoja_campanas()
    if worksheet is None:
        print("   ERROR: no se pudo conectar (revisa call_reminder_auth.json en esta carpeta).")
        sys.exit(1)
    nombres = listar_campanas(worksheet)
    print(f"   OK - {len(nombres)} campana(s) encontradas en Sheets: {nombres}")
    if not nombres:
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

    print(f"\n3) Copiando {len(nombres)} campana(s) a Supabase...")
    ok = 0
    fallidas = []
    for nombre in nombres:
        if ds.crear_campana(cliente, nombre):
            ok += 1
            print(f"   OK - {nombre!r}")
        else:
            fallidas.append(nombre)
            print(f"   ERROR - {nombre!r}")

    print(f"\n4) Verificando en Supabase...")
    en_supabase = ds.listar_campanas(cliente)
    print(f"   Campanas ahora en Supabase: {en_supabase}")
    faltantes = [n for n in nombres if n.strip().lower() not in {s.strip().lower() for s in en_supabase}]

    print()
    if faltantes:
        print(f"BACKFILL INCOMPLETO: {len(faltantes)} campana(s) no quedaron en Supabase: {faltantes}")
        sys.exit(1)
    else:
        print(f"BACKFILL COMPLETO: las {len(nombres)} campanas de Sheets ya estan en Supabase.")


if __name__ == "__main__":
    main()
