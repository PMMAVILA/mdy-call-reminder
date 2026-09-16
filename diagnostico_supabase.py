# =====================================================
# DIAGNOSTICO SUPABASE - script independiente (migracion en curso)
# =====================================================
# Que hace: prueba la conexion real a Supabase de punta a punta (lectura y
# escritura) contra la tabla "campanas" (el primer dominio migrado, ver
# MIGRACION_SUPABASE.md). Util para validar que datos_supabase.py funciona
# ANTES de seguir migrando el resto de los dominios - este script se penso
# especificamente para correr desde una maquina con salida a internet
# normal (el entorno de desarrollo donde se escribio datos_supabase.py no
# tenia salida de red hacia *.supabase.co, asi que ese archivo nunca se
# probo de punta a punta hasta ahora).
#
# Como usarlo:
#   1) Crea, en la MISMA carpeta que este script (junto a
#      mdy_call_reminder.py y datos_supabase.py), un archivo
#      "supabase_config.json" con el siguiente contenido exacto:
#
#      {
#        "url": "https://jknxeakeayjgatfqbwmm.supabase.co",
#        "key": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImprbnhlYWtlYXlqZ2F0ZnFid21tIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODk1MDE5MTEsImV4cCI6MjEwNTA3NzkxMX0.70fjD33T44Y7LggiiwlLDbdkJPrZoN24amaaxR93Ie0"
#      }
#
#      (nunca subir este archivo al repo - ya esta cubierto por .gitignore)
#
#   2) Instala la libreria (una sola vez):  pip install supabase
#
#   3) Corre:  python diagnostico_supabase.py
#
#   4) Pega la salida completa para revisarla.
# =====================================================
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds


def main():
    print("1) Verificando que la libreria 'supabase' este instalada...")
    if not ds.SUPABASE_DISPONIBLE:
        print("   FALTA: corre 'pip install supabase' y volve a intentar.")
        sys.exit(1)
    print("   OK.")

    print(f"\n2) Buscando {ds.SUPABASE_CONFIG_FILE} ...")
    if not os.path.exists(ds.SUPABASE_CONFIG_FILE):
        print("   NO ENCONTRADO: crea supabase_config.json en esta misma carpeta")
        print("   (ver las instrucciones en el encabezado de este script).")
        sys.exit(1)
    print("   OK.")

    print("\n3) Conectando a Supabase...")
    cliente = ds.conectar_supabase()
    if cliente is None:
        print("   ERROR: conectar_supabase() devolvio None.")
        print("   Motivos tipicos: supabase_config.json mal formado, o sin")
        print("   salida de red hacia *.supabase.co desde esta maquina/red")
        print("   (proxy, firewall corporativo, antivirus).")
        sys.exit(1)
    print("   Conectado OK.")

    print("\n4) Leyendo la tabla 'campanas' (deberia estar vacia en un")
    print("   proyecto nuevo, o mostrar lo que ya se haya cargado antes)...")
    antes = ds.listar_campanas(cliente)
    print(f"   campanas actuales: {antes}")

    print("\n5) Escribiendo una fila de prueba ('Prueba de diagnostico')...")
    ok = ds.crear_campana(cliente, "Prueba de diagnostico")
    if not ok:
        print("   ERROR: crear_campana devolvio False - algo fallo al escribir.")
        print("   (revisa la salida de arriba/abajo por si hay mas pistas)")
        sys.exit(1)
    print("   Escritura OK.")

    print("\n6) Releyendo la tabla para confirmar que la fila quedo guardada...")
    despues = ds.listar_campanas(cliente)
    print(f"   campanas ahora: {despues}")
    if "Prueba de diagnostico" in despues:
        print("\n   TODO OK: la escritura se ve reflejada en la lectura siguiente.")
    else:
        print("\n   RARO: crear_campana no tiro error pero la fila no aparece al")
        print("   releer - avisa esto especificamente si pasa.")
        sys.exit(1)

    print("\nDIAGNOSTICO COMPLETO: la conexion a Supabase funciona de punta a punta.")
    print("Podes seguir con el siguiente dominio del plan (Config remota).")


if __name__ == "__main__":
    main()
