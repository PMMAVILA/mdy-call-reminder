# Empaquetado — MDY Call Reminder v2

PyInstaller **no** cross-compila: los `.exe` se generan **en una PC Windows**.

## 1. Requisitos
- Windows 10/11 (64-bit).
- Python 3.10–3.12 (64-bit) con `pip`.
- Micrófono (para probar) y, para la detección del cliente, una salida de audio
  con loopback WASAPI (cualquier audífono/altavoz sirve).

## 2. Compilar
Doble clic normal en **`build_exe.bat`** (NO "como administrador"). Instala las
dependencias y genera en `dist\`:

- `MDYCallReminderV2.exe` — la app (barra superior + detección + alertas).
- `MDYCallReminderV2Watchdog.exe` — el watchdog (relanza la app si cae).

**Copia los dos a la misma carpeta.** El watchdog busca la app a su lado.

## 3. Ejecutar / probar
Ejecuta el **watchdog** (no la app directamente), para probar el relanzado:

```
MDYCallReminderV2Watchdog.exe
```

Deberías ver la **barra superior** con los radares de voz y el botón
Configuración. El watchdog relanza la app si la cierras por el Administrador de
tareas.

### Autoarranque
Desde la barra → **Configuración → Sistema → "Iniciar automáticamente con
Windows"** (escribe `HKCU\...\Run` apuntando al watchdog). O instálalo con el
instalador (paso 4).

## 4. Instalador (opcional, para desplegar en las PCs)
`installer.iss` (Inno Setup, gratis: https://jrsoftware.org/isdl.php):
1. Corre `build_exe.bat` primero (genera `dist\*.exe`).
2. Abre `installer.iss` con Inno Setup Compiler → **Compile**.
3. Obtienes `MDYCallReminderV2_Setup.exe`.

## 5. Depurar
Si la app no abre o se cierra sola, compílala con **consola** para ver los logs:
en `build_exe.bat`, en el bloque de la app, reemplaza `--windowed` por
`--console` y vuelve a compilar.

## Checklist de prueba (en Windows)
- [ ] La barra superior aparece arriba y **reserva espacio** (una ventana
      maximizada no la tapa).
- [ ] Radar **Agente** se mueve al hablar por el micrófono.
- [ ] Radar **Cliente** se mueve con audio por el audífono/altavoz.
- [ ] Pill de estado cambia: **Escuchando / En silencio / Muteado / Pausado**.
- [ ] **Configuración** abre; los medidores de sensibilidad se ajustan y guardan.
- [ ] **Sistema → Detectar usando el micrófono ahora** detecta el softphone.
- [ ] **Alertas/Avisos** piden contraseña de administrador (y se definen la 1ª vez).
- [ ] Alertas de **silencio** y **mute** aparecen con sonido/vibración.
- [ ] Cerrar la app por el Administrador de tareas → el **watchdog la relanza**.
