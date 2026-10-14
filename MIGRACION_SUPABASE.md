# Plan de migración: Google Sheets → Supabase

Este documento vive en su propia rama (`migracion-supabase`) para no tocar la rama de trabajo actual sobre Sheets. La idea es que el trabajo de migración avance acá, en paralelo, sin arriesgar lo que ya está en producción.

## Seguridad (2026-10-14) - login con Supabase Auth y RLS

**Reemplaza la decisión anterior de dejar RLS apagado** (secciones de abajo). Supabase avisó (`rls_disabled_in_public`, nivel crítico) que con la clave `anon` que va dentro del instalador cualquiera podía leer, modificar o borrar todas las tablas, incluidos los hashes de las claves (SHA-256 sin sal).

**Cómo queda:**
- **Cuentas de Supabase Auth:** cada usuario de `agentes` tiene una. Las crea y mantiene un trigger (`mdy_priv.sincronizar_auth`).
  - Email: `<usuario>@mdycallreminder.app`. No se envían correos.
  - Password: el mismo `hash_password(clave)` de siempre, así nadie tuvo que cambiar su clave.
  - Cambios de clave, altas y bajas (`activo=false` → bloqueado) se reflejan solos.
- **Login del app:** la clave se valida en Supabase Auth (`datos_supabase.iniciar_sesion`). Con la sesión iniciada, cada pedido lleva el token del usuario. El acceso de Ejecutivo/Master en la PC de un agente se valida con un cliente aparte y, mientras el panel está abierto, la base atiende como ese Ejecutivo.
- **Reglas por rol y campaña (RLS):** están en `supabase/migrations/20261014_seguridad_2_politicas.sql` y copian las del app:
  - Agente: solo lo suyo.
  - Supervisor: su campaña.
  - Ejecutivo: sus campañas asignadas, o todas si no tiene asignadas.
  - Master: todo.

  Un trigger impide subirse de rol o cambiarse de campaña. Nadie puede leer `contrasena_hash` desde el app.

**Despliegue en 2 pasos:**
1. **Hecho:** cuentas de Auth, triggers y políticas creadas, con RLS todavía apagado. Las builds viejas siguen funcionando.
2. **Hecho el 2026-10-14:** se activó con la build `2026-10-14.36` instalada en la PC de pruebas. Antes de eso, la condición era que todas las PCs tuvieran la build `2026-10-14.35` o posterior: aplicar `supabase/migrations/20261014_seguridad_3_activar.sql`. Activa RLS y quita todo acceso a `anon`. Desde ahí, las builds viejas ya no entran.

**La web móvil (`BDMDY/call-reminder-web`, en Vercel)** usa la misma base y sus tablas `push_subs` y `push_notificados`. Es un backend que valida usuario y campaña en su propio código y nunca expone la clave al navegador. Antes del paso 2, su variable `SUPABASE_KEY` en Vercel tiene que pasar de la clave `anon` a la `service_role`: la legacy, en formato JWT, porque `supabase==2.9.1` rechaza las claves nuevas `sb_secret_...`. La parte 3 activa RLS también en las tablas push, sin políticas: solo las alcanza la web con `service_role`.

## Fix (2026-10-05) - consultas cortadas en 1000 filas

**Bug:** la API de Supabase (PostgREST) devuelve como máximo **1000 filas por pedido** (opción "Max rows" por defecto), sin avisar que cortó. Todas las `listar_*` de `datos_supabase.py` hacían un solo `.execute()` y recién después filtraban fecha/campaña en Python, así que con más de 1000 filas en la tabla los reportes (TME/eventos, bitácora, agenda) salían **incompletos en silencio**, y el filtro por fecha se aplicaba sobre un recorte arbitrario. `eventos` ya tenía 990 filas con un solo usuario de prueba.

**Arreglo** (solo `datos_supabase.py`, mismas firmas y mismo resultado para la app):
- `_traer_todas()` pagina de a 1000 con orden fijo por clave primaria hasta traer todo.
- Los filtros de fecha (`gte`/`lt` del día), campaña (`ilike` amplio) y SN de llamada se mandan al servidor para descargar solo lo necesario (ahorra transferencia del plan). Los filtros en Python se mantienen después como red de seguridad, así que el resultado es idéntico al de antes.
- `_traer_todas_con_respaldo()`: si el servidor rechaza un filtro (ej. un nombre de campaña con caracteres raros), repite la consulta sin filtros del servidor en vez de devolver una lista vacía.

## Ajustes de consumo (2026-10-05) - pensado para 150 usuarios en plan Free

Objetivo: bajar la transferencia mensual (egress) de ~50-250 GB a ~4-5 GB con 135 agentes + 15 supervisores.

| Qué | Antes | Ahora |
|---|---|---|
| Latido de agente (`_latido_estado_en_vivo`) | cada 20s | cada 60s (`INTERVALO_LATIDO_MS`); umbral de "conectado" 60s → 120s (`UMBRAL_LATIDO_SEG`) |
| Config remota, agente (`_verificar_config_remota`) | sondeo cada 25s | al iniciar sesión y cada 5 min (`INTERVALO_CONFIG_REMOTA_MS`) |
| Config remota, supervisor | 1 petición por agente, sin límite | 1 sola petición para todos (`enviar_config_remota_lote`), máximo 10 envíos por minuto por supervisor (`MAX_ENVIOS_CONFIG_REMOTA_POR_MINUTO`) |
| Mutes del supervisor (cada 7s) | todos los agentes | solo `en_mute = true` con latido de los últimos 120s (casi siempre vacío) |
| Agenda del supervisor (inicio cada 60s, cumplimiento) | toda la historia de la campaña en cada refresco | ventana (inicio del mes o de la semana) la primera vez; después **solo lo que cambió** |
| Agenda del agente (cada 15 min) | toda su historia | desde el mes anterior + los no notificados al iniciar sesión; después solo lo que cambió; meses más viejos se cargan al navegar el calendario |

**Sincronización incremental de agenda** - migraciones `agenda_columnas_sincronizacion`, `agenda_funcion_actualizado`, `agenda_trigger_actualizado`, `agenda_indice_actualizado_en`:
- `agenda.actualizado_en` (timestamptz): la pone el trigger `agenda_actualizado` con `now()` en cada INSERT/UPDATE - reloj del servidor, no de cada PC.
- `agenda.usuario_anterior`: el mismo trigger guarda el dueño previo al reasignar, para que el agente que pierde el recordatorio lo saque de su cache en la consulta incremental.
- La app pide `actualizado_en > cursor - 10s` (`MARGEN_SINCRONIZACION_AGENDA`, por transacciones que confirman con una marca un poco anterior; repetir filas no hace daño, se pisan por id).
- Las acciones del supervisor (crear, reasignar, atender) ya no tiran el cache entero: `_invalidar_agenda_todos()` fuerza una consulta incremental.

