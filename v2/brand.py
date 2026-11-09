"""
Identidad visual — MDY Call Reminder v2.

Porta del proyecto original los íconos (Tabler Icons) y el isotipo animado
(ecualizador de 5 barras) de la pantalla de carga, renderizados con PIL. Todo
es opcional: si falta Pillow o la fuente de íconos, las funciones devuelven
None y el llamador cae a texto/fallback sin romperse.
"""

import math
import os

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL_OK = True
except Exception:
    _PIL_OK = False

try:
    from PIL import ImageTk      # requiere Tcl/Tk; solo para las versiones _tk
    _TK_OK = True
except Exception:
    _TK_OK = False

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_RUTA_ICONOS = os.path.join(_DIR, "tabler-icons.ttf")

# Paleta de marca (subconjunto del Call Reminder original).
COLORS = {
    "jade": "#188A5C",
    "jade_light": "#2FA876",
    "jade_dark": "#0D5A3C",
    "on_accent": "#FFFFFF",
    "splash_sub": "#C7E4D3",
    "splash_hint": "#8FBFA4",
}

_CACHE_PIL = {}
_CACHE_TK = {}


def disponible():
    return _PIL_OK


def _mezclar(hex1, hex2, factor):
    def _rgb(h):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    r1, g1, b1 = _rgb(hex1)
    r2, g2, b2 = _rgb(hex2)
    factor = max(0.0, min(1.0, factor))
    r = round(r1 + (r2 - r1) * factor)
    g = round(g1 + (g2 - g1) * factor)
    b = round(b1 + (b2 - b1) * factor)
    return f"#{r:02X}{g:02X}{b:02X}"


def icono_pil(tipo, color, tam):
    """Ícono como imagen PIL, dibujado a 4x y reducido con LANCZOS (antialiasing).
    Mismas formas que el Call Reminder original (su fallback a mano con PIL), sin
    depender de la fuente de íconos. None si no hay PIL o el tipo no se conoce."""
    if not _PIL_OK:
        return None
    clave = (tipo, color, tam)
    if clave in _CACHE_PIL:
        return _CACHE_PIL[clave]
    esc = 4
    S = int(tam * esc)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cy = S / 2
    r = S / 2 * 0.78
    w = max(3, int(S * 0.09))
    if tipo == "settings":
        d.ellipse([cx - r * 0.4, cy - r * 0.4, cx + r * 0.4, cy + r * 0.4], outline=color, width=w)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            d.line([(cx + r * 0.55 * math.cos(rad), cy + r * 0.55 * math.sin(rad)),
                    (cx + r * 0.95 * math.cos(rad), cy + r * 0.95 * math.sin(rad))], fill=color, width=w)
    elif tipo == "mic":
        d.rounded_rectangle([cx - r * 0.35, cy - r * 0.95, cx + r * 0.35, cy + r * 0.15],
                            radius=S * 0.05, outline=color, width=w)
        d.arc([cx - r * 0.65, cy - r * 0.3, cx + r * 0.65, cy + r * 0.55], 0, 180, fill=color, width=w)
        d.line([(cx, cy + r * 0.55), (cx, cy + r * 0.95)], fill=color, width=w)
        d.line([(cx - r * 0.35, cy + r * 0.95), (cx + r * 0.35, cy + r * 0.95)], fill=color, width=w)
    elif tipo == "lock":
        d.rounded_rectangle([cx - r * 0.75, cy - r * 0.05, cx + r * 0.75, cy + r * 0.85],
                            radius=S * 0.03, outline=color, width=w)
        d.arc([cx - r * 0.45, cy - r * 0.95, cx + r * 0.45, cy + r * 0.05], 180, 360, fill=color, width=w)
    elif tipo == "bell":
        d.arc([cx - r * 0.75, cy - r * 0.85, cx + r * 0.75, cy + r * 0.35], 180, 360, fill=color, width=w)
        d.line([(cx - r * 0.75, cy - r * 0.25), (cx - r * 0.9, cy + r * 0.35), (cx + r * 0.9, cy + r * 0.35),
                (cx + r * 0.75, cy - r * 0.25)], fill=color, width=w, joint="curve")
        d.ellipse([cx - r * 0.2, cy + r * 0.42, cx + r * 0.2, cy + r * 0.78], fill=color)
    elif tipo == "phone":
        d.rounded_rectangle([cx - r * 0.42, cy - r * 0.9, cx + r * 0.42, cy + r * 0.9],
                            radius=S * 0.035, outline=color, width=w)
        d.ellipse([cx - r * 0.12, cy + r * 0.6, cx + r * 0.12, cy + r * 0.76], fill=color)
    elif tipo == "refresh":
        d.arc([cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8], 30, 300, fill=color, width=w)
        d.polygon([(cx + r * 0.6, cy - r * 0.78), (cx + r * 1.0, cy - r * 0.4), (cx + r * 0.28, cy - r * 0.42)], fill=color)
    elif tipo == "clock":
        d.ellipse([cx - r * 0.9, cy - r * 0.9, cx + r * 0.9, cy + r * 0.9], outline=color, width=w)
        d.line([(cx, cy), (cx, cy - r * 0.5)], fill=color, width=w)
        d.line([(cx, cy), (cx + r * 0.4, cy + r * 0.15)], fill=color, width=w)
    else:
        d.ellipse([cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5], fill=color)
    img = img.resize((tam, tam), Image.LANCZOS)
    _CACHE_PIL[clave] = img
    return img


