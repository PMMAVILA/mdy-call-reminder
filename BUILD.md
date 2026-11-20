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

## 3b. Versión PORTABLE (USB, sin instalar)
Doble clic normal en **`build_portable.bat`**. Compila los dos `.exe` y arma:

- `dist\MDYCallReminderV2_Portable\` — carpeta autocontenida, y
- `dist\MDYCallReminderV2_Portable.zip` — la misma comprimida.

La carpeta trae:
- `MDYCallReminderV2.exe` y `MDYCallReminderV2Watchdog.exe`
- `portable.flag` — activa el **modo portable**: la configuración y la bandera
  de cierre se guardan en `.\datos` (al lado del `.exe`), **no** en `%APPDATA%`.
  Así todo viaja con el USB y no deja rastro en la PC.
- `Iniciar MDY Call Reminder.bat` — arranca el watchdog (supervisa la app).
- `Cerrar (mantenimiento).bat` — crea la bandera de cierre y detiene los procesos
  (para pruebas o sacar el USB).
- `LEEME.txt`.

Copia la carpeta (o descomprime el zip) donde quieras y ejecuta
**`Iniciar MDY Call Reminder.bat`**. Sigue sin guardar audio ni datos de
clientes/agentes: en `.\datos` solo va configuración.

> El autoarranque con Windows (Ajustes → Avisos, admin) **sí** escribe en el
> registro del equipo; si quieres un portable 100% sin rastro, no lo actives.

## 3c. Arranque automático para TODOS los usuarios (incluidos los nuevos)

En Windows, "para toda la máquina" se **configura una vez con permiso de
administrador** (al desplegar). Después, **cada usuario arranca con sus permisos
normales**: ningún agente necesita ser administrador, y los usuarios que se creen
luego también lo reciben.

**Con instalador (recomendado):** `installer.iss` corre elevado y, si marcas la
opción *"Iniciar automáticamente… (para TODOS los usuarios)"*, escribe el
autoarranque en `HKLM\...\Run`. Eso aplica a todos los usuarios actuales y
futuros. (El autoarranque de la app en *Ajustes → Avisos* usa `HKCU` y es **solo
para ese usuario**.)

**Con la versión portable:** copia la carpeta a una ruta **fija** del disco (ej.
`C:\MDYCallReminder\`) y ejecuta **una vez como administrador**
`Autoarranque TODOS (admin).bat` (lo trae la carpeta portable). Para quitarlo,
`Quitar autoarranque TODOS (admin).bat`.

### Configuración compartida (que los usuarios nuevos hereden los ajustes)
Para que todos (incluidos los nuevos) partan de la **misma configuración**:

1. En una PC, abre la app, ajusta todo (sensibilidad, tiempos, avisos…) y usa
   **Exportar…** para generar un `config.json`.
2. Copia ese archivo a
   **`C:\ProgramData\MDYCallReminderV2\config.json`** (necesita admin una vez).
   - Con el instalador: ponlo en `deploy\config.json` **antes** de compilar el
     `.iss` y se instala solo en esa ruta.
3. La app lo toma como **base para todos los usuarios**. Cada usuario puede
   ajustar lo suyo después (se guarda en su `%APPDATA%` y tiene prioridad); un
   usuario nuevo, sin config propia, hereda la compartida.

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
