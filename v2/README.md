# MDY Call Reminder v2 — núcleo de alertador (sin almacenamiento)

Reescritura **desde cero** que conserva **solo** la detección de audio y la
selección del recurso de audio, tomada de la rama más madura
(`migracion-supabase`), pero **aislada de todo el backend**. A diferencia del
v1/supabase, aquí:

- **No** hay Supabase ni Google Sheets.
- **No** se guarda, cifra ni envía ningún dato de clientes o agentes.
- **No** se graba audio: se detecta "¿hay voz ahora?" en tiempo real y el bloque
  se descarta.

Es puramente un **alertador local y visible**. El riesgo de seguridad del v1 era
el almacenamiento de datos personales; al no almacenar nada, ese riesgo
desaparece.

## Qué incluye

| Archivo | Contenido |
|---|---|
| `audio_core.py` | `MonitorAudio` (detección bidireccional agente/cliente), detección de mute, `procesos_usando_microfono()` (qué procesos usan el micrófono). Extraído de `migracion-supabase`, sin almacenamiento, con la capa VAD opcional integrada. |
| `vad.py` | **Fase 2: WebRTC VAD** (voz/no-voz) a 16 kHz. Decide si la señal sobre el umbral es *voz* o *ruido*; el umbral de nivel queda como pre-filtro. Opcional: sin `webrtcvad` se usa solo el nivel. |
| `app.py` | App supervisada: corre `MonitorAudio` + la barra superior. **Siempre activa** (sin encender/apagar ni cerrar para el agente). La lanza el watchdog. |
| `topbar.py` | **Barra superior permanente** (HUD): radares de voz agente/cliente, pill de estado (Escuchando/Muteado/…) y botón **Configuración**. Es el Tk principal; las alertas y el panel se abren como ventanas hijas. |
| `focus.py` | **Enfoque por proceso**: pausa el monitor cuando el softphone/dialer objetivo no está activo (solo escucha durante la llamada) e informa qué proceso tiene el micrófono. |
| `watchdog.py` | Vigilante: lanza `app.py` y la **relanza** si cae sin cierre autorizado. |
| `runtime.py` | Cierre autorizado (`mdy_close.flag`) + **autoarranque** en `HKCU\...\Run` apuntando al watchdog. Directorio y clave propios del v2 (`MDYCallReminderV2`), aislados del v1. |
| `config.py` | Valores por defecto + carga/guardado en `config.json` (solo configuración, sin datos personales). |
| `settings_panel.py` | **Panel de ajustes (tkinter)** con pestañas (Detección / VAD / Enfoque / Alertas / Avisos). Guarda en `config.json` y actualiza la app en caliente. |
| `demo_overlay.py` | Capa de alertas + callbacks (y demo de consola). Overlay con la paleta original (jade, claro), tarjeta redondeada y tipografía Archivo. |
| `fonts.py` + `assets/` | Registro privado de la tipografía **Archivo** (los `.ttf` del proyecto original), Windows, sin admin. |
| `requirements.txt` | Dependencias (Windows). |

## Cómo funciona la detección

- **Agente:** `sounddevice` lee el micrófono por defecto en bloques de 0.1 s y
  mide el nivel; bajo `umbral_silencio` se considera silencio.
- **Cliente:** `PyAudioWPatch` captura el **loopback WASAPI** de la salida (lo
  que se oye por el audífono) en un hilo aparte, para saber si el cliente está
  hablando y evitar falsas alertas.
- **Mute:** Windows Core Audio (`pycaw`/`IAudioEndpointVolume`), roles
  *communications* y *multimedia*.
- **Selección del recurso de audio:** `procesos_usando_microfono()` enumera, vía
  `IAudioSessionManager2`, los procesos con una sesión de audio abierta en el
  micrófono y marca cuáles están capturando **ahora mismo**.
- **Fase 2 — WebRTC VAD (`vad.py`):** con `usar_vad` activo, la señal que supera
  el umbral de nivel se pasa además por WebRTC VAD para exigir que sea **voz**
  (no ruido/música de espera). El umbral de nivel (sensibilidad) actúa como
  **pre-filtro** de silencio absoluto. Si falta `webrtcvad` o `usar_vad=False`,
  se usa solo el nivel, como el v1. Parámetros en `CFG`: `vad_agresividad`,
  `vad_agresividad_cliente`, `vad_ventana_ms`, `vad_ratio_agente`,
  `vad_ratio_cliente`.

Todo esto se entrega por **callbacks**; `MonitorAudio` no decide qué mostrar ni
guarda estado fuera de banderas volátiles en memoria.

## Correr (en la PC Windows del agente)

```bash
pip install -r v2/requirements.txt
python -m v2.watchdog        # supervisado (recomendado): relanza si cae
python -m v2.app             # solo la app, sin watchdog
python -m v2.demo_overlay    # demo de consola
```

### Watchdog + autoarranque

