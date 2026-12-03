<p align="center"><img src="docs/readme/banner.svg" alt="MDY Call Reminder" width="100%"></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/CustomTkinter-escritorio-0F766E" alt="CustomTkinter">
  <img src="https://img.shields.io/badge/Google%20Sheets-gspread-34A853?logo=googlesheets&logoColor=white" alt="Google Sheets">
  <img src="https://img.shields.io/badge/Windows-instalador%20.exe-0078D6?logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/roles-Agente%20%E2%86%92%20Master-99F6E4" alt="Roles">
</p>

<p align="center"><img src="assets/logotipo-horizontal.png" alt="Logotipo de MDY Call Reminder" width="420"></p>

# MDY Call Reminder

App de escritorio para el call center: **agenda de pendientes, bitácora y detección de
silencio o mute** durante las llamadas de cada asesor, con alertas que no se pueden ignorar
y un vigilante que la mantiene siempre abierta. Es la herramienta base sobre la que se
construyeron el resto de herramientas internas de MDY.

## ✨ Bondades

- **Detecta los silencios en la llamada**: lee el micrófono cada 0,5 s (nivel RMS) y avisa cuando el cliente lleva demasiado tiempo esperando, con un tono distinto para la alerta normal y la crítica.
- **Alertas que se notan**: pop-up con sonido y "vibración" de la ventana, al estilo Messenger.
- **Solo cuando hay llamada**: el monitoreo se pausa si el proceso del marcador (por ejemplo `dialer.exe`) no está abierto.
- **Registra los tiempos solo**: cada espera queda guardada con su duración en la hoja central, lista para analizar.
- **Agenda y bitácora con semáforo**: pendientes, vencidos y cumplimiento por campaña.
- **Cuatro roles con alcance claro**: Agente → Supervisor → Ejecutivo → Master, con vista por campaña y altas de personal desde la app.
- **Siempre encendida**: el watchdog relanza la app si se cierra sin autorización, y se registra el inicio automático con Windows.
- **Datos protegidos**: los teléfonos se cifran (Fernet) antes de guardarse; si una librería opcional falta, solo se apaga esa función, sin romper la app.
- **Diagnóstico de cierres**: registro de sesiones y volcado de hilos si el proceso muere a nivel de Windows.

## 📸 Capturas

> Capturas tomadas con **datos de demostración inventados**; no hay información real de clientes ni de asesores.

<p align="center"><img src="docs/readme/pantalla_asesor.png" alt="Pantalla del asesor: llamada en espera, cronómetro, bitácora y agenda del día" width="100%"></p>

<table>
<tr><td align="center" width="50%"><img src="docs/readme/panel_supervisor.png" alt="Panel del supervisor: pendientes, vencidos, semáforo y agentes en mute"><br><sub>Panel del supervisor: pendientes, vencidos, semáforo y agentes en mute</sub></td><td align="center" width="50%"><img src="docs/readme/alerta_mute.png" alt="Aviso al supervisor cuando un agente queda en mute"><br><sub>Aviso al supervisor cuando un agente queda en mute</sub></td></tr>
</table>

## 🧭 Cómo funciona

<p align="center"><img src="docs/readme/arquitectura.svg" alt="Cómo funciona MDY Call Reminder" width="100%"></p>

## 🚀 Inicio rápido

```bash
pip install customtkinter gspread google-auth sounddevice numpy pystray pillow pywin32 psutil
python mdy_watchdog.py      # arranca el vigilante, que abre y cuida la app
```

> Ejecuta siempre `mdy_watchdog.py` (o `MDYWatchdog.exe`), no la app directamente: así el
> watchdog puede relanzarla. La credencial de Google (`call_reminder_auth.json`) y la clave
> `crypto.key` **no van en el repositorio**; deben estar junto al `.exe` en cada PC.

### Generar el instalador (Windows)

1. Pon en una carpeta `mdy_call_reminder.py`, `mdy_watchdog.py`, `call_reminder_auth.json`,
   `crypto.key`, `build_exe.bat` e `installer.iss`.
2. Ejecuta `build_exe.bat`: genera `dist\MDYCallReminder.exe` y `dist\MDYWatchdog.exe`
   (specs en `MDYCallReminder.spec` y `MDYWatchdog.spec`).
3. Compila `installer.iss` con Inno Setup para obtener el instalador.

## 📁 Archivos

| Archivo | Qué es |
|---|---|
| `mdy_call_reminder.py` | Aplicación principal: interfaz, monitoreo de audio, agenda, roles y registro |
| `mdy_watchdog.py` | Vigilante que relanza la app si se cierra sin la bandera de cierre autorizado |
| `diagnostico_bitacora.py` | Utilidad para revisar la bitácora |
| `assets/` | Logotipo, ícono de bandeja y fuentes (Archivo, Tabler Icons) |
| `build_exe.bat`, `*.spec`, `installer.iss` | Empaquetado con PyInstaller e instalador con Inno Setup |

## 🌿 Ramas

- `master`: versión estable descrita aquí (datos en Google Sheets).
- `migracion-supabase`: la misma app sobre Supabase (Postgres con RLS); es la base que comparte con
  [Call Reminder Admin](https://github.com/BDMDY/call-reminder-web), la versión web para el celular.

## 📖 Documentación

La guía detallada (dependencias, cómo se resolvió cada requerimiento, roles y permisos, cómo crear
el primer Master, empaquetado y notas para producción) está en **[README_MDY.md](README_MDY.md)**.
