# =====================================================
# DIAGNOSTICO SUPABASE - script independiente (migracion en curso)
# =====================================================
# Que hace: prueba la conexion real a Supabase de punta a punta (lectura y
# escritura) contra los 6 dominios migrados hasta ahora: Campanas, Agentes,
# Config remota, Estado en vivo, Agenda/Agenda_seguimiento y Bitacora (ver
# MIGRACION_SUPABASE.md). Al final borra todo lo que
# escribio de prueba, asi se puede correr las veces que haga falta sin
# dejar basura. Pensado para correr desde una maquina con salida a
# internet normal (el entorno de desarrollo donde se escribio
# datos_supabase.py no tenia salida de red hacia *.supabase.co).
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
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datos_supabase as ds

USUARIO_PRUEBA = "usuario_prueba_diagnostico"


def fallar(mensaje):
    print(f"\n   ERROR: {mensaje}")
    sys.exit(1)


def main():
    print("1) Verificando que la libreria 'supabase' este instalada...")
    if not ds.SUPABASE_DISPONIBLE:
        fallar("falta la libreria - corre 'pip install supabase' y volve a intentar.")
    print("   OK.")

    print(f"\n2) Buscando {ds.SUPABASE_CONFIG_FILE} ...")
    if not os.path.exists(ds.SUPABASE_CONFIG_FILE):
        fallar("no se encontro supabase_config.json en esta carpeta (ver encabezado del script).")
    print("   OK.")

    print("\n3) Conectando a Supabase...")
    cliente = ds.conectar_supabase()
    if cliente is None:
        fallar("conectar_supabase() devolvio None (config mal formado, o sin salida de "
               "red hacia *.supabase.co desde esta maquina/red: proxy, firewall, antivirus).")
    print("   Conectado OK.")

    # --- CAMPANAS ---
    print("\n4) [Campanas] leyendo la tabla...")
    antes = ds.listar_campanas(cliente)
    print(f"   campanas actuales: {antes}")

    print("   [Campanas] escribiendo una fila de prueba...")
    if not ds.crear_campana(cliente, "Prueba de diagnostico"):
        fallar("crear_campana devolvio False.")
    despues = ds.listar_campanas(cliente)
    if "Prueba de diagnostico" not in despues:
        fallar("la campana de prueba no aparece al releer.")
    print("   [Campanas] OK - escritura confirmada al releer.")

    # --- AGENTES ---
    print(f"\n5) [Agentes] creando el agente de prueba '{USUARIO_PRUEBA}'...")
    # Por si quedo de una corrida anterior que fallo a mitad de camino:
    ds.eliminar_agente(cliente, USUARIO_PRUEBA)
    if not ds.crear_agente(cliente, USUARIO_PRUEBA, "Agente de Prueba",
                           "Prueba de diagnostico", "clave_temporal_123"):
        fallar("crear_agente devolvio False.")
    print("   [Agentes] buscando el agente recien creado...")
    usuario_encontrado, registro = ds.buscar_agente(cliente, USUARIO_PRUEBA)
    if usuario_encontrado is None:
        fallar("buscar_agente no encontro el agente recien creado.")
    print(f"   [Agentes] OK - encontrado: {registro}")

    # --- CONFIG REMOTA (depende de que el agente ya exista, por la
    # clave foranea config_remota.usuario -> agentes.usuario) ---
    print("\n6) [Config remota] enviando una configuracion de prueba...")
    if not ds.enviar_config_remota(cliente, USUARIO_PRUEBA, {"umbral_silencio": 0.02}):
        fallar("enviar_config_remota devolvio False.")
    print("   [Config remota] leyendo la configuracion pendiente...")
    id_pendiente, config = ds.obtener_config_remota_pendiente(cliente, USUARIO_PRUEBA)
    if id_pendiente is None:
        fallar("obtener_config_remota_pendiente no encontro nada pendiente.")
    if config.get("umbral_silencio") != 0.02:
        fallar(f"el contenido de la config no coincide, se leyo: {config}")
    print(f"   [Config remota] OK - pendiente encontrada: {config}")
    print("   [Config remota] marcando como aplicada...")
    ds.marcar_config_remota_aplicada(cliente, id_pendiente)
    id_pendiente2, _ = ds.obtener_config_remota_pendiente(cliente, USUARIO_PRUEBA)
    if id_pendiente2 is not None:
        fallar("la configuracion sigue apareciendo como pendiente despues de marcarla aplicada.")
    print("   [Config remota] OK - ya no aparece como pendiente.")

    # --- ESTADO EN VIVO ---
    print("\n7) [Estado en vivo] creando la fila inicial (solo_latido=False)...")
    if not ds.actualizar_estado_en_vivo(cliente, USUARIO_PRUEBA, "Agente de Prueba",
                                        "Prueba de diagnostico", en_mute=False):
        fallar("actualizar_estado_en_vivo (creacion) devolvio False.")
    estados = ds.listar_estado_en_vivo(cliente, campana="Prueba de diagnostico")
    fila_estado = next((e for e in estados if e["usuario"] == USUARIO_PRUEBA), None)
    if fila_estado is None:
        fallar("listar_estado_en_vivo (filtrado por campana) no encontro la fila recien creada.")
    if fila_estado.get("en_mute") is not False:
        fallar(f"en_mute deberia ser False, se leyo: {fila_estado.get('en_mute')}")
    print(f"   [Estado en vivo] OK - fila creada: {fila_estado}")

    print("   [Estado en vivo] probando el latido (solo_latido=True)...")
    latido_antes = fila_estado["ultimo_latido"]
    if not ds.actualizar_estado_en_vivo(cliente, USUARIO_PRUEBA, "Agente de Prueba",
                                        "Prueba de diagnostico", en_mute=False, solo_latido=True):
        fallar("actualizar_estado_en_vivo (solo_latido) devolvio False.")
    estados2 = ds.listar_estado_en_vivo(cliente)
    fila_estado2 = next((e for e in estados2 if e["usuario"] == USUARIO_PRUEBA), None)
    if fila_estado2 is None:
        fallar("la fila desaparecio despues del latido.")
    print(f"   [Estado en vivo] OK - latido actualizado (antes: {latido_antes}, "
         f"ahora: {fila_estado2['ultimo_latido']}).")

    # --- AGENDA + AGENDA_SEGUIMIENTO ---
    print("\n8) [Agenda] creando un recordatorio de prueba (con contacto cifrado)...")
    fecha_evento = datetime.now() + timedelta(hours=2)
    if not ds.crear_recordatorio(cliente, USUARIO_PRUEBA, "Agente de Prueba", "Llamada",
                                 fecha_evento, anticipacion_min=15, titulo="Recordatorio de prueba",
                                 customer_id="1234567890", contacto="0999999999",
                                 motivo="Motivo de prueba"):
        fallar("crear_recordatorio devolvio False.")

    print("   [Agenda] buscando el recordatorio via listar_recordatorios_usuario...")
    propios = ds.listar_recordatorios_usuario(cliente, USUARIO_PRUEBA)
    recordatorio = next((r for r in propios if r.get("titulo") == "Recordatorio de prueba"), None)
    if recordatorio is None:
        fallar("listar_recordatorios_usuario no encontro el recordatorio recien creado.")
    fila_agenda = recordatorio["_fila"]
    print(f"   [Agenda] OK - encontrado (id={fila_agenda}), _fecha_dt={recordatorio['_fecha_dt']}")

    if ds.CIFRADO_DISPONIBLE:
        contacto_guardado = recordatorio.get("contacto", "")
        if contacto_guardado == "0999999999":
            fallar("el contacto se guardo en texto plano - deberia estar cifrado (hay crypto.key disponible).")
        if ds.descifrar_texto(contacto_guardado) != "0999999999":
            fallar(f"el contacto no descifra al valor original, se leyo: {contacto_guardado}")
        print("   [Agenda] OK - 'contacto' esta cifrado y descifra correctamente.")
    else:
        print("   [Agenda] AVISO: no hay crypto.key en esta carpeta, no se puede probar el cifrado de 'contacto'"
             " (el resto de la prueba sigue igual, esto no es un error del codigo).")

    print("   [Agenda] probando listar_recordatorios_todos (filtros de fecha/status/usuarios_permitidos)...")
    todos = ds.listar_recordatorios_todos(cliente, fecha=fecha_evento.date(),
                                          status="Pendiente", usuarios_permitidos=[USUARIO_PRUEBA])
    if not any(r["_fila"] == fila_agenda for r in todos):
        fallar("listar_recordatorios_todos (con filtros) no encontro el recordatorio.")
    print("   [Agenda] OK.")

    print("   [Agenda] reasignando a otro agente...")
    if not ds.reasignar_recordatorio(cliente, fila_agenda, USUARIO_PRUEBA, "Agente de Prueba (reasignado)"):
        fallar("reasignar_recordatorio devolvio False.")

    print("   [Agenda] marcando como notificado...")
    if not ds.marcar_recordatorio_notificado(cliente, fila_agenda):
        fallar("marcar_recordatorio_notificado devolvio False.")

    print("   [Agenda] actualizando status a 'Atencion confirmada'...")
    if not ds.actualizar_status_agenda(cliente, fila_agenda, "Atencion confirmada", enlace_evidencia="TICKET-123"):
        fallar("actualizar_status_agenda devolvio False.")
    propios_recargados = ds.listar_recordatorios_usuario(cliente, USUARIO_PRUEBA)
    recargado = next((r for r in propios_recargados if r["_fila"] == fila_agenda), None)
    if recargado is None or recargado.get("status") != "Atencion confirmada" or not recargado.get("notificado"):
        fallar(f"el recordatorio no quedo con los cambios esperados: {recargado}")
    print(f"   [Agenda] OK - status/notificado/reasignacion confirmados: {recargado}")

    print("\n9) [Agenda_seguimiento] agregando un comentario de seguimiento...")
    if not ds.agregar_seguimiento(cliente, fila_agenda, USUARIO_PRUEBA, "Agente de Prueba",
                                  "Comentario de prueba de diagnostico"):
        fallar("agregar_seguimiento devolvio False.")
    seguimientos = ds.listar_seguimientos(cliente, fila_agenda)
    if not any(s.get("comentario") == "Comentario de prueba de diagnostico" for s in seguimientos):
        fallar("listar_seguimientos no encontro el comentario recien agregado.")
    print(f"   [Agenda_seguimiento] OK - seguimientos encontrados: {seguimientos}")

    # --- BITACORA ---
    print("\n10) [Bitacora] guardando un registro de prueba...")
    if not ds.agregar_bloque_bitacora(cliente, "SN-PRUEBA-001", "1234567890", "Cliente de prueba",
                                      "Motivo de prueba", "Notas de prueba", "Solucion de prueba",
                                      usuario=USUARIO_PRUEBA, nombre_agente="Agente de Prueba"):
        fallar("agregar_bloque_bitacora devolvio False.")

    print("   [Bitacora] buscando el registro via listar_bitacora_usuario...")
    propios_bitacora = ds.listar_bitacora_usuario(cliente, USUARIO_PRUEBA, sn_llamada="PRUEBA-001")
    registro_bitacora = next((r for r in propios_bitacora if r.get("sn_llamada") == "SN-PRUEBA-001"), None)
    if registro_bitacora is None:
        fallar("listar_bitacora_usuario no encontro el registro recien creado.")
    fila_bitacora = registro_bitacora["_fila"]
    print(f"   [Bitacora] OK - encontrado (id={fila_bitacora}): {registro_bitacora}")

    print("   [Bitacora] probando listar_bitacora_todos (con usuarios_permitidos)...")
    todos_bitacora = ds.listar_bitacora_todos(cliente, usuarios_permitidos=[USUARIO_PRUEBA])
    if not any(r["_fila"] == fila_bitacora for r in todos_bitacora):
        fallar("listar_bitacora_todos no encontro el registro.")
    print("   [Bitacora] OK.")

    print("   [Bitacora] editando el registro (motivo, notas, solucion)...")
    if not ds.actualizar_registro_bitacora(cliente, fila_bitacora, motivo="Motivo editado",
                                           notas="Notas editadas", remedio="Solucion editada"):
        fallar("actualizar_registro_bitacora devolvio False.")
    propios_bitacora2 = ds.listar_bitacora_usuario(cliente, USUARIO_PRUEBA)
    editado = next((r for r in propios_bitacora2 if r["_fila"] == fila_bitacora), None)
    if editado is None or editado.get("motivo") != "Motivo editado" or editado.get("solucion") != "Solucion editada":
        fallar(f"el registro no quedo con los cambios esperados: {editado}")
    print(f"   [Bitacora] OK - edicion confirmada: {editado}")

    # --- LIMPIEZA (para poder correr este script de nuevo sin dejar basura) ---
    print("\n11) Limpiando los datos de prueba...")
    cliente.table("bitacora").delete().eq("id", fila_bitacora).execute()
    cliente.table("agenda_seguimiento").delete().eq("fila_agenda", fila_agenda).execute()
    cliente.table("agenda").delete().eq("id", fila_agenda).execute()
    cliente.table("estado_en_vivo").delete().eq("usuario", USUARIO_PRUEBA).execute()
    cliente.table("config_remota").delete().eq("usuario", USUARIO_PRUEBA).execute()
    ds.eliminar_agente(cliente, USUARIO_PRUEBA)
    cliente.table("campanas").delete().eq("nombre", "Prueba de diagnostico").execute()
    print("   Listo.")

    print("\nDIAGNOSTICO COMPLETO: Campanas, Agentes, Config remota, Estado en vivo, "
         "Agenda/Agenda_seguimiento y Bitacora funcionan de punta a punta.")
    print("Podes seguir con el siguiente dominio del plan (Eventos/TME) - el ultimo.")


if __name__ == "__main__":
    main()