- `python -m v2.watchdog` lanza la app y la **relanza** si cae. La app está
  **siempre activa**: el agente no puede apagarla ni cerrarla. Para
  mantenimiento/desinstalación, un administrador crea la bandera
  `mdy_close.flag` (ver `runtime.marcar_cierre_autorizado()`) y entonces el
  watchdog no relanza; cualquier otro cierre se relanza.
- Registrar el autoarranque (apunta al watchdog):

  ```python
  from v2 import runtime
  runtime.configurar_autoarranque(True)   # activar
  runtime.configurar_autoarranque(False)  # quitar
  ```

- Todo el estado del v2 vive en `%APPDATA%\MDYCallReminderV2\` y en la clave
  `HKCU\...\Run\MDYCallReminderV2`, separado del v1.

### Configuración

Los parámetros (umbrales, VAD, proceso objetivo, alertas, interruptores) se
editan en el **panel de ajustes** y se guardan en
`%APPDATA%\MDYCallReminderV2\config.json`. Es **configuración, no datos
personales**.

```bash
python -m v2.settings_panel     # abrir el panel suelto
```

Desde la app, el botón **"Configuración"** de la barra superior abre el mismo
panel; al guardar, la app toma los nuevos valores **sin reiniciar**. Si no hay
`config.json`, se usan los valores por defecto de `config.py`.

El panel replica el del Call Reminder original:

- **Detección de voz:** sensibilidad agente/cliente con **medidor de barras**
  (menos ↔ más sensible; mapea al umbral) y el toggle de detección por loopback.
- **Sistema:** selección del **proceso** que usa el audio (lista de procesos +
  botón **"Detectar usando el micrófono ahora"**), selección por **ventana
  abierta**. El **autoarranque** pasó a Avisos (admin).
- **Alertas 🔒 y Avisos 🔒 (solo administrador):** los tiempos de overlay y los
  interruptores de aviso se protegen con una **contraseña de administrador**
  (así un agente no puede desactivar el sistema). La primera vez se define la
  contraseña desde el panel.

  Estos ajustes de admin (tiempos, avisos y el hash sha256 de la clave) **no se
  guardan en texto plano**: van en un único blob **cifrado y autenticado**
  (`_admin`) dentro de `config.json`. Editar los campos a mano no tiene efecto, y
  alterar el blob hace que al cargar se **descarte** y se usen los valores por
  defecto (falla seguro). La clave va embebida en la app: es **ofuscación**
  (razonable en PCs restringidas), no criptografía inquebrantable; para
  protección impuesta por el SO está la opción de registro **HKLM** (pendiente).

### Enfoque por proceso

`focus.GateProceso` hace que el monitor **solo escuche** mientras el software de
llamada está activo (igual que el v1):

- `CFG["proceso_monitoreado"]` — nombre del `.exe` del softphone/dialer (ej.
  `"dialer.exe"`). Vacío = escuchar siempre.
- `CFG["url_permitida"]` — p.ej. `"meet.google.com"` (detección por título de
  ventana).

Cuando ese proceso/URL no está activo, el monitor se **pausa**; cuando vuelve,
se **reanuda**. Además informa qué proceso tiene el micrófono abierto ahora
(priorizando el que transmite audio), en la barra superior y en consola.

### Alertas

Todos los avisos son **en pantalla del propio agente** (overlay + sonido +
vibración). Nada va a un supervisor ni a la red. Escalan con el tiempo:

- **Silencio en la llamada:**
  - primer aviso a `CFG["primera_alerta_seg"]` (30 s),
  - crítico a `CFG["tiempo_critico_seg"]` (60 s),
  - repetido cada `CFG["loop_alerta_critica_seg"]` (30 s).
- **Micrófono muteado** (detección vía `pycaw`, roles *communications* +
  *multimedia*):
  - primer aviso a `CFG["mute_primera_alerta_seg"]` (120 s),
  - crítico a `CFG["mute_tiempo_critico_seg"]` (300 s),
  - repetido cada `CFG["mute_loop_alerta_critica_seg"]` (15 s).

Extras del aviso:

- **Sonido** (`winsound.Beep`): tono suave en el primer aviso, fuerte en el
  crítico. Antes de sonar se llama a `monitor.silenciar_deteccion_cliente()`
  para que el beep no se autodetecte como voz del cliente.
- **Vibración** de la ventana + overlay rojo en el nivel **crítico**.
- **Interruptores:** `popup_activado`, `sonido_activado`, `vibracion_activada`.
- El overlay se **cierra solo** a los ~8 s.
- La **gracia** `tiempo_espera_inicio_conteo` (pausas cortas no disparan) la
  aplica el motor.
- **Sin registro:** al retomar la voz, el v1 guardaba el tiempo de espera en
  Supabase/Sheets; aquí **no se guarda nada**.

## Pendiente / próximos pasos

- Specs de PyInstaller para `MDYCallReminderV2.exe` + `MDYCallReminderV2Watchdog.exe`.
- Overlay/tray definitivos (diseño).
- Opcional: cambiar el motor de nivel (RMS/pico) por **WebRTC VAD** bidireccional
  para distinguir mejor voz de ruido (enfoque de MonitorLlamada v2.0).
