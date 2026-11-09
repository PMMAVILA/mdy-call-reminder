"""
Núcleo de detección de audio — MDY Call Reminder v2 (solo alertador).

Extraído TAL CUAL de la rama `migracion-supabase` (la versión más madura del
proyecto), pero AISLADO de todo el backend: aquí no se importa Supabase, ni
Google Sheets, ni se guarda, cifra o envía ningún dato. `MonitorAudio` solo
detecta en tiempo real:

  - nivel del micrófono del AGENTE (sounddevice),
  - nivel del loopback del CLIENTE (PyAudioWPatch / WASAPI),
  - estado de mute del micrófono (Windows Core Audio / pycaw),
  - procesos que están usando el micrófono (selección del recurso de audio),

y emite callbacks. Quien consume los callbacks decide qué mostrar; NADA se
persiste. Esta es la diferencia de fondo con el v1/supabase: se queda solo con
la parte de detección y alerta, sin el registro de datos personales.

Dependencias (Windows): numpy, sounddevice, PyAudioWPatch, pycaw, comtypes,
psutil, pywin32. Todo salvo numpy/sounddevice es opcional: si falta, esa
función puntual se desactiva sin romper el resto.
"""

import gc
import os
import sys
import time
import platform
import threading

import numpy as np

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - entorno sin audio
    sd = None

IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    try:
        import winreg
    except Exception:
        IS_WINDOWS = False

try:
    import psutil  # listar y detectar procesos en ejecución
    PSUTIL_AVAILABLE = True
except Exception:
    PSUTIL_AVAILABLE = False

try:
    import comtypes as _comtypes
    from pycaw.pycaw import (AudioUtilities, IAudioEndpointVolume, EDataFlow, ERole,
                             IMMDeviceEnumerator, IAudioSessionManager2, IAudioSessionControl2)
    from pycaw.constants import CLSID_MMDeviceEnumerator as _CLSID_MMDeviceEnumerator
    from comtypes import CLSCTX_ALL
    from ctypes import cast as _cast_com, POINTER as _POINTER_com
    PYCAW_AVAILABLE = True
except Exception:
    PYCAW_AVAILABLE = False

try:
    import pyaudiowpatch as _pyaudio_wpatch  # captura loopback WASAPI (cliente)
    PYAUDIO_WPATCH_AVAILABLE = True
except Exception:
    PYAUDIO_WPATCH_AVAILABLE = False

# Fase 2: capa opcional de WebRTC VAD (voz/no-voz). Si falta, se cae a nivel.
try:
    from . import vad as _vadmod
except ImportError:
    try:
        import vad as _vadmod
    except Exception:
        _vadmod = None

APP_NAME = "MDYCallReminder"
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _file_path = globals().get("__file__")
    BASE_DIR = os.path.dirname(os.path.abspath(_file_path)) if _file_path else os.getcwd()


# ===========================================================================
# A partir de aquí: funciones y clase extraídas SIN CAMBIOS de la rama
# migracion-supabase (mdy_call_reminder.py). Solo se quitó todo lo que
# tocaba Supabase / Google Sheets / almacenamiento.
# ===========================================================================


def _log_error(origen):
    """Registra la excepción actual en error.log (sin romper si no se puede)."""
    try:
        import sys
        try:
            from . import errores
        except ImportError:
            import errores
        errores.registrar(*sys.exc_info(), origen="audio:" + origen)
    except Exception:
        pass


# --- configurar_autoarranque, procesos, COM, mute, procesos_usando_microfono (792-1076) ---