def icono_tk(tipo, color, tam):
    """Ícono como ImageTk.PhotoImage (cacheado). Requiere un Tk vivo."""
    if not (_PIL_OK and _TK_OK):
        return None
    clave = (tipo, color, tam)
    if clave in _CACHE_TK:
        return _CACHE_TK[clave]
    img = icono_pil(tipo, color, tam)
    if img is None:
        return None
    try:
        tkimg = ImageTk.PhotoImage(img)
    except Exception:
        return None
    _CACHE_TK[clave] = tkimg   # se conserva para que no lo recolecte el GC
    return tkimg


def isotipo_carga(fases, tam=120):
    """Isotipo de la pantalla de carga: ecualizador de 5 barras (imagen PIL).
    'fases' = 5 valores 0..1 con la altura relativa de cada barra."""
    if not _PIL_OK:
        return None
    esc = 3
    S = tam * esc
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(S * 0.233),
        fill=_mezclar(COLORS["jade_dark"], "#FFFFFF", 0.08),
        outline=_mezclar(COLORS["jade_dark"], "#FFFFFF", 0.12),
        width=max(1, int(S * 0.006)),
    )
    tenue = _mezclar(COLORS["jade_dark"], "#FFFFFF", 0.45)
    colores = [tenue, COLORS["jade_light"], "#FFFFFF", COLORS["jade_light"], tenue]
    n = len(colores)
    barra_ancho = S * 0.052
    espacio = S * 0.047
    alto_max = S * 0.367
    ancho_total = n * barra_ancho + (n - 1) * espacio
    x0 = (S - ancho_total) / 2
    cy = S / 2
    for i, (color, fase) in enumerate(zip(colores, fases)):
        alto = max(barra_ancho, alto_max * fase)
        x1 = x0 + i * (barra_ancho + espacio)
        d.rounded_rectangle([x1, cy - alto / 2, x1 + barra_ancho, cy + alto / 2],
                            radius=barra_ancho / 2, fill=color)
    return img.resize((tam, tam), Image.LANCZOS)


def isotipo_carga_tk(fases, tam=120):
    if not _TK_OK:
        return None
    img = isotipo_carga(fases, tam)
    if img is None:
        return None
    try:
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


def fase_eq(t, delay, periodo=1.3):
    """Altura relativa (0.45..1.0) de una barra del ecualizador (keyframe
    eqPulse del mockup: coseno suave con desfase por barra)."""
    fase = ((t - delay) % periodo) / periodo
    return 0.45 + 0.55 * (0.5 - 0.5 * math.cos(2 * math.pi * fase))


def fase_dot(t, delay, periodo=1.2):
    """Opacidad relativa (0.25..1.0) de un punto de 'Iniciando...'."""
    fase = ((t - delay) % periodo) / periodo
    return 0.25 + 0.75 * (0.5 - 0.5 * math.cos(2 * math.pi * fase))


def color_dot(factor):
    return _mezclar(COLORS["jade_dark"], COLORS["splash_sub"], factor)
