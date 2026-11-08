"""
Capa opcional de WebRTC VAD — MDY Call Reminder v2 (fase 2).

Convierte bloques de audio en una decisión de "¿hay voz ahora?" usando WebRTC
VAD a 16 kHz con una ventana deslizante (ratio de frames con voz), igual que el
binario MonitorLlamada v2.0. Decide **voz vs. no-voz**, casi independiente del
volumen, para complementar el umbral de nivel (sensibilidad) que actúa como
pre-filtro de silencio absoluto.

Si `webrtcvad` no está instalado, `VadVoz.disponible` es False y `hay_voz()`
devuelve None, de modo que el llamador cae a su detección por nivel de siempre.

No guarda audio: enmarca, decide y descarta.
"""

import collections

import numpy as np

try:
    import webrtcvad
    WEBRTCVAD_AVAILABLE = True
except Exception:
    WEBRTCVAD_AVAILABLE = False

VAD_SAMPLE_RATE = 16000                                   # WebRTC VAD: 8/16/32/48 kHz
VAD_FRAME_MS = 30                                         # 10/20/30 ms
VAD_FRAME_SAMPLES = int(VAD_SAMPLE_RATE * VAD_FRAME_MS / 1000)   # 480
VAD_FRAME_BYTES = VAD_FRAME_SAMPLES * 2                   # int16 = 2 bytes


class VadVoz:
    """Decisor voz/no-voz sobre un flujo mono float32 en [-1, 1].

    Resamplea a 16 kHz si hace falta, enmarca a 30 ms y mantiene un anillo de
    la última ventana; `hay_voz()` devuelve True/False según el ratio de frames
    con voz, o None si aún no hay frames o si webrtcvad no está disponible.
    """

    def __init__(self, agresividad=3, ventana_ms=400, ratio_activo=0.65,
                 rate_entrada=16000):
        self.disponible = WEBRTCVAD_AVAILABLE
        self.ratio_activo = ratio_activo
        self.rate_entrada = rate_entrada
        self._resample = rate_entrada != VAD_SAMPLE_RATE
        self._buffer = b""
        self._ring = collections.deque(maxlen=max(1, int(ventana_ms / VAD_FRAME_MS)))
        if self.disponible:
            try:
                self._vad = webrtcvad.Vad(agresividad)
            except Exception:
                self.disponible = False

    def hay_voz(self, muestras_float32):
        """muestras_float32: np.ndarray mono float32 en [-1,1] al rate_entrada.
        Devuelve True/False (voz en la ventana) o None si no se puede decidir
        todavía (sin frames) o si webrtcvad no está."""
        if not self.disponible:
            return None
        arr = muestras_float32
        if arr is None or len(arr) == 0:
            return (sum(self._ring) / len(self._ring)) >= self.ratio_activo if self._ring else None
        if self._resample:
            ratio = VAD_SAMPLE_RATE / self.rate_entrada
            new_len = max(1, int(len(arr) * ratio))
            indices = np.linspace(0, len(arr) - 1, new_len)
            arr = np.interp(indices, np.arange(len(arr)), arr)
        pcm16 = (np.clip(arr, -1.0, 1.0) * 32767).astype(np.int16)
        self._buffer += pcm16.tobytes()
        while len(self._buffer) >= VAD_FRAME_BYTES:
            frame = self._buffer[:VAD_FRAME_BYTES]
            self._buffer = self._buffer[VAD_FRAME_BYTES:]
            try:
                self._ring.append(self._vad.is_speech(frame, VAD_SAMPLE_RATE))
            except Exception:
                self._ring.append(False)
        if not self._ring:
            return None
        return (sum(self._ring) / len(self._ring)) >= self.ratio_activo