def configurar_autoarranque(activar: bool):
    if not IS_WINDOWS:
        return
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if activar:
            if getattr(sys, "frozen", False):
                watchdog_exe = os.path.join(BASE_DIR, "MDYWatchdog.exe")
                exe_path = f'"{watchdog_exe}"'
            else:
                watchdog_py = os.path.join(BASE_DIR, "mdy_watchdog.py")
                exe_path = f'"{sys.executable}" "{watchdog_py}"'
            winreg.SetValueEx(reg, APP_NAME, 0, winreg.REG_SZ, exe_path)
        else:
            try:
                winreg.DeleteValue(reg, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(reg)
    except Exception as e:
        print("No se pudo configurar autoarranque:", e)

# =====================================================
# VERIFICACION DE PROCESO / URL PERMITIDA
# =====================================================
def listar_procesos_activos():
    nombres = set()
    if PSUTIL_AVAILABLE:
        for proc in psutil.process_iter(["name"]):
            try:
                nombre = proc.info.get("name")
                if nombre:
                    nombres.add(nombre)
            except Exception:
                continue
    return sorted(nombres, key=str.lower)


def listar_titulos_ventana():
    titulos = []
    if IS_WINDOWS:
        try:
            import win32gui
            def callback(hwnd, lista):
                if win32gui.IsWindowVisible(hwnd):
                    titulo = win32gui.GetWindowText(hwnd)
                    if titulo and titulo.strip():
                        lista.append(titulo.strip())
            win32gui.EnumWindows(callback, titulos)
        except Exception:
            pass
    return sorted(set(titulos), key=str.lower)


_HILOS_COM_INICIALIZADOS = set()


def _mitigar_crash_com_multihilo():
    """Access violation reportado en produccion (mdy_crash.log), 2 VECES:
    un objeto COM (pycaw/comtypes en el hilo de MonitorAudio._loop, o
    PyAudioWPatch/PortAudio en el hilo de _loop_audifono - cada uno con su
    propio apartamento COM inicializado por separado, ver
    _asegurar_com_inicializado) terminaba liberandose (Release()) durante
    una recoleccion de basura CICLICA - segun el propio volcado, la
    excepcion ocurrio dentro de __del__/Release() con "Garbage-collecting"
    como primera linea del hilo.

    La recoleccion ciclica de Python NO respeta que hilo "es dueno" de un
    objeto: corre quien sea que dispare el umbral de asignaciones en ese
    momento (el candidato tipico: los propios objetos POINTER(...) que usan
    tanto comtypes como PortAudio para hablarle a WASAPI, que por como
    cachean su tabla de metodos internamente pueden terminar en un ciclo de
    referencias en vez de liberarse por conteo de referencias simple e
    inmediato). Liberar una interfaz COM STA desde un hilo que nunca llamo
    CoInitialize para ESE apartamento es memoria invalida -> access
    violation.

    PRIMER INTENTO (insuficiente): desactivar el recolector automatico pero
    seguir llamando gc.collect() a mano desde hilos "seguros" (el propio
    hilo de audio, periodicamente). Parecia razonable pero volvio a
    crashear exactamente ahi - gc.collect() NO esta scopeado por hilo ni
    por apartamento: una vez invocado, recorre y libera CUALQUIER objeto
    colectable de TODO el proceso, sin importar en que hilo se lo llamo.
    Con 2 apartamentos COM distintos activos a la vez (pycaw en _loop,
    PortAudio/WASAPI en _loop_audifono), un gc.collect() lanzado desde
    CUALQUIERA de los 2 hilos puede terminar liberando un objeto del OTRO
    apartamento - el mismo bug, solo que mas raro en vez de eliminado.

    MITIGACION REAL: se desactiva el recolector ciclico Y NUNCA se lo
    vuelve a invocar a mano en ningun lado (ni gc.collect() ni gc.enable())
    - sin ninguna recoleccion ciclica en todo el proceso, un objeto COM que
    solo se usa dentro de un hilo se libera por conteo de referencias
    simple, en ESE MISMO hilo, en el momento en que deja de usarse (nunca
    necesita que el recolector ciclico intervenga). El costo real es que
    un verdadero ciclo de referencias en Python (closures de dialogos que
    se reconstruyen, etc.) ya no se libera solo y queda en memoria hasta
    que el proceso termina - un memory leak lento a lo largo de un turno,
    pero un problema muchisimo mas chico que un crash que corta una
    llamada en curso."""
    gc.disable()


def _asegurar_com_inicializado():
    """pycaw/comtypes usan COM, que exige inicializarse una vez por hilo
    (CoInitialize) antes de crear objetos COM en ese hilo. El monitor de
    audio corre en un hilo de background aparte; sin esto, cada llamada a
    microfono_esta_muteado() desde ese hilo creaba objetos COM "huerfanos"
    (sin apartamento inicializado), lo que con el tiempo termina colgando o
    crasheando el proceso. Se llama una vez por hilo (idempotente)."""
    if not PYCAW_AVAILABLE:
        return
    tid = threading.get_ident()
    if tid in _HILOS_COM_INICIALIZADOS:
        return
    try:
        _comtypes.CoInitialize()
    except Exception:
        pass
    _HILOS_COM_INICIALIZADOS.add(tid)


def _endpoint_volumen_microfono(rol="communications"):
    """Crea (sin cachear - el llamador decide si cachea) la interfaz
    IAudioEndpointVolume del microfono por defecto para el rol pedido
    ('communications' o 'multimedia'). Se consulta 'communications' primero
    porque es el rol que Windows usa para llamadas/VoIP - algunos audifonos
    USB (ej. Plantronics/Poly) quedan como default de comunicaciones pero no
    como default multimedia, y pycaw por defecto solo mira multimedia."""
    _asegurar_com_inicializado()
    deviceEnumerator = _comtypes.CoCreateInstance(
        _CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, _comtypes.CLSCTX_INPROC_SERVER)
    role_val = ERole.eCommunications.value if rol == "communications" else ERole.eMultimedia.value
    dispositivo = deviceEnumerator.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, role_val)
    interface = dispositivo.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return _cast_com(interface, _POINTER_com(IAudioEndpointVolume))