## 0. CORTE COMPLETO (2026-09-16) - Google Sheets desconectado del todo

Después de confirmar los 7 dominios con doble escritura en producción real, se pidió explícitamente cortar Sheets del todo (lecturas Y escrituras), no solo las lecturas como sugería el plan original paso a paso de la sección 4. Ya está hecho en esta rama.

**Qué cambió, en concreto:**
- Los ~25 `conectar_hoja_*()`/`conectar_sheets()` de `mdy_call_reminder.py` ya no tocan Google (ni `gspread`, ni `call_reminder_auth.json`) - todos devuelven el mismo cliente de Supabase compartido (`datos_supabase.conectar_supabase()`, con una sola conexión cacheada a nivel de módulo, ver `_conectar_supabase_con_log()`).
- Cada función CRUD (`listar_agentes`, `crear_recordatorio`, `agregar_bloque_bitacora`, etc.) ahora **delega directamente** en `datos_supabase.py` en vez de hablarle a una hoja de cálculo.
- **Estrategia usada para no tocar las ~9000 líneas de UI que ya leían diccionarios con claves tipo `"Nombre del Agente"`**: funciones traductoras (`_traducir_agente_a_sheets`, `_traducir_recordatorio_a_sheets`, `_traducir_bitacora_a_sheets`, `_traducir_estado_en_vivo_a_sheets`) que convierten los diccionarios de Supabase (claves en minúscula, ej. `nombre_agente`) al mismo formato de diccionario que devolvía Sheets (claves como `AGENTS_HEADERS`/`AGENDA_HEADERS`/etc.) - así el resto del código de pantallas, diálogos y reportes no tuvo que cambiar una sola línea. Para Eventos/TME se usó una variante más simple: se extendió `_ALIAS_CAMPOS_EVENTO` (el resolve-alias que ya existía) para que reconozca también las claves en minúscula de Supabase, sin necesidad de traductor aparte.
- **Fechas**: Supabase devuelve timestamps en ISO con zona horaria (ej. `2026-09-16T02:43:50.070749+00:00`), pero bastante código (`_tiempo_transcurrido_desde`, cálculos de tiempo muteado, parseo de fecha de eventos) esperaba el formato exacto `%Y-%m-%d %H:%M:%S` que escribía Sheets. Se agregó `_fecha_supabase_a_texto_sheets()` - un recorte de texto (primeros 19 caracteres, `T`→espacio), **no una conversión real de huso horario**: tanto al escribir (`datos_supabase.py` usa `datetime.now()` sin zona) como al leer, la sesión de Postgres asume UTC por defecto, así que los dígitos van y vuelven idénticos - se preserva la misma convención de "hora local sin TZ" que ya usaba Sheets.
- **Ya no hace falta el puente `sheets_fila`** para nada nuevo: como Supabase es ahora la única fuente, `crear_recordatorio()`/`agregar_bloque_bitacora()` devuelven directamente el id real de Postgres, y ese id es el que usa el resto del código para reasignar/marcar notificado/actualizar status/editar. Las columnas `sheets_fila` (agenda, bitacora) quedan en el esquema sin usarse más - no hace falta borrarlas, no molestan.
- Se encontró y corrigió una función que **nunca había tenido doble escritura** en la fase anterior (un gap real de esa fase): "posponer recordatorio" (snooze de 1/5/10/15/30 min o 1h) escribía 4 celdas directo por `gspread`, sin pasar por ninguna de las funciones ya migradas. Se agregó `datos_supabase.posponer_recordatorio()` y se cableó.
- Se eliminaron ~1050 líneas de código muerto: toda la lógica de conexión a `gspread` (autenticación, creación de pestañas/encabezados, candado de concurrencia `_LOCK_SHEETS`), los ~15 helpers `_escribir_*_supabase_*` de doble escritura (ya redundantes: la función "de Sheets" ahora ES la escritura a Supabase), y `_col_agenda` (ya sin uso). Los imports `gspread`/`google.oauth2.service_account.Credentials` se sacaron.
- `build_exe.bat` ya no instala `gspread`/`google-auth`, y ya no empaqueta `call_reminder_auth.json`. `installer.iss` ya no copia `call_reminder_auth.json` (no hace falta) y `supabase_config.json` pasó de opcional a **obligatorio** (sin él la app no tiene con qué conectarse a ningún dato).
- Verificado: `python3 -c "import ast; ast.parse(...)"` (sintaxis), `pyflakes` (sin nombres indefinidos nuevos ni referencias rotas), e importar el módulo completo sin error en este entorno. **No probado todavía en una PC real con la app corriendo de punta a punta** - eso es lo que falta antes de considerar esto listo para más uso.

**Lo que queda pendiente/obsoleto tras este corte** (no arreglado en este mismo cambio, a propósito - señalado para decidir después):
- `backfill_campanas.py`, `backfill_agentes.py`, `backfill_agenda.py`, `backfill_bitacora.py`, `backfill_eventos.py`: ya cumplieron su función (los datos de Sheets ya están en Supabase). Ahora que `conectar_hoja_*()` ya no toca Sheets, **estos scripts quedarían rotos si se volvieran a correr** (leerían de Supabase para volver a escribir en Supabase). No se tocaron en este cambio - considerarlos obsoletos, no volver a correrlos.
- `diagnostico_bitacora.py` (el script viejo de diagnóstico de Sheets): quedó obsoleto, ya no aplica.
- **RLS sigue desactivado** - la decisión y el razonamiento (sección 9 más abajo) no cambian por este corte: seguiría dando una falsa sensación de seguridad sin sesión real de Supabase Auth. Con el corte completo, la clave `anon` es ahora la ÚNICA puerta de entrada a los datos (ya no hay una hoja de Sheets con sus propios permisos de por medio) - vale la pena revisar esta decisión con más cuidado antes de repartir esta build a más agentes.
- No se tocaron por lo pronto cadenas de texto de UI que dicen literalmente "Google Sheets" (mensajes de error de conexión tipo "No se pudo conectar con la hoja de agentes") - se corrigieron las más visibles (pantalla de login, log de conexión inicial), pero pueden quedar algunas sueltas más adentro de paneles de administración. Cosmético, no funcional.
- Las columnas puente `sheets_fila` (agenda, bitácora) y las columnas de Sheets ya no usadas por ningún backfill quedaron en el esquema de Supabase sin limpiar - no molestan, se pueden borrar más adelante si se quiere prolijidad.

**Próximo paso real**: probar la app de punta a punta en una PC real (recompilar con `build_exe.bat`/`installer.iss`, instalar, y probar login, agenda, bitácora, agentes, campañas, config remota y TME) antes de dar esto por terminado - ninguna parte de este corte se pudo probar en vivo desde este entorno de desarrollo (sin acceso de red a Supabase).

