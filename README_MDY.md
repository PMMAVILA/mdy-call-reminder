# MDY Call Reminder — Guía de instalación y notas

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
- **Rediseño visual premium (en curso, pantalla por pantalla)**: a partir de un mockup de referencia (archivo `.dc.html`), se está renovando la capa visual de cada pantalla (tipografía, espaciado, sombras/relieve, iconografía, micro-interacciones) **calcando el estilo exacto de ese mockup**, sin tocar layout, lógica, roles ni flujos. Nuevo widget `BarraProgresoPildora` (barra de progreso con las puntas totalmente redondeadas, como pide el mockup) reemplaza el `ttk.Progressbar` de extremos cuadrados en la barra de "tiempo transcurrido" de la llamada actual. El rail lateral de la vista de agente también se corrigió para calcar el mockup: sin la insignia/logo propia que tenía arriba, fondo `#16301F` (=`COLORS["text"]`) y los iconos en su tono "apagado" salvo al pasar el mouse. Segunda pantalla hecha: **Vista de agente** — misma organización de 3 columnas de siempre (llamadas activas/bitácora, llamada actual, agenda/pendientes/cumplimiento), con radios de esquina consistentes (14px); las 3 columnas quedan **chatas, sin sombra** (tal cual el mockup, que no les pone tarjeta ni sombra) — una vuelta anterior les había agregado sombra por criterio propio sin chequear el mockup, y se corrigió. Las tarjetas de "Estado actual" del panel de Configuración también se corrigieron en la misma pasada: van chatas en reposo y la sombra aparece **solo al pasar el mouse** (como el `box-shadow ... :hover` del mockup), no de forma permanente. Primera pantalla hecha: **Login** — todo el contenido (logo, subtítulo, tarjeta de campos, enlaces y build) vive ahora en un solo panel con borde sutil; el logo es un isotipo cuadrado animado (el mismo ecualizador de 5 barras de la pantalla de carga, laten al ritmo de siempre) junto al wordmark "MDY / CALL REMINDER"; los campos de usuario/contraseña van rellenos y sin borde; el de contraseña suma un botón de ojo para mostrar/ocultar el texto.
- **Botones (ajustado para calzar con el mockup de referencia)**: `boton_moderno()` (usado en toda la app) reemplazó el relieve/bisel marcado de un intento anterior por el estilo exacto del mockup — sombra suave **del mismo color** del botón (no gris, con blur real), un brillo superior sutil tipo cristal en los botones primarios/de peligro, y los secundarios van chatos con solo un borde sutil (sin sombra). Se renderiza como una sola imagen PIL mostrada en un `tk.Canvas` (en vez de apilar `CTkFrame`/`CTkButton`), lo que además evita del todo los bugs de CustomTkinter al redimensionar esquinas redondeadas encontrados en el intento anterior.
- **Botones y tarjetas con relieve**: los botones ("Guardar", "Cancelar", etc.) y las tarjetas de la grilla de "Estado actual" del panel de configuración tienen ahora sombra propia y un bisel de 2px (más claro arriba, más oscuro abajo) para que se sientan como un objeto físico en vez de un color plano — la ventana de agente se redimensiona automáticamente al tamaño real de su contenido (en vez de un tamaño fijo en píxeles que en algunas PCs quedaba más chico de lo necesario), acotado siempre al tamaño de la pantalla del usuario.
- **Ventanas sin barra de título nativa**: todas las ventanas de la app (principal y diálogos) reemplazan la barra de título de Windows por una propia, integrada al diseño (isotipo + título + minimizar/cerrar), estilo Spotify/Discord/VSCode. Solo se le quita la decoración nativa a Windows vía la API del sistema (no se usa `overrideredirect`), así que el redimensionado por los bordes y el Aero Snap se conservan intactos; en cualquier otro sistema operativo, o si esa llamada a la API fallara, la ventana simplemente conserva su barra nativa sin romper nada. La ventana se puede arrastrar tomándola desde esta barra propia, igual que antes con la nativa. Como casi todos los diálogos llaman `.transient()`/`.grab_set()` justo después de armar la ventana (y eso puede hacer que Windows le devuelva su barra nativa por un instante), la quitada se vuelve a pedir automáticamente un momento después para que esa sea la última palabra — si alguna vez se ve la barra nativa duplicada encima de la propia, es indicio de que ese reintento no alcanzó y conviene revisarlo.
- **Tamaño de la ventana principal según la pantalla**: la vista de agente (y el resto de ventanas "medianas") ya no usan un tamaño fijo en píxeles: se calculan a partir de la resolución de pantalla del usuario (con un mínimo y un máximo razonables), para no quedar más chicas que su propio contenido y obligar a agrandarlas a mano. Además, al arrancar se le pide a Windows que el proceso sea consciente de la escala de pantalla (DPI) configurada por el usuario — sin este aviso, en una PC con escala mayor a 100% (125%, 150%, muy común en laptops) Windows estira la ventana por bitmap después de dibujarla, lo que puede hacer que el contenido no entre en el tamaño declarado y se vea "recortado" hasta redimensionar la ventana.
- **Acceso del Agente a la configuración de voz**: el Agente ahora tiene, en la barra lateral de su propia vista (ícono de micrófono), un acceso directo a *solo* la sensibilidad de detección de voz (agente/cliente) y la detección de audífono — sin pedir credenciales de administrador y sin ver el resto del panel de configuración (tiempos de alerta, semáforo, gestión de agentes, proceso/ventana restringidos, inicio automático), que sigue reservado a Supervisor/Ejecutivo/Master vía el ícono de engranaje ("Acceso administrador").