def microfono_hardware_disponible():
    """Reemplaza la vieja heuristica de 'un navegador esta usando el
    microfono' (leia el registro de Windows CapabilityAccessManager
    adivinando por nombre de proceso, poco confiable y no aplica a
    softphones que no son navegador) por el estado real de hardware: el
    microfono por defecto de Windows existe y se puede activar. Devuelve
    None si no se puede determinar (pycaw no disponible)."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE):
        return None
    try:
        _asegurar_com_inicializado()
        mic = AudioUtilities.GetMicrophone()
        return mic is not None
    except Exception:
        return None


def microfono_esta_muteado(cache_endpoints=None):
    """Estado real de mute del microfono por defecto, via la API de Windows
    Core Audio (IAudioEndpointVolume). Revisa el rol 'communications' Y
    'multimedia' (ver _endpoint_volumen_microfono) y considera muteado si
    CUALQUIERA de los dos lo reporta asi, porque el rol que efectivamente usa
    la llamada depende de cada equipo/audifono. Devuelve None si no se puede
    determinar (pycaw no disponible o sin microfono).

    cache_endpoints: dict opcional (provisto por el llamador, ej. una
    instancia de MonitorAudio) donde se guardan las interfaces COM ya
    resueltas para no crear objetos nuevos en cada chequeo (se llama
    ~1 vez por segundo mientras dura la llamada). Los objetos COM son de
    apartamento unico (STA): este cache NUNCA debe compartirse entre hilos
    distintos - cada hilo que llame a esta funcion debe pasar su propio
    dict."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE):
        return None
    cache = cache_endpoints if cache_endpoints is not None else {}
    algun_resultado = False
    muteado = False
    for rol in ("communications", "multimedia"):
        endpoint = cache.get(rol)
        if endpoint is None:
            try:
                endpoint = _endpoint_volumen_microfono(rol)
                cache[rol] = endpoint
            except Exception:
                continue
        try:
            if bool(endpoint.GetMute()):
                muteado = True
            algun_resultado = True
        except Exception:
            # El dispositivo por defecto pudo haber cambiado (headset
            # desconectado/reconectado) - se descarta del cache para que la
            # proxima llamada lo vuelva a resolver en vez de seguir fallando.
            cache.pop(rol, None)
    return muteado if algun_resultado else None