## Estado actual (arrancado el 2026-09-15)

- ✅ Proyecto Supabase creado (`mdy-call-reminder`, org `epgydtquzqzxupazojit`, región `sa-east-1`, plan gratuito $0/mes, ref `jknxeakeayjgatfqbwmm`).
- ✅ Esquema inicial aplicado: las 8 tablas de la sección 3 (migraciones `esquema_inicial` y `activar_realtime`), verificadas con `list_tables`.
- ✅ Realtime activado en `estado_en_vivo`, `config_remota`, `agenda`.
- ⚠️ **RLS (Row Level Security) se mantiene desactivado — decisión ya tomada, no pendiente** (ver sección 9 para el detalle): el linter de seguridad de Supabase lo marca como hallazgo `ERROR` en las 8 tablas, pero activar RLS de verdad requeriría que cada agente tenga una sesión real de Supabase Auth — cosa que hoy no existe, la app usa su propio login (usuario/contraseña contra `agentes`) y todas las instalaciones comparten la misma clave `anon`. Sin esa identidad de sesión, una política de RLS no puede distinguir "este pedido es del agente X" de "alguien con la clave `anon` dice ser el agente X" — activarla ahora daría una falsa sensación de seguridad, no una real. Se acepta el mismo nivel de confianza que ya tiene `call_reminder_auth.json` hoy (una sola credencial de confianza total); control de acceso real por agente queda como proyecto aparte (adoptar Supabase Auth), no bloqueante para esta migración de datos.
- ✅ **Probado de punta a punta desde una PC real** (`diagnostico_supabase.py`, 5 corridas): **los 7 dominios del plan funcionan** — Campañas, Agentes, Config remota, Estado en vivo, Agenda/Agenda_seguimiento, Bitácora y **Eventos/TME** (conectar, leer, escribir, releer, latido, reasignar, marcar notificado, actualizar status, seguimiento, bitácora, registrar/listar eventos y status disponibles), incluyendo el chequeo de regresión del filtro de campaña como lista.
- ✅ Dominios migrados en código y confirmados (`datos_supabase.py`): **Campañas**, **Agentes**, **Config remota**, **Estado en vivo**, **Agenda + Agenda_seguimiento**, **Bitácora**, **Eventos/TME** — plan de migración de datos 100% cubierto en código y probado.
- ✅ **Campañas: doble escritura confirmada en producción real.** `mdy_call_reminder.py` ya importa `datos_supabase` (opcional - si falta el archivo o `supabase_config.json`, sigue funcionando 100% contra Sheets, sin cambios) y `_nueva_campana()` hace doble escritura al crear una campaña. Se creó una campaña real desde la app ("PRUEBA2") y se verificó directo en Supabase que llegó bien. Se corrió `backfill_campanas.py` y las campañas que ya existían en Sheets (`CLARO PREMIUM`, `FULL CLARO`, `PRUEBA`) también quedaron copiadas. `installer.iss` ahora copia `supabase_config.json` junto al `.exe` (antes faltaba esa línea, por eso la primera prueba en una instalación real no escribía nada - quedó corregido). Las LECTURAS de campañas siguen desde Sheets todavía a propósito, pendiente la ventana de verificación antes de cortarlas (paso 5 de la sección 4).
- ✅ **Agentes: doble escritura confirmada en producción real** (alta, edición y baja, los 3 probados). `App._escribir_agente_supabase_crear/_actualizar/_eliminar()`, llamadas desde los 5 puntos donde `mdy_call_reminder.py` escribe agentes: alta desde el panel de administración, alta desde "Alta de personal" (Supervisor), edición/restablecer clave, baja, y el cambio de contraseña obligatorio en el primer login. Se corrió `backfill_agentes.py` (copia el hash de contraseña TAL CUAL, sin re-hashear) y se verificó en Supabase: los agentes reales de Sheets llegaron con sus fechas de alta originales, y un agente de prueba creado/editado/dado de baja en vivo quedó reflejado correctamente (la baja como `activo=false`, no como fila borrada). El LOGIN y las listas de agentes siguen leyendo de Sheets todavía a propósito - es el dominio más sensible de los 7, se corta al final.
- ✅ **Config remota: doble escritura confirmada en producción real.** `App._escribir_config_remota_supabase_enviar/_marcar_aplicada()`, cableadas en el envío masivo de config (Master) y en el sondeo de 25s del agente que la aplica. Dominio efímero, no necesitó backfill. Verificado en Supabase: una config real enviada a un agente quedó registrada y pasó de `aplicado=false` a `aplicado=true` cuando el agente la recibió.
- 🚧 **Estado en vivo: latido confirmado, falta probar mute/unmute.** `App._escribir_estado_en_vivo_supabase()`, cableada en los 2 puntos donde `mdy_call_reminder.py` escribe estado en vivo: el latido cada 20s (`_latido_estado_en_vivo`, `solo_latido=True`) y el reporte de mute/unmute en cada transición (`_reportar_estado_mute_en_vivo`). Sin backfill (dominio de estado actual, no historial). Verificado en Supabase: `ultimo_latido` se actualiza en tiempo real cada 20s con una sesión de agente real abierta. Falta probar la transición de mute/unmute (bloqueado por falta de diadema en la PC de prueba, no es un problema de código).
- 🐛 **Bug encontrado y corregido, sin relación con Supabase**: la alerta de "tiempo en espera" se autocancelaba con su propio beep (`winsound.Beep()` se reproduce por el mismo dispositivo de salida que la app escucha en loopback para detectar al cliente, y se autodetectaba como "el cliente volvió a hablar"). Corregido y ya en `master` ([PR #53](https://github.com/BDMDY/mdy-call-reminder/pull/53)), portado de forma aislada sin nada de esta rama de Supabase.
- ✅ **Agenda + Agenda_seguimiento: doble escritura confirmada en producción real** (crear, marcar notificado, actualizar status/tipificación, y agregar seguimiento, los 4 verificados directo en Supabase). Es el dominio con más puntos de escritura (5) y el único (junto con Bitácora) donde Sheets y Supabase identifican una fila distinto: Sheets usa el número de fila, Supabase usa un `id` real. Se resolvió con una columna puente `sheets_fila` (migración `agenda_puente_sheets_fila`) — `crear_recordatorio()` la guarda al crear (resuelta releyendo la agenda del usuario justo después de escribir en Sheets, sin tocar esa función ya probada en producción), y `buscar_id_agenda_por_sheets_fila()` la resuelve después para reasignar/marcar notificado/actualizar status/agregar seguimiento. Se corrió `backfill_agenda.py` (copia "Contacto" TAL CUAL - ya viene cifrado de Sheets, no hay que volver a cifrarlo). La reasignación se cableó igual que las demás pero no se pudo confirmar de forma concluyente en la prueba (la fila probada quedó con el mismo agente) - mismo mecanismo ya probado en status/seguimiento, bajo riesgo de que falle distinto.
- 🐛 **Bug encontrado y corregido al correr `backfill_agenda.py`/`backfill_bitacora.py` por primera vez**: la migración original creó un **índice único parcial** (`create unique index ... where sheets_fila is not null`) en vez de una restricción única real - Postgres no puede resolver `ON CONFLICT (sheets_fila)` (lo que usa el upsert de los backfills) contra un índice parcial sin repetir la misma condición `WHERE` en el propio `INSERT`, cosa que el cliente de Supabase no hace. Error visto: `there is no unique or exclusion constraint matching the ON CONFLICT specification` (código Postgres `42P10`). Corregido (migración `fix_puente_sheets_fila_constraint`): se reemplazó el índice parcial por una restricción `unique` completa en ambas tablas - en Postgres una columna `unique` nullable sigue permitiendo múltiples `NULL` (nunca chocan entre sí), así que el comportamiento para filas sin `sheets_fila` no cambia.
- ✅ **Bitácora: doble escritura confirmada en producción real** (crear y editar, los 2 verificados). Mismo problema y misma solución que Agenda: columna puente `sheets_fila` (migración `bitacora_puente_sheets_fila`) para que `actualizar_registro_bitacora()` pueda encontrar el registro correcto. Se corrió `backfill_bitacora.py`.
- ✅ **Eventos/TME: doble escritura confirmada en producción real** (INICIO_SESION y ESPERA verificados con conteos antes/después en Supabase; MUTEO cableado igual que los otros 2 pero todavía sin confirmar - falta la diadema). El más simple de cablear: es "append-only puro" (ninguna fila se edita después de creada), así que no necesitó ningún puente. `App._escribir_evento_supabase()`, llamada desde `_registrar_evento()`. Se corrió `backfill_eventos.py`: **983 eventos históricos copiados** (975 ESPERA + 4 INICIO_SESION + 4 MUTEO) - no es idempotente (a diferencia de los demás backfills, no hay una clave natural para hacer upsert), pensado para una sola corrida.
- ✅ **Con esto, los 7 dominios del plan de migración de datos tienen doble escritura confirmada en producción real** (con la única excepción puntual del mute/unmute de Estado en vivo y Eventos, pendientes solo por falta de una diadema en la PC de prueba - no por ningún problema de código).
- 🐛 **Bug encontrado y corregido al implementar Eventos/TME**: `listar_agentes` y `listar_estado_en_vivo` solo soportaban un `campana` como string único, pero la app real también pasa listas/tuplas (roles con varias campañas asignadas, ej. Ejecutivo/Supervisor). Se agregó `_filtro_campanas_normalizado()` (portado del mismo helper de Sheets) y se corrigieron ambas funciones. El script de diagnóstico incluye un chequeo de regresión específico para este caso, confirmado en la última corrida.
- ⚠️ **Corrección a este mismo documento**: la sección "Puntos a preservar" (más abajo) decía que Bitácora usaba el mismo cifrado Fernet que "Contacto" en Agenda — **no es así**, se verificó directo en `agregar_bloque_bitacora()` y ningún campo de Bitácora se cifra hoy (se guardan en texto plano en Sheets). La migración replica ese comportamiento tal cual; agregar cifrado ahí sería una mejora nueva a decidir aparte, no algo que debía asumirse sin verificar.
- 📌 **Cambio al orden de la sección 4**: Agentes se adelantó a segundo lugar (antes de Config remota). Motivo descubierto al probar: `agenda`, `estado_en_vivo`, `config_remota`, `bitacora` y `eventos` tienen clave foránea a `agentes(usuario)` — sin al menos un agente cargado, insertar en cualquiera de esas tablas falla por integridad referencial. Agentes queda como prerequisito real de casi todo lo demás.
- ✅ **`eliminar_agente` resuelto: borrado lógico.** Se agregó `agentes.activo` (default `true`, migración `agentes_borrado_logico`). `eliminar_agente()` pone `activo=false` en vez de borrar la fila (evita el choque con la clave foránea cuando el agente ya tiene historial en agenda/bitácora/eventos); `listar_agentes()`/`buscar_agente()` solo devuelven agentes activos por defecto (un agente desactivado no aparece ni puede loguearse), con `incluir_inactivos=True` disponible para uso administrativo futuro. Probado en `diagnostico_supabase.py`.
- Credenciales del proyecto (URL + clave `anon`) entregadas en el chat de esta sesión — guardarlas en `supabase_config.json` junto a `mdy_call_reminder.py` (mismo patrón que `call_reminder_auth.json`, ya cubierto por `.gitignore`).

## 1. Por qué migramos

Hoy la app usa Google Sheets como base de datos "en vivo": cada agente sondea Sheets cada 15-25 segundos (latido de estado, config remota, agenda). Como **todas las instalaciones comparten una sola cuenta de servicio** (`call_reminder_auth.json`), para Google todos los agentes son "un solo usuario" — las cuotas de la API de Sheets (~60 lecturas/min y ~60 escrituras/min por usuario) se agotan con relativamente pocos agentes conectados en simultáneo, y un crecimiento a ~300 agentes concurrentes lo haría inevitablemente, sin importar cuánto se optimice el código actual.

Supabase (Postgres real + tiempo real vía websockets, nivel gratuito) saca ese techo de raíz: no hay cuota por minuto compartida entre todos los agentes, y el sondeo constante se reemplaza por suscripciones en tiempo real (el cliente recibe el cambio cuando ocurre, en vez de preguntar cada 20 segundos "¿cambió algo?").

## 2. Inventario actual (lo que hay que migrar)

3 libros de Google Sheets, 8 "tablas" (pestañas), ~25 funciones de acceso a datos:

| Libro (Spreadsheet ID) | Pestaña | Función de conexión | Funciones CRUD |
|---|---|---|---|
| `SPREADSHEET_ID` | (hoja principal, TME/eventos) | `conectar_sheets()` | `listar_eventos`, `listar_status_disponibles`, `App._registrar_evento` (método) |
| `AGENTS_SPREADSHEET_ID` | Agentes (default) | `conectar_hoja_agentes()` | `listar_agentes`, `buscar_agente`, `crear_agente`, `actualizar_agente`, `eliminar_agente` |
| `AGENTS_SPREADSHEET_ID` | Campanas | `conectar_hoja_campanas()` | `listar_campanas`, `crear_campana` |
| `AGENTS_SPREADSHEET_ID` | AGENDA | `conectar_hoja_agenda()` | `crear_recordatorio`, `listar_recordatorios_usuario`, `listar_recordatorios_todos`, `reasignar_recordatorio`, `marcar_recordatorio_notificado`, `actualizar_status_agenda`, `_col_agenda` (helper, no aplica en DB real) |
| `AGENTS_SPREADSHEET_ID` | AGENDA_SEGUIMIENTO | `conectar_hoja_seguimiento()` | `agregar_seguimiento`, `listar_seguimientos` |
| `AGENTS_SPREADSHEET_ID` | ESTADO_EN_VIVO | `conectar_hoja_estado_en_vivo()` | `actualizar_estado_en_vivo`, `listar_estado_en_vivo` |
| `AGENTS_SPREADSHEET_ID` | CONFIG_REMOTA | `conectar_hoja_config_remota()` | `obtener_config_remota_pendiente`, `marcar_config_remota_aplicada` |
| `BITACORA_SPREADSHEET_ID` | Bitacora | `conectar_hoja_bitacora()` | `agregar_bloque_bitacora`, `listar_bitacora_usuario`, `listar_bitacora_todos`, `actualizar_registro_bitacora` |

Puntos a preservar con cuidado (no son solo "copiar columnas"):
- **Contraseñas**: ya se guardan hasheadas (`hash_password`), no en texto plano — el esquema nuevo debe seguir igual.
- **Cifrado**: `cifrar_texto`/`descifrar_texto` (Fernet, clave en `crypto.key`) protege el campo "Contacto" de **Agenda** (un número de teléfono). ~~Corrección respecto de una versión anterior de este documento~~: Bitácora **no usa cifrado hoy** (verificado en `agregar_bloque_bitacora()`) — `sn_llamada`, `customer_id`, `motivo`, `notas` y `solucion` se guardan en texto plano en Sheets. La migración replica ese comportamiento tal cual (texto plano) — sumar cifrado ahí sería una mejora de seguridad nueva, a decidir aparte, no algo que deba colarse sin pedirse durante una migración que preserva el comportamiento actual.
- **"Fila" como identificador**: hoy varias funciones reciben un número de fila de Sheets (`fila`) como si fuera un ID. En Postgres esto se reemplaza por una clave primaria real (`id` serial o `uuid`) — es un cambio de contrato en cada función que hoy recibe `fila`.
- **Upsert por Usuario**: ESTADO_EN_VIVO y CONFIG_REMOTA no son "append-only" como Agenda/Bitácora — sobrescriben la fila de cada usuario. En Postgres esto es un `UNIQUE(usuario)` + `ON CONFLICT DO UPDATE`.
- **Auto-creación de pestañas/columnas**: hoy el código crea la pestaña y sus encabezados si no existen (`conectar_hoja_*`). En Postgres esto se vuelve un script de migración de esquema (`schema.sql` / migraciones versionadas), no código que corre en cada arranque de la app.

## 3. Diseño del esquema en Supabase (Postgres)

```sql
-- Agentes
create table agentes (
  usuario text primary key,
  nombre_agente text not null,
  campana text,
  contrasena_hash text not null,
  fecha_alta timestamptz not null default now(),
  debe_cambiar_clave boolean not null default true,
  rol text not null default 'Agente',
  campanas_asignadas text[],  -- reemplaza el string separado por comas de hoy
  activo boolean not null default true  -- borrado logico (migracion agentes_borrado_logico), ver seccion 9
);

-- Campañas
create table campanas (
  nombre text primary key
);

-- Agenda (recordatorios)
create table agenda (
  id bigint generated always as identity primary key,
  usuario text not null references agentes(usuario),
  nombre_agente text,
  tipo_seguimiento text,
  fecha_hora_evento timestamptz,
  notas_evento text,
  anticipacion_minutos integer default 0,
  fecha_creacion timestamptz not null default now(),
  notificado boolean not null default false,
  status text not null default 'Pendiente',
  enlace_evidencia text,
  titulo text,
  customer_id text,          -- cifrado a nivel app, igual que hoy
  contacto text,              -- cifrado a nivel app
  asunto text,
  nro_sot text,
  motivo text,
  detalle text,
  prioridad text,
  asignado_por text
);

-- Seguimiento de agenda (append-only)
create table agenda_seguimiento (
  id bigint generated always as identity primary key,
  fila_agenda bigint not null references agenda(id),
  usuario text,
  nombre_agente text,
  fecha_hora timestamptz not null default now(),
  comentario text
);

-- Estado en vivo (upsert por usuario)
create table estado_en_vivo (
  usuario text primary key references agentes(usuario),
  nombre_agente text,
  campana text,
  en_mute boolean not null default false,
  ultima_actualizacion timestamptz,
  ultimo_latido timestamptz not null default now()
);

-- Config remota (upsert por usuario)
create table config_remota (
  usuario text primary key references agentes(usuario),
  config_json jsonb not null,
  aplicado boolean not null default false,
  fecha timestamptz not null default now()
);

-- Bitacora
create table bitacora (
  id bigint generated always as identity primary key,
  fecha_guardado timestamptz not null default now(),
  fecha_modificacion timestamptz,
  usuario text not null references agentes(usuario),
  nombre_agente text,
  sn_llamada text,            -- cifrado a nivel app, igual que hoy
  motivo text,
  notas text,
  solucion text,
  customer_id text            -- cifrado a nivel app
);

-- Eventos / TME
create table eventos (
  id bigint generated always as identity primary key,
  usuario text not null references agentes(usuario),
  nombre_agente text,
  campana text,
  fecha_hora timestamptz not null default now(),
  status text,
  tiempo_espera numeric,
  estado text,
  sustento_evidencia text
);
```

Realtime: activar en `estado_en_vivo`, `config_remota` y `agenda` (son las que hoy se sondean con más frecuencia y las que más se benefician de reemplazar el polling).

RLS (Row Level Security): **se mantiene desactivado, no solo en la fase inicial** — igual de "confianza total" que el modelo actual de una sola cuenta de servicio de Google. No es solo una cuestión de no bloquear la migración: como la app no usa sesiones de Supabase Auth (login propio contra `agentes`, una sola clave `anon` compartida por todas las instalaciones), Postgres no tiene con qué identificar "qué agente pide esto" — una política de RLS basada en algo que manda el propio cliente no restringe nada real. Control de acceso por agente/campaña recién sería posible adoptando Supabase Auth (sesión real por agente), lo cual es un proyecto aparte, no un ajuste de políticas. Ver sección 9 para el detalle completo.

## 4. Estrategia de migración: por capas, con red de seguridad

**No** se reescribe todo de una vez. Se migra dominio por dominio, de menor a mayor riesgo, con esta secuencia por cada uno:

1. Crear las funciones equivalentes en un módulo nuevo (`datos_supabase.py`) con la **misma firma** que las funciones actuales de Sheets (`listar_agentes(...)`, `crear_agente(...)`, etc.) — así el resto de la app (los otros ~8000 renglones que llaman a estas funciones) no se toca.
2. Escribir un script de backfill que copie los datos existentes de esa pestaña de Sheets a su tabla de Supabase, una sola vez.
3. **Doble escritura** durante una ventana de transición: cada operación de guardado escribe en Sheets Y en Supabase (falla silenciosa de un lado no bloquea al otro, pero se loguea) — permite volver atrás sin perder datos si algo sale mal.
4. Cambiar las LECTURAS de ese dominio a Supabase (las escrituras siguen yendo a los 2 lados).
5. Verificar en producción real durante unos días (comparando conteos/spot-checks entre Sheets y Supabase).
6. Cortar la escritura a Sheets para ese dominio. Repetir con el siguiente.

Orden real (actualizado tras empezar a probar - ver "Estado actual" arriba):
1. **Campañas** — solo lectura, bajo volumen, ideal para probar el cableado end-to-end sin arriesgar nada crítico. ✅ código listo y probado.
2. **Agentes** — se adelantó: casi todas las demás tablas tienen clave foránea a `agentes(usuario)`, así que sin agentes cargados no se puede probar nada más. Dato de autenticación, más crítico: probar a fondo el login con hash de contraseña antes de cortar Sheets. ✅ código listo y probado (falta decidir el comportamiento de `eliminar_agente` con historial, ver arriba).
3. **Config remota** — aislado, ya es efímero por diseño. ✅ código listo y probado.
4. **Estado en vivo** — buen candidato para probar Realtime reemplazando el sondeo de 7s/20s. ✅ código listo y probado.
5. **Agenda + Agenda_seguimiento** — el cambio de "fila" a "id" real toca más código (reasignar, marcar notificado, etc.). ✅ código listo y probado.
6. **Bitácora** — sin cifrado real hoy (ver corrección arriba), texto plano igual que Sheets. ✅ código listo y probado.
7. **Eventos/TME** — estructuralmente el más simple, pero típicamente el de más volumen histórico acumulado a migrar. ✅ código listo y probado (último dominio del plan — con esto los 7 quedan confirmados de punta a punta).

## 5. Reemplazo de sondeo por tiempo real (después de migrar cada dominio)

Una vez que un dominio esté 100% en Supabase, reemplazar su función de sondeo periódico por una suscripción:

| Función actual (polling) | Frecuencia hoy | Reemplazo |
|---|---|---|
| `_latido_estado_en_vivo` | cada 20s | mantener el latido (es "sigo vivo", no hay evento que escuchar) pero bajar la frecuencia a 1-2 min — el latido es para detectar sesiones fantasma, no necesita segundo a segundo |
| `_verificar_config_remota` | cada 25s | suscripción realtime a `config_remota` filtrada por `usuario` |
| `_verificar_mute_supervisor` | cada 7s (supervisor) | suscripción realtime a `estado_en_vivo` filtrada por `campana` |
| `_ciclo_refresco_agenda` | cada 15 min | suscripción realtime a `agenda` filtrada por `usuario`, más un refresco de respaldo cada 15 min por las dudas |

## 6. Testing

Reusar el patrón de test ya establecido en este proyecto (`App.__new__(App)` + Xvfb headless) pero:
- Nuevo módulo de tests para `datos_supabase.py` (mockeando el cliente de Supabase igual que hoy se mockea `gspread`).
- Script de "diff" que compare, durante la fase de doble escritura, que Sheets y Supabase tengan los mismos datos para un dominio dado (detecta silenciosamente si algo se está perdiendo antes de cortar Sheets).

## 7. Trabajo de infraestructura (fuera del código Python)

- [x] Crear proyecto Supabase (nivel gratuito).
- [x] Crear las 8 tablas (script SQL de la sección 3).
- [x] Activar Realtime en `estado_en_vivo`, `config_remota`, `agenda`.
- [x] Generar credenciales (`SUPABASE_URL`, `SUPABASE_KEY`) y empaquetarlas igual que `call_reminder_auth.json` hoy (archivo junto al `.exe`, no en el código fuente).
- [x] Agregar `supabase-py` a los requisitos (`pip install supabase`) y a `build_exe.bat`. `installer.iss` todavía no copia `supabase_config.json` junto al `.exe` (queda para cuando se reparta esa clave a más PCs, ver sección "Estado actual").

## 8. Qué NO cambia (para tranquilidad)

- La lógica de negocio (permisos por rol, semáforo, cumplimiento, detección de silencio/mute, etc.) no se toca — solo la capa de acceso a datos.
- La UI no cambia en absoluto.
- El cifrado de datos sensibles (Fernet) se mantiene igual, ahora sobre columnas de Postgres en vez de celdas de Sheets.
- Mientras dure la migración por fases, la rama `migracion-supabase` no se mergea a `master` hasta que un dominio esté verificado en producción — así la rama de Sheets sigue siendo la que corre en las PCs de los agentes hasta el corte final.

## 9. Próximo paso concreto

Las dos decisiones que estaban pendientes ya se resolvieron:

1. **`eliminar_agente` con historial → resuelto, borrado lógico.** Se agregó la columna `agentes.activo` (default `true`, migración `agentes_borrado_logico`). `eliminar_agente()` ahora pone `activo=false` en vez de borrar la fila (evita el choque con la clave foránea cuando el agente ya tiene historial en agenda/bitácora/eventos), y `listar_agentes()`/`buscar_agente()` solo devuelven agentes activos por defecto (mismo efecto visible que un borrado real, incluido el login: un agente desactivado no puede entrar). Ambas funciones aceptan `incluir_inactivos=True` para uso administrativo futuro (ej. una pantalla de reactivación). Probado en `diagnostico_supabase.py` (paso 13).

2. **RLS → corrección importante, se revisó la recomendación anterior.** Al diseñar las políticas concretas apareció un problema de fondo: la app **no usa sesiones de Supabase Auth** — el login es el mecanismo propio de siempre (usuario/contraseña contra la tabla `agentes`, hasheado con SHA-256), y todas las instalaciones comparten la misma clave `anon`. Sin una sesión de Auth real, Postgres no tiene ninguna identidad de "qué agente está pidiendo esto" contra la cual escribir una política — cualquier política de RLS que dependiera de un valor que el propio cliente manda (ej. un filtro `usuario=X` en la consulta) no restringe nada de verdad, porque quien tenga la clave `anon` puede simplemente pedir con `usuario=Y`. Es decir: **activar RLS ahora, sin Auth real detrás, daría una falsa sensación de seguridad sin bloquear nada que hoy no esté ya bloqueado** (o, si se configura mal, rompería la app sin ganar nada a cambio). Conclusión: **RLS se mantiene desactivado para esta fase**, documentado y aceptado como el mismo nivel de confianza que ya tiene `call_reminder_auth.json` hoy (una sola credencial de confianza total). Si más adelante se quiere control de acceso real por agente, el camino correcto es adoptar Supabase Auth (una sesión/JWT real por agente) — eso sí es un proyecto aparte, no algo que se resuelve con unas líneas de SQL, y no es necesario para completar esta migración de datos.

### Corte de Campañas (dominio 1 de 7) - doble escritura confirmada en producción

Siguiendo la sección 4 (paso 3 en adelante: doble escritura → backfill → cortar lecturas → verificar en producción → cortar escritura a Sheets):

- Import opcional de `datos_supabase` (`DATOS_SUPABASE_DISPONIBLE`) - si el archivo falta o no hay `supabase_config.json`, la app sigue funcionando 100% contra Sheets, sin ningún cambio de comportamiento.
- `App._cliente_supabase()`: conecta una sola vez (cacheado en la instancia), devuelve `None` si algo falta, y deja rastro en el log (`mdy_sheets_log.txt`) en los 3 casos posibles (no se pudo importar, no se pudo conectar, o conectó bien) - se agregó este logging después de una prueba real donde no había forma de saber si la doble escritura ni se había intentado.
- `App._escribir_campana_supabase(nombre)`: la llama `_nueva_campana()` después de crear la campaña en Sheets (que sigue siendo la que manda) - escribe también en Supabase, best-effort, si falla solo lo deja en el log, nunca le muestra un error al usuario ni bloquea la creación en Sheets.
- Las LECTURAS de campañas siguen leyendo de Sheets a propósito todavía.
- `backfill_campanas.py`: ya se corrió en la PC de prueba real. Confirmado en Supabase: `CLARO PREMIUM`, `FULL CLARO`, `PRUEBA` (backfill) + `PRUEBA2` (creada en vivo con la doble escritura ya activa).
- `build_exe.bat` instala `supabase` como dependencia del build.
- `installer.iss` copia `supabase_config.json` junto al `.exe` (opcional - `skipifsourcedoesntexist` - si no está presente al compilar, el instalador sigue funcionando igual). **Bug encontrado y corregido**: esta línea faltaba, así que la primera instalación de prueba armada con el instalador no tenía `supabase_config.json` y la doble escritura no se intentaba - no era un bug de lógica, sino que el archivo nunca llegaba a la carpeta de la app.

**Falta para cerrar Campañas del todo:** dejar la doble escritura corriendo un tiempo de verificación (paso 5 de la sección 4), y recién ahí cortar las 2 lecturas (`listar_campanas`) a Supabase con fallback a Sheets, y más adelante cortar también la escritura a Sheets.

### Corte de Agentes (dominio 2 de 7) - doble escritura confirmada en producción

Mismo patrón que Campañas, con más puntos de escritura por ser un dominio más grande:

- `App._escribir_agente_supabase_crear/_actualizar/_eliminar()`: cableadas en los 5 lugares donde `mdy_call_reminder.py` escribe agentes hoy - alta desde "Gestión de agentes" (panel admin), alta desde "Alta de personal" (Supervisor), edición/restablecer clave desde el panel admin, baja de un agente, y el cambio de contraseña obligatorio en el primer login de un agente nuevo.
- `_escribir_agente_supabase_eliminar` usa el borrado lógico de Supabase (`activo=false`) - a propósito NO replica el borrado incondicional de Sheets, ver la decisión ya documentada arriba. Confirmado en una prueba real: un agente de prueba dado de baja quedó con `activo=false`, no borrado.
- El LOGIN (`buscar_agente` en `iniciar_sesion()`) y las listas de agentes siguen leyendo de Sheets - ni el login ni los permisos de un agente dependen de Supabase todavía, cero riesgo ahí.
- `backfill_agentes.py`: corrido en la PC de prueba real. Verificado en Supabase: los 5 agentes reales de Sheets llegaron con sus fechas de alta originales, contraseñas como hash (nunca en texto plano en la salida del script).
- Alta, edición (restablecer clave) y baja probadas en la app real, las 3 confirmadas.

**Falta para cerrar Agentes del todo:** dejar corriendo un tiempo de verificación, y recién ahí evaluar cortar las lecturas de Agentes (login incluido) a Supabase - este es el dominio más sensible de los 7, conviene ser especialmente conservador antes de tocar el login real de los agentes.

### Corte de Config remota (dominio 3 de 7) - doble escritura confirmada en producción

Dominio aislado y ya efímero por diseño (cada fila es una config pendiente de un solo uso). 2 puntos de escritura:

- `App._escribir_config_remota_supabase_enviar(usuario, config_parcial)`: llamada desde el envío masivo de configuración (Master → agentes conectados), justo después de que `enviar_config_remota()` confirma la escritura en Sheets.
- `App._escribir_config_remota_supabase_marcar_aplicada(usuario)`: llamada desde el lado del agente (`_verificar_config_remota`, el sondeo de 25s), justo después de marcar aplicada la config en Sheets - asume que la fila ya existe en Supabase por la doble escritura de arriba (si no existe, `datos_supabase.marcar_config_remota_aplicada` simplemente no encuentra nada que actualizar, sin error).
- La LECTURA del lado del agente (`obtener_config_remota_pendiente`) sigue siendo de Sheets - no hace falta backfill acá porque el dominio es efímero (no hay "historial" que copiar, solo configs pendientes de aplicar en el momento).

Probado en producción real: se envió una configuración real a un agente conectado (`E3072236`) desde el panel Master, y se verificó en Supabase que la fila pasó de `aplicado=false` a `aplicado=true` cuando el agente la recibió.

### Corte de Estado en vivo (dominio 4 de 7) - latido confirmado, mute/unmute pendiente (falta diadema)

Único punto de escritura real, usado desde 2 lugares con la misma firma que Sheets:

- `App._escribir_estado_en_vivo_supabase(usuario, nombre_agente, campana, en_mute, solo_latido=False)`.
- Llamada 1: `_latido_estado_en_vivo` (cada 20s mientras dure la sesión de un agente, `solo_latido=True` - solo refresca `ultimo_latido`). Es la escritura más frecuente de las 4 dobles-escrituras cableadas hasta ahora - si Supabase falla, puede repetir el mismo error en el log cada 20s por agente conectado, mismo comportamiento que ya tiene hoy el sondeo de Sheets cuando falla.
- Llamada 2: `_reportar_estado_mute_en_vivo` (solo en transiciones mute/unmute, no en cada tick - upsert completo, no solo latido).
- Sin backfill: es estado actual ("¿está conectado ahora, en mute ahora?"), no tiene sentido copiar un valor viejo de Sheets.

Probado en producción real: el latido (`ultimo_latido`) se confirmó actualizándose cada 20s con una sesión de agente real. **Falta probar la transición de mute/unmute** (bloqueado por falta de diadema en la PC de prueba en el momento, no un problema de código) - mutear y desmutear el micrófono una vez y confirmar en Supabase que `en_mute` refleja el último estado real.

### Corte de Agenda + Agenda_seguimiento (dominio 5 de 7) - doble escritura confirmada en producción

El dominio más grande (5 puntos de escritura) y el que más cambia de contrato: Sheets identifica una fila por su número de fila físico, Supabase por un `id` real generado al insertar - no hay forma de que la app, al reasignar/marcar notificado/actualizar status/agregar seguimiento de un recordatorio ya existente (identificado en Sheets por su número de fila), sepa a qué fila de Supabase corresponde sin guardar esa relación en algún lado.

**Solución - puente `sheets_fila`:** se agregó una columna `sheets_fila` (bigint, con restricción `unique`) a la tabla `agenda` en Supabase (migración `agenda_puente_sheets_fila`, corregida por `fix_puente_sheets_fila_constraint` - ver nota en "Estado actual" sobre el error `42P10` de la primera versión con índice parcial). Al crear un recordatorio, `datos_supabase.crear_recordatorio()` ahora acepta un `sheets_fila` opcional y lo guarda; `datos_supabase.buscar_id_agenda_por_sheets_fila()` lo resuelve después. Para conseguir el número de fila de Sheets en el momento de la creación (la función de Sheets `crear_recordatorio()` no lo devuelve, y no valía la pena tocar esa función ya probada en producción solo por esto), `App._escribir_recordatorio_supabase_crear()` vuelve a leer la agenda del usuario justo después de escribir en Sheets y toma la fila con el `_fila` más alto (la recién agregada, ya que Sheets siempre agrega al final).

Los 5 puntos cableados:
- `App._escribir_recordatorio_supabase_crear(...)` - al guardar un recordatorio nuevo (agente o supervisor).
- `App._escribir_recordatorio_supabase_reasignar(fila_sheets, ...)` - reasignación desde el panel de supervisor.
- `App._escribir_recordatorio_supabase_notificado(fila_sheets)` - se llama desde 2 lugares: la alarma automática de agenda y la confirmación de atención con tipificación.
- `App._escribir_recordatorio_supabase_status(fila_sheets, status, enlace_evidencia)` - confirmación de atención (con tipificación) y "marcar como atendido" desde supervisor.
- `App._escribir_seguimiento_supabase_agregar(fila_sheets, ...)` - comentario de seguimiento sobre un recordatorio.

Todas resuelven primero el id real vía el puente; si no lo encuentran (ej. el recordatorio se creó antes de esta migración), la operación se salta en silencio sin loguear error - es esperable para datos viejos, no una falla.

Se agregó `backfill_agenda.py`: copia recordatorios y sus seguimientos, con un cuidado importante - el campo "Contacto" en Sheets **ya está cifrado**, así que se copia tal cual (no pasa por `crear_recordatorio()`, que volvería a cifrar un valor ya cifrado). Es idempotente (upsert por `sheets_fila`); los seguimientos se borran y se vuelven a insertar en cada corrida.

Probado con `diagnostico_supabase.py` (incluye un paso dedicado para el puente `sheets_fila`), **pendiente de probar en la app real**: crear un recordatorio, reasignarlo, marcarlo notificado, cambiarle el status, y agregarle un seguimiento - confirmando cada paso en Supabase.

### Corte de Bitácora (dominio 6 de 7) - doble escritura cableada, pendiente de probar

Mismo problema y misma solución que Agenda (`actualizar_registro_bitacora()` también identifica el registro por número de fila de Sheets): columna puente `sheets_fila` en la tabla `bitacora` (migración `bitacora_puente_sheets_fila`), `datos_supabase.buscar_id_bitacora_por_sheets_fila()` para resolverla.

- `App._escribir_bitacora_supabase_crear(...)` - al guardar un bloque de bitácora nuevo (vuelve a leer la bitácora del usuario para encontrar la fila recién creada, igual que Agenda).
- `App._escribir_bitacora_supabase_actualizar(fila_sheets, ...)` - al editar un registro existente.

Se agregó `backfill_bitacora.py` (idempotente, upsert por `sheets_fila`; sin cifrado, ver corrección ya documentada arriba sobre Bitácora).

Probado con `diagnostico_supabase.py` (incluye un paso dedicado para el puente), **pendiente de probar en la app real**: guardar un registro de bitácora y después editarlo, confirmando ambos pasos en Supabase.

### Corte de Eventos/TME (dominio 7 de 7, el último) - doble escritura cableada, pendiente de probar

El más simple de los 5-7: es "append-only puro" (una vez creado, un evento nunca se edita - `_ultima_fila_espera` se guarda pero no se lee en ningún lado, igual que en Sheets), así que no necesitó ningún puente `sheets_fila`.

- `App._escribir_evento_supabase(usuario, nombre_agente, campana, tipo_evento, duracion_seg)` - llamada desde `_registrar_evento()`, usado en inicio de sesión, fin de espera (silencio) y muteo.

Se agregó `backfill_eventos.py` - a diferencia de los demás backfills, **no es idempotente** (no hay una clave natural para hacer upsert en una tabla puramente de eventos históricos); pensado para correr una sola vez, e insertado en bloques de 500 filas ya que suele ser el dominio con más volumen histórico acumulado.

Probado con `diagnostico_supabase.py`, **pendiente de probar en la app real**: iniciar sesión, dejar pasar un silencio, y mutear/desmutear, confirmando en Supabase que los 3 tipos de evento (`INICIO_SESION`, `ESPERA`, `MUTEO`) llegan bien.

### Resumen: qué falta para terminar la fase de doble escritura

Falta, para cada uno de los 3 últimos (Agenda/Agenda_seguimiento, Bitácora, Eventos/TME):
1. Recompilar (`build_exe.bat` + `installer.iss`, mismo procedimiento de siempre) e instalar.
2. Correr los 3 backfills nuevos una vez cada uno: `backfill_agenda.py`, `backfill_bitacora.py`, `backfill_eventos.py` (en ese orden no importa, son independientes entre sí).
3. Probar cada dominio en la app real (ver el detalle de cada uno arriba) y confirmar en Supabase.
4. Probar también la transición de mute/unmute de Estado en vivo (dominio 4), que quedó pendiente por falta de diadema.

Una vez confirmados estos 4 dominios en producción real (igual que ya se hizo con Campañas/Agentes/Config remota), los 7 dominios del plan de migración de datos quedan con doble escritura confirmada de punta a punta. El siguiente paso grande después de eso es, para cada dominio con margen de verificación suficiente, cortar las LECTURAS a Supabase (con fallback a Sheets) y más adelante la escritura a Sheets — o adelantar la sección 5 (reemplazo de sondeo por tiempo real) si se prefiere.
