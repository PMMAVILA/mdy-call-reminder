# MDY Call Reminder — Guía de instalación y notas

## 0. Funcionalidades de la herramienta

MDY Call Reminder no es solo un cronómetro de silencios: es una suite chica
de monitoreo, agenda y seguimiento para un call center, con vistas propias
para Agente, Supervisor, Ejecutivo y Master. Resumen de cada parte:

### Monitoreo de llamada en vivo y control de tiempos
- Escucha el micrófono en segundo plano (`sounddevice` + cálculo de RMS) y
  detecta silencios mientras dura la llamada.
- Dos umbrales configurables: **primera alerta** (aviso temprano) y
  **tiempo crítico** (alerta urgente, que se repite cada N segundos hasta
  que se retoma la conversación).
- Detecta silencio también del lado del **cliente** (vía audífono/salida de
  audio), no solo del micrófono del agente, con sensibilidad independiente
  para cada lado (selector tipo ecualizador, de "Menos sensible" a "Más
  sensible", sin exponer el número crudo del umbral).
- **Detección de mute**: si el agente se silencia a sí mismo (Windows Core
  Audio / `pycaw`), corre un cronómetro de alerta de mute aparte (con su
  propia primera alerta, tiempo crítico y repetición), para no confundir
  "cliente en silencio" con "micrófono apagado". Si `pycaw`/`comtypes` no
  están instalados, esta parte se desactiva sola sin romper el resto.
- Tiempo de gracia configurable antes de empezar a contar, para no disparar
  una alerta por una pausa normal al iniciar la llamada.
- Cada tiempo de espera se registra automáticamente (con SN de llamada y
  Customer ID) al volver a detectarse voz, centralizado en Google Sheets.

### Bitácora de llamadas
- El agente registra el detalle de cada llamada (SN de llamada, Customer
  ID, cliente, motivo, notas, remedio aplicado), con vista previa en vivo
  mientras completa los campos.
- "Ver mi bitácora": historial propio filtrable, de solo lectura.
- Vista de Supervisor/Ejecutivo/Master ("Bitácoras de personal"): la
  bitácora de **todos** los agentes de su alcance (su campaña, o todas si
  es Ejecutivo/Master), también de solo lectura.

### Agenda y recordatorios de seguimiento
- Cualquier agente puede agendar un recordatorio: título, tipo de
  seguimiento (Llamada, Correo, Visita, Mensaje, Otro — con campos propios
  según el tipo) y fecha/hora.
- Vista de **calendario** y de **lista** ("Pendientes hoy" o el día que se
  elija en el calendario).
- **Alarmas emergentes**: la app avisa cuando se cumple la fecha/hora de un
  recordatorio, aunque esté minimizada.
- Cada recordatorio acumula **seguimientos** (comentarios con fecha, a modo
  de mini bitácora del propio pendiente) hasta que se marca como atendido.
- Un Supervisor/Ejecutivo/Master puede **agendar un pendiente para un
  agente en particular** ("Agendar pendiente para agente"), que se le
  muestra "Priorizado" en su propia vista, y puede **reasignar** un
  pendiente existente a otro agente.
- Vista de campaña ("Agenda de campaña"): todos los pendientes de todos los
  agentes del alcance de quien la abre, con filtros y reasignación al
  toque.

### Semáforo de pendientes
- Cada pendiente se pinta verde/amarillo/rojo según cuánto falta (o si ya
  venció), con los umbrales en minutos configurables por el administrador.
- Vista personal (misma tarjeta que "Pendientes hoy") y vista de campaña
  ("Semáforo de campaña") para supervisión a nivel equipo.

### Cumplimiento
- Indicador de % de pendientes atendidos vs. total, en anillos: **Hoy**,
  **Semana**, **Mes** y el día puntual elegido en el calendario.
- Vista de campaña ("Cumplimiento de campaña") con el mismo indicador por
  Día/Semana/Mes para todo el equipo del alcance de quien la abre.

### Gestión de agentes y campañas
- Alta, edición y (solo Master) eliminación de usuarios, con usuario,
  contraseña, nombre, rol y campaña.
- Un Supervisor tiene una versión acotada, "Alta de personal", para dar de
  alta Agentes/Supervisores solo de su propia campaña.
- Las campañas son un desplegable de solo selección (con alta de campaña
  nueva al vuelo), no texto libre, para evitar variantes del mismo nombre
  que rompan los filtros de la vista de supervisor.
- 4 roles con alcance creciente (Agente → Supervisor → Ejecutivo → Master)
  — detalle completo de permisos en la sección 3.1.

### Agentes conectados y configuración remota
- Un Supervisor/Ejecutivo/Master puede ver, en vivo, qué agentes tienen
  sesión abierta ahora mismo ("Agentes conectados").
- Desde ahí puede **aplicar configuración en masa** a varios agentes a la
  vez, campo por campo (tiempos de alerta/mute, sensibilidad de voz,
  semáforo, notificaciones, proceso/URL, inicio automático): cada agente la
  recibe y aplica sola en segundo plano, sin reiniciar la app — más detalle
  en la sección 4.

### Panel de configuración
- Ventana con navegación por barra lateral entre 6 secciones: Alertas,
  Detección de voz, Semáforo, Avisos, Sistema y Agentes.
- El agente tiene, aparte, un acceso directo y acotado (ícono de
  micrófono) a solo su sensibilidad de voz, sin credenciales de
  administrador ni acceso al resto del panel.

### Notificaciones
- Pop-up en pantalla, sonido (tono distinto para alerta normal vs.
  crítica) y una vibración simulada (la ventana del aviso se sacude), cada
  una activable/desactivable por separado.

### Restricciones de sistema
- El monitoreo puede limitarse a que corra solo mientras cierto
  **proceso** esté activo (ej. el softphone/dialer), con detección
  automática por micrófono (identifica qué proceso tiene la sesión de
  audio abierta) además de la lista manual de procesos en ejecución.
- Restricción análoga por **ventana/URL permitida** (por título de ventana
  visible).
- **Inicio automático con Windows**, activable desde el panel.

### Bandeja del sistema y watchdog
- Al minimizar, la app queda en la bandeja de Windows (ícono propio, menú
  "Mostrar"/"Cerrar").
- Un proceso vigilante aparte (`mdy_watchdog.py`) relanza la app si se
  cierra de forma no autorizada — es el que debe agregarse al inicio de
  Windows, no la app directamente.

### Sincronización y seguridad de datos
- Todo se centraliza en Google Sheets (agentes, campañas, bitácora,
  agenda, seguimientos, estado en vivo, configuración remota) vía
  `gspread`, compartido entre todas las PCs del call center.
- Los datos sensibles (números de teléfono) se cifran con una clave
  simétrica (Fernet) antes de guardarse; si falta la clave, el cifrado se
  desactiva solo, sin romper el resto de la app.

## 1. Archivos del proyecto
- `mdy_call_reminder.py` — aplicación principal (interfaz, monitoreo, configuración, registro en Sheets).
- `mdy_watchdog.py` — proceso vigilante. **Este es el que debe ejecutarse / agregarse al inicio de Windows**, no la app directamente, para que el watchdog funcione.
- `call_reminder_auth.json` — tu credencial de servicio de Google (ya la tenías).
- `crypto.key` — clave simétrica (Fernet) usada para cifrar datos sensibles (números de teléfono) antes de guardarlos en Google Sheets. **No va en el repo** (ver `.gitignore`), igual que `call_reminder_auth.json`: debe existir junto al `.exe` en cada PC donde se compile/instale la app. Debe ser el **mismo archivo en todas las PCs** — si cada una genera una clave distinta, los datos cifrados por una app no se pueden descifrar en otra. Si la app no encuentra este archivo, el cifrado simplemente se desactiva (los datos se guardan sin cifrar) sin romper el resto de la app.
- `mdy_config.json` — se genera automáticamente en el primer arranque, en `%APPDATA%\MDYCallReminder\` (no junto al `.exe`). Ya no guarda ningún usuario/contraseña de administrador: el acceso administrativo se valida contra una cuenta con rol Ejecutivo en la hoja central de agentes (ver más abajo).
- `mdy_sheets_log.txt` / `mdy_crash.log` — también en `%APPDATA%\MDYCallReminder\`. Si la app se cierra sola sin avisar, estos dos archivos son el primer lugar a revisar: `mdy_sheets_log.txt` marca cada `INICIO DE SESION`/`CIERRE NORMAL` (un inicio sin su cierre confirma que esa sesión terminó de forma anormal) y registra cualquier excepción de Python que ocurra en un botón, un hilo en segundo plano o un timer; `mdy_crash.log` es específicamente para crashes nativos (el proceso muere a nivel de Windows, no con una excepción de Python capturable) — vuelca ahí el estado de todos los hilos justo antes de morir.

## 2. Dependencias
```
pip install gspread google-auth sounddevice numpy pystray pillow pywin32 psutil
```
- `sounddevice` + `numpy`: lectura de micrófono y cálculo de nivel de audio (RMS) para detectar silencio.
- `pystray` + `pillow`: icono en la bandeja del sistema al minimizar.
- `pywin32`: registro de autoarranque y, opcionalmente, detección de URL por título de ventana.
- `psutil`: detección del proceso permitido (ej. `dialer.exe`).

Todas estas librerías son opcionales en el sentido de que el programa detecta si no están instaladas y desactiva esa función puntual sin romperse (excepto `sounddevice`/`numpy`, que son el corazón del monitoreo y sí son obligatorias).

## 3. Cómo quedaron resueltos los pendientes

| Pendiente | Cómo se resolvió |
|---|---|
| Perfil Administrador | Botón "Acceso administrador" con usuario/contraseña, validado contra una cuenta con rol Ejecutivo de la hoja central de agentes (no hay cuenta embebida ni credenciales locales) |
| Panel de Configuración | Ventana modal con todos los campos pedidos (tiempos, pop-up, sonido, vibración, proceso, URL, credenciales) |
| Monitoreo de micrófono | Hilo en segundo plano con `sounddevice`, lee bloques de 0.5s y calcula RMS |
| Detección de silencios | Si el RMS cae bajo `umbral_silencio` se considera silencio y empieza a contar |
| Registro automático de tiempos | Al volver a detectar voz, se registra el tiempo total de espera en Google Sheets |
| Pop-ups con sonido | `winsound.Beep` en Windows (tono distinto para alerta normal vs crítica) |
| Vibración tipo Messenger | Se simula moviendo la ventana del pop-up unos píxeles rápidamente (no hay vibración física en PC, este es el equivalente visual) |
| Watchdog | `mdy_watchdog.py` relanza la app si se cierra sin la bandera de cierre autorizado |
| Inicio automático con Windows | Se escribe la clave en `HKCU\...\Run` vía `winreg`, controlable desde el panel de configuración |
| Restricción por proceso/app | `proceso_objetivo_activo()` revisa con `psutil` si el proceso configurado está corriendo; si no, el monitoreo se pausa |
| Dashboard de estadísticas | **No incluido en este script** — recomendado hacerlo directamente en Google Sheets con una hoja de tablas/gráficos dinámicos que lean la hoja de registros, ya que ahí los datos ya están centralizados. Si prefieres un dashboard dentro de la misma app, puedo agregarlo después. |

## 3.1 Roles y permisos

Hay 4 roles, cada uno con más alcance que el anterior: **Agente** → **Supervisor** → **Ejecutivo** → **Master**.

- **Agente**: pantalla de monitoreo de llamadas propia. No ve nada de otros agentes.
- **Supervisor**: ve la agenda/pendientes/bitácora/cumplimiento de su propia campaña (columna "Campana" de su cuenta). Puede dar de alta Agentes/Supervisores de su campaña ("Alta de personal").
- **Ejecutivo**: como Supervisor pero de forma transversal — por defecto ve **todas** las campañas, con un selector para agruparlas o mirar una en particular. Tiene acceso al panel de administración (Configuración, Gestionar agentes).
- **Master**: todo lo de Ejecutivo, más dos poderes exclusivos:
  1. **Asignar campañas de vista** a un Ejecutivo o Supervisor específico (multi-selección al crear/editar su cuenta, en "Gestionar agentes"). Si no se le asigna nada, ese usuario sigue viendo lo de siempre según su rol (Ejecutivo = todas, Supervisor = la suya) — la restricción es opcional, no un requisito.
  2. **Eliminar usuarios.** El botón "Eliminar" en "Gestionar agentes" solo funciona (y solo se ve habilitado) para una cuenta Master; para el resto de roles aparece deshabilitado.
  
  Además, **solo un Master puede crear o editar una cuenta con rol Ejecutivo o Master** (un Ejecutivo normal solo puede dar de alta/editar Agentes y Supervisores). Master ve todas las campañas sin necesidad de que nadie se la asigne.

**Cómo crear el primer Master** (paso manual, una sola vez): como solo un Master puede crear otro Master/Ejecutivo, no hay forma de crear el primero desde la app. Da de alta esa cuenta como **Ejecutivo** normalmente desde "Gestionar agentes", y luego entra directo a la hoja de Google Sheets de agentes y cambia manualmente el valor de la columna **"Rol"** de esa fila de `Ejecutivo` a `Master`. Desde ese momento esa cuenta ya tiene los poderes de Master en la app (no hace falta reinstalar ni recompilar nada).

## 6. Empaquetado en un solo instalador (.exe)

Pasos en una PC con Windows (no se puede compilar .exe desde fuera de Windows):

1. **Pon en una sola carpeta**: `mdy_call_reminder.py`, `mdy_watchdog.py`, `call_reminder_auth.json`, `crypto.key`, `build_exe.bat`, `installer.iss`.
2. Corre `build_exe.bat` (doble clic, o desde cmd). Esto instala PyInstaller y genera:
   - `dist\MDYCallReminder.exe`
   - `dist\MDYWatchdog.exe`
3. Instala **Inno Setup** (gratis): https://jrsoftware.org/isdl.php
4. Abre `installer.iss` con Inno Setup Compiler y presiona **Compile** (Ctrl+F9).
5. Resultado: un único archivo `MDYCallReminder_Setup.exe` en la carpeta `Output\`.

Ese `.exe` es lo que le entregas a cada PC del call center: lo ejecutan una vez, se instala en Archivos de Programa, deja accesos directos y arranca el watchdog (que es quien lanza la app y la vuelve a levantar si se cierra sin autorización).

Notas:
- El instalador pide permisos de administrador de Windows (`PrivilegesRequired=admin`) porque se instala en Archivos de Programa — esto es aparte del acceso de administrador de la app (que se valida contra una cuenta Ejecutivo de la hoja de agentes).
- Si luego quieres firmar digitalmente el .exe (para que Windows no muestre advertencia de "publicador desconocido"), eso requiere un certificado de firma de código, es un paso opcional adicional.
- El archivo `mdy_config.json` se sigue generando automáticamente al primer arranque, pero **no** queda en la carpeta de instalación (Archivos de Programa suele no tener permiso de escritura): se guarda en la carpeta de datos del usuario, `%APPDATA%\MDYCallReminder\mdy_config.json` (típicamente `C:\Users\<usuario>\AppData\Roaming\MDYCallReminder\mdy_config.json`).

## 4. Notas importantes antes de usar en producción
- **Vibración real**: en una laptop/PC de escritorio no existe vibración física como en un teléfono. Lo implementado es un efecto visual equivalente (sacudida de ventana). Si los agentes usan auriculares con algún dispositivo compatible con vibración (poco común), eso requeriría una integración aparte por SDK del fabricante.
- **Detección de URL**: la verificación por URL es aproximada (lee títulos de ventana visibles), no es una inspección real del navegador. Para algo más confiable habría que integrarse con la extensión del navegador o su API.
- **Permisos de micrófono**: en Windows, asegúrate de que la app tenga permiso de acceso al micrófono (Configuración > Privacidad > Micrófono).
- **Pruébalo primero sin restricción de proceso/URL** (deja esos dos campos vacíos) para validar que el monitoreo de silencio y los pop-ups funcionan, y luego activa la restricción.
- **Detección automática del proceso que usa el micrófono**: en el panel de configuración, la tarjeta "PROCESO A MONITOREAR" tiene un botón "Detectar usando el micrófono ahora" que identifica el/los proceso(s) con una sesión de audio abierta en el micrófono (vía Windows Core Audio), en vez de adivinar el nombre a ojo en la lista de procesos. Requiere una llamada/captura activa en ese momento para dar resultado, y solo funciona en Windows con `pycaw`/`psutil` instalados. Durante el monitoreo normal, la pantalla del agente también muestra en vivo "Microfono en uso por: ..." (se refresca cada ~5s).
- **Campaña como seleccionable, no texto libre**: al crear o editar un agente (desde el panel de administrador o desde "Alta de personal" del supervisor), el campo "Campaña" ahora es un desplegable de solo selección (con un botón "+" para dar de alta una campaña nueva), alimentado por una pestaña `Campanas` que se crea sola dentro del mismo libro de Google Sheets de agentes. Esto evita variantes del mismo nombre (mayúsculas, espacios, errores de tipeo) que antes rompían los filtros de la vista de supervisor. Los agentes ya existentes con una campaña que no está en la lista (datos históricos) se siguen mostrando tal cual hasta que alguien los edite y elija una campaña de la lista.
- **Aplicar configuración en masa**: en la barra lateral de Supervisor/Ejecutivo/Master hay un ícono "Agentes conectados" (junto a Configuración/Gestionar agentes) que lista, en vivo, a los agentes con sesión abierta ahora mismo (según latido reciente en `ESTADO_EN_VIVO`, respetando la(s) campaña(s) de quien la abre). Se pueden marcar varios (o "Seleccionar todos") y presionar "Aplicar configuración a seleccionados": ahí se elige, **campo por campo**, qué valores de `mdy_config.json` empujarles (tiempos de alerta/mute, sensibilidad de voz, semáforo, notificaciones, proceso/URL, inicio automático) — solo se envían los campos marcados, el resto queda igual en cada agente. El envío se guarda como pendiente en una pestaña `CONFIG_REMOTA` del mismo libro de Google Sheets; cada agente la revisa sola cada ~25s mientras tiene sesión abierta, la aplica y guarda en su propio `mdy_config.json`, y le aparece un aviso breve tipo "Configuración actualizada" (no requiere reiniciar la app ni intervención del agente).
- **Botones y tarjetas con relieve**: los botones ("Guardar", "Cancelar", etc.) y las tarjetas de la grilla de "Estado actual" del panel de configuración tienen ahora sombra propia y un bisel de 2px (más claro arriba, más oscuro abajo) para que se sientan como un objeto físico en vez de un color plano — la ventana de agente se redimensiona automáticamente al tamaño real de su contenido (en vez de un tamaño fijo en píxeles que en algunas PCs quedaba más chico de lo necesario), acotado siempre al tamaño de la pantalla del usuario.
- **Ventanas sin barra de título nativa**: todas las ventanas de la app (principal y diálogos) reemplazan la barra de título de Windows por una propia, integrada al diseño (isotipo + título + minimizar/cerrar), estilo Spotify/Discord/VSCode. Solo se le quita la decoración nativa a Windows vía la API del sistema (no se usa `overrideredirect`), así que el redimensionado por los bordes y el Aero Snap se conservan intactos; en cualquier otro sistema operativo, o si esa llamada a la API fallara, la ventana simplemente conserva su barra nativa sin romper nada. La ventana se puede arrastrar tomándola desde esta barra propia, igual que antes con la nativa. Como casi todos los diálogos llaman `.transient()`/`.grab_set()` justo después de armar la ventana (y eso puede hacer que Windows le devuelva su barra nativa por un instante), la quitada se vuelve a pedir automáticamente un momento después para que esa sea la última palabra — si alguna vez se ve la barra nativa duplicada encima de la propia, es indicio de que ese reintento no alcanzó y conviene revisarlo.
- **Tamaño de la ventana principal según la pantalla**: la vista de agente (y el resto de ventanas "medianas") ya no usan un tamaño fijo en píxeles: se calculan a partir de la resolución de pantalla del usuario (con un mínimo y un máximo razonables), para no quedar más chicas que su propio contenido y obligar a agrandarlas a mano. Además, al arrancar se le pide a Windows que el proceso sea consciente de la escala de pantalla (DPI) configurada por el usuario — sin este aviso, en una PC con escala mayor a 100% (125%, 150%, muy común en laptops) Windows estira la ventana por bitmap después de dibujarla, lo que puede hacer que el contenido no entre en el tamaño declarado y se vea "recortado" hasta redimensionar la ventana.
- **Acceso del Agente a la configuración de voz**: el Agente ahora tiene, en la barra lateral de su propia vista (ícono de micrófono), un acceso directo a *solo* la sensibilidad de detección de voz (agente/cliente) y la detección de audífono — sin pedir credenciales de administrador y sin ver el resto del panel de configuración (tiempos de alerta, semáforo, gestión de agentes, proceso/ventana restringidos, inicio automático), que sigue reservado a Supervisor/Ejecutivo/Master vía el ícono de engranaje ("Acceso administrador").