def procesos_usando_microfono():
    """Enumera los procesos que tienen abierta una sesion de audio en el
    microfono por defecto (via IAudioSessionManager2, la misma API de
    Windows Core Audio que microfono_esta_muteado() usa para el mute).
    Revisa el dispositivo de captura por defecto de los roles 'communications'
    y 'multimedia' (sin duplicar cuando ambos son el mismo dispositivo
    fisico), porque no se sabe de antemano cual de los dos usa la
    plataforma de llamadas en cada equipo/audifono.

    Devuelve una lista de dicts: {"pid": int, "nombre": str, "activo": bool}.
    'activo' es True si la sesion esta en AudioSessionStateActive (hay audio
    fluyendo ahora mismo), False si solo tiene el canal abierto en segundo
    plano (ej. quedo con el microfono reservado pero sin usarlo). Lista
    vacia si no se puede determinar (pycaw/psutil no disponibles, sin
    microfono, sin permisos, etc.) - nunca lanza excepcion hacia afuera."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE and PSUTIL_AVAILABLE):
        return []
    try:
        _asegurar_com_inicializado()
        deviceEnumerator = _comtypes.CoCreateInstance(
            _CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, _comtypes.CLSCTX_INPROC_SERVER)
        procesos = {}
        ids_vistos = set()
        for role_val in (ERole.eCommunications.value, ERole.eMultimedia.value):
            try:
                dispositivo = deviceEnumerator.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, role_val)
                dev_id = dispositivo.GetId()
            except Exception:
                continue
            if dev_id in ids_vistos:
                continue
            ids_vistos.add(dev_id)
            try:
                interfaz = dispositivo.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None)
                manager = _cast_com(interfaz, _POINTER_com(IAudioSessionManager2))
                enumerador = manager.GetSessionEnumerator()
                cantidad = enumerador.GetCount()
            except Exception:
                continue
            for i in range(cantidad):
                try:
                    ctl = enumerador.GetSession(i)
                    if ctl is None:
                        continue
                    ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                    pid = ctl2.GetProcessId()
                    if not pid:
                        continue
                    activo = (int(ctl2.GetState()) == 1)  # AudioSessionStateActive
                except Exception:
                    continue
                if pid in procesos:
                    procesos[pid]["activo"] = procesos[pid]["activo"] or activo
                    continue
                try:
                    nombre = psutil.Process(pid).name()
                except Exception:
                    nombre = f"pid {pid}"
                procesos[pid] = {"pid": pid, "nombre": nombre, "activo": activo}
        return list(procesos.values())
    except Exception:
        return []


def proceso_objetivo_activo(cfg):
    nombre_proceso = cfg.get("proceso_monitoreado", "").strip()
    url_permitida = cfg.get("url_permitida", "").strip()
    if not nombre_proceso and not url_permitida:
        return True
    if nombre_proceso and PSUTIL_AVAILABLE:
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() == nombre_proceso.lower():
                    return True
            except Exception:
                continue
    if url_permitida and IS_WINDOWS:
        try:
            import win32gui
            encontrado = {"ok": False}
            def callback(hwnd, _):
                titulo = win32gui.GetWindowText(hwnd)
                if titulo and url_permitida.lower() in titulo.lower():
                    encontrado["ok"] = True
            win32gui.EnumWindows(callback, None)
            if encontrado["ok"]:
                return True
        except Exception:
            pass
    return False


# --- MonitorAudio (2472-2706) ---

class MonitorAudio:
    def __init__(self, cfg, on_estado_cambiado, on_tick_silencio,
                on_mute_cambiado=None, on_mute_tick=None,
                on_nivel_agente=None, on_nivel_cliente=None, on_procesos_mic=None):
        self.cfg = cfg
        self.on_estado_cambiado = on_estado_cambiado
        self.on_tick_silencio = on_tick_silencio
        self.on_mute_cambiado = on_mute_cambiado
        self.on_mute_tick = on_mute_tick
        self.on_nivel_agente = on_nivel_agente
        self.on_nivel_cliente = on_nivel_cliente
        self.on_procesos_mic = on_procesos_mic
        self._stop = threading.Event()
        self._pausado = threading.Event()
        self.segundos_silencio_bruto = 0.0
        self.en_silencio = False
        self.contando_activo = False
        self.en_mute = False
        self.segundos_mute = 0.0
        self.thread = None
        self.thread_audifono = None
        self._stop_audifono = threading.Event()
        # Nivel de salida (audifono/cliente) mas reciente, actualizado desde
        # su propio hilo (ver _loop_audifono) y leido sin bloqueo por _loop.
        self._ultimo_nivel_cliente = 0.0
        self._lock_nivel_cliente = threading.Lock()
        # Ventana en la que se ignora el nivel de salida (ver
        # silenciar_deteccion_cliente): el beep de alerta propio
        # (winsound.Beep) suena por el MISMO dispositivo de salida que este
        # monitor escucha en loopback para detectar al cliente - sin esto,
        # el propio beep se detecta como "el cliente volvio a hablar" y
        # cierra la alerta recien mostrada casi al instante.
        self._ignorar_cliente_hasta = 0.0
        # Cache de interfaces COM del microfono para el chequeo de mute, de
        # uso EXCLUSIVO del hilo de _loop (los objetos COM no se comparten
        # entre hilos) - ver microfono_esta_muteado().
        self._cache_endpoints_mute = {}

        # --- Fase 2: WebRTC VAD (voz/no-voz) como capa sobre el nivel ---
        # El umbral de nivel (sensibilidad) sigue siendo el pre-filtro de
        # silencio absoluto; si usar_vad y webrtcvad están, además se exige
        # que la señal sobre el umbral sea VOZ (no ruido). Si falta webrtcvad
        # o usar_vad es False, se cae al comportamiento por nivel de siempre.
        self._usar_vad = bool(self.cfg.get("usar_vad", True))
        self._vad_agente = None
        self._vad_cliente = None            # se crea en _abrir_stream_audifono (sabe el rate)
        self._canales_cliente = 1
        self._ultima_voz_cliente = None     # None = sin dato/sin VAD; True/False = decisión VAD
        if self._usar_vad and _vadmod is not None:
            self._vad_agente = _vadmod.VadVoz(
                agresividad=self.cfg.get("vad_agresividad", 3),
                ventana_ms=self.cfg.get("vad_ventana_ms", 400),
                ratio_activo=self.cfg.get("vad_ratio_agente", 0.65),
                rate_entrada=16000,          # el mic se captura a 16 kHz mono
            )

    def iniciar(self):
        self._stop.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self._stop_audifono.clear()
        self.thread_audifono = threading.Thread(target=self._loop_audifono, daemon=True)
        self.thread_audifono.start()

    def detener(self):
        self._stop.set()
        self._stop_audifono.set()

    def pausar(self, valor: bool):
        if valor:
            self._pausado.set()
        else:
            self._pausado.clear()

    def _nivel_cliente_actual(self):
        with self._lock_nivel_cliente:
            return self._ultimo_nivel_cliente

    def silenciar_deteccion_cliente(self, segundos=1.2):
        """Ignora el nivel de salida (cliente) durante 'segundos' - llamar
        justo antes de reproducir un sonido de alerta propio (ver
        _mostrar_popup/_reproducir_sonido en la app), para que ese mismo
        sonido no se autodetecte como "el cliente volvio a hablar"."""
        self._ignorar_cliente_hasta = time.monotonic() + segundos

    def _abrir_stream_audifono(self, bloque_seg):
        """Intenta abrir captura en loopback del dispositivo de salida por
        defecto (lo que se oye por el audifono), para detectar si el cliente
        esta hablando y asi evitar alertas de silencio innecesarias. sounddevice
        no soporta loopback WASAPI, por eso se usa PyAudioWPatch (fork de
        PyAudio hecho para esto) solo para este stream puntual - el resto del
        monitor sigue usando sounddevice normalmente. Devuelve None si no se
        puede (no es un problema - la deteccion de silencio sigue funcionando
        igual, solo sin esta mejora anti-falsos-positivos)."""
        if not (self.cfg.get("usar_deteccion_audifono", True) and PYAUDIO_WPATCH_AVAILABLE):
            return None
        try:
            pa = _pyaudio_wpatch.PyAudio()
            wasapi_info = pa.get_host_api_info_by_type(_pyaudio_wpatch.paWASAPI)
            salida = pa.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
            if not salida.get("isLoopbackDevice", False):
                for loopback in pa.get_loopback_device_info_generator():
                    if salida["name"] in loopback["name"]:
                        salida = loopback
                        break
                else:
                    pa.terminate()
                    return None
            samplerate = int(salida["defaultSampleRate"] or 48000)
            blocksize = int(samplerate * bloque_seg)
            self._canales_cliente = int(salida["maxInputChannels"]) or 1
            if self._usar_vad and _vadmod is not None:
                self._vad_cliente = _vadmod.VadVoz(
                    agresividad=self.cfg.get("vad_agresividad_cliente", 3),
                    ventana_ms=self.cfg.get("vad_ventana_ms", 400),
                    ratio_activo=self.cfg.get("vad_ratio_cliente", 0.6),
                    rate_entrada=samplerate,
                )
            stream = pa.open(format=_pyaudio_wpatch.paInt16, channels=salida["maxInputChannels"],
                             rate=samplerate, frames_per_buffer=blocksize,
                             input=True, input_device_index=salida["index"])
            return (pa, stream, blocksize)
        except Exception:
            _log_error("_abrir_stream_audifono")
            return None

    def _loop_audifono(self):
        """Hilo dedicado y totalmente independiente del hilo principal
        (_loop) para leer el audio de salida (lo que escucha el cliente por
        el audifono). La primera lectura de un stream de loopback WASAPI
        puede bloquearse hasta varios segundos (o mas) si el dispositivo de
        salida esta inactivo (nada sonando en ese instante) - si esa lectura
        compartiera el hilo del microfono, cualquier bloqueo ahi congelaria
        TAMBIEN la deteccion de silencio/mute y la onda de voz del agente.
        Por eso corre aparte y solo publica el ultimo nivel leido via
        _nivel_cliente_actual(), sin que el hilo principal espere por el."""
        bloque_seg = 0.1
        stream_audifono = self._abrir_stream_audifono(bloque_seg)
        if stream_audifono is None:
            return
        _pa_out, stream_out, blocksize_out = stream_audifono
        try:
            while not self._stop_audifono.is_set():
                if self._pausado.is_set():
                    time.sleep(0.3)
                    continue
                voz_cliente = None
                try:
                    data_out = stream_out.read(blocksize_out, exception_on_overflow=False)
                    muestras_out = np.frombuffer(data_out, dtype=np.int16).astype(np.float32) / 32768.0
                    nivel_salida = float(np.max(np.abs(muestras_out))) if muestras_out.size else 0.0
                    if self._vad_cliente is not None and muestras_out.size:
                        mono = muestras_out
                        if self._canales_cliente == 2 and muestras_out.size % 2 == 0:
                            mono = muestras_out.reshape(-1, 2).mean(axis=1)
                        voz_cliente = self._vad_cliente.hay_voz(mono)
                except Exception:
                    nivel_salida = 0.0
                    time.sleep(0.2)
                with self._lock_nivel_cliente:
                    self._ultimo_nivel_cliente = nivel_salida
                self._ultima_voz_cliente = voz_cliente
                if self.on_nivel_cliente:
                    self.on_nivel_cliente(nivel_salida)
        finally:
            try:
                stream_out.stop_stream()
                stream_out.close()
                _pa_out.terminate()
            except Exception:
                pass

    def _loop(self):
        # Bloque chico (0.1s = 10 lecturas/seg) para que el visualizador de
        # onda del agente se sienta en tiempo real; el chequeo de mute se
        # sigue limitando a ~1 vez por segundo via pasos_para_chequeo_mute
        # (no hace falta consultarlo mas seguido, y son llamadas COM mas
        # pesadas). El nivel de salida (cliente/audifono) NO se lee aqui -
        # lo publica _loop_audifono en su propio hilo (ver ese metodo) para
        # que un bloqueo ahi nunca congele este hilo.
        bloque_seg = 0.1
        pasos_para_chequeo_mute = 10  # ~1 vez por segundo (bloque_seg * 10)
        # Enumerar sesiones de audio + resolver cada PID con psutil es mas
        # costoso que solo leer el estado de mute, por eso corre mas lento
        # (~5s en vez de ~1s).
        pasos_para_chequeo_proceso_mic = 50
        contador_bloques = 0
        _asegurar_com_inicializado()
        try:
            with sd.InputStream(channels=1, samplerate=16000,
                                blocksize=int(16000 * bloque_seg), callback=None) as stream:
                while not self._stop.is_set():
                    if self._pausado.is_set():
                        time.sleep(0.3)
                        continue
                    data, _ = stream.read(int(16000 * bloque_seg))
                    muestras = data.astype(np.float32)
                    nivel = float(np.max(np.abs(muestras))) if muestras.size else 0.0
                    umbral = self.cfg.get("umbral_silencio", 0.012)
                    umbral_cliente = self.cfg.get("umbral_silencio_cliente", umbral)
                    gracia = self.cfg.get("tiempo_espera_inicio_conteo", 10)
                    if self.on_nivel_agente:
                        self.on_nivel_agente(nivel)

                    # Actividad del AGENTE: nivel sobre el umbral (pre-filtro de
                    # silencio absoluto) y, si hay VAD, que además sea VOZ (no
                    # ruido). Sin VAD, se cae al criterio por nivel de siempre.
                    voz_agente = None
                    if self._vad_agente is not None:
                        voz_agente = self._vad_agente.hay_voz(muestras.reshape(-1))
                    if voz_agente is None:
                        agente_activo = nivel >= umbral
                    else:
                        agente_activo = (nivel >= umbral) and voz_agente
                    agente_en_silencio = not agente_activo

                    nivel_salida = self._nivel_cliente_actual()
                    cliente_hablando = (nivel_salida >= umbral_cliente
                                        and time.monotonic() >= self._ignorar_cliente_hasta)
                    # Si hay VAD de cliente y dice que NO es voz (música de
                    # espera/IVR, tonos), no se cuenta como que el cliente habla.
                    if cliente_hablando and self._ultima_voz_cliente is False:
                        cliente_hablando = False

                    # Mute y silencio son dos estados excluyentes: un mic
                    # muteado siempre mide nivel ~0 (silencio de hardware), asi
                    # que sin este "not self.en_mute" se contarian/alertarian
                    # ambos a la vez. Mientras dure el mute, el bloque 'else'
                    # de abajo cierra cualquier conteo de silencio en curso
                    # (misma ruta que cuando se retoma el habla) y solo corre
                    # el conteo de mute (mas abajo, independiente).
                    if not self.en_mute and agente_en_silencio and not cliente_hablando:
                        if not self.en_silencio:
                            self.en_silencio = True
                            self.segundos_silencio_bruto = 0.0
                            self.contando_activo = False
                        self.segundos_silencio_bruto += bloque_seg
                        if not self.contando_activo and self.segundos_silencio_bruto >= gracia:
                            self.contando_activo = True
                        if self.contando_activo:
                            tiempo_contado = self.segundos_silencio_bruto - gracia
                            self.on_tick_silencio(tiempo_contado)
                    else:
                        if self.en_silencio:
                            self.en_silencio = False
                            tiempo_contado_final = (
                                max(0.0, self.segundos_silencio_bruto - gracia)
                                if self.contando_activo else 0.0
                            )
                            self.on_estado_cambiado(False, tiempo_contado_final)
                        self.segundos_silencio_bruto = 0.0
                        self.contando_activo = False

                    contador_bloques += 1
                    if contador_bloques % pasos_para_chequeo_mute == 0:
                        muteado = microfono_esta_muteado(cache_endpoints=self._cache_endpoints_mute)
                        if muteado is True:
                            if not self.en_mute:
                                self.en_mute = True
                                self.segundos_mute = 0.0
                                if self.on_mute_cambiado:
                                    self.on_mute_cambiado(True, 0.0)
                            self.segundos_mute += bloque_seg * pasos_para_chequeo_mute
                            if self.on_mute_tick:
                                self.on_mute_tick(self.segundos_mute)
                        elif muteado is False and self.en_mute:
                            self.en_mute = False
                            if self.on_mute_cambiado:
                                self.on_mute_cambiado(False, self.segundos_mute)
                            self.segundos_mute = 0.0

                    if self.on_procesos_mic and contador_bloques % pasos_para_chequeo_proceso_mic == 0:
                        self.on_procesos_mic(procesos_usando_microfono())
        except Exception as e:
            print("Error en monitor de audio:", e)
            _log_error("_loop")
        finally:
            self._cache_endpoints_mute.clear()
            if PYCAW_AVAILABLE:
                tid = threading.get_ident()
                if tid in _HILOS_COM_INICIALIZADOS:
                    try:
                        _comtypes.CoUninitialize()
                    except Exception:
                        pass
                    _HILOS_COM_INICIALIZADOS.discard(tid)
