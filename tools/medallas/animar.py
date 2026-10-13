"""Genera, para cada medalla:
  <id>.png              256x256, estatica
  <id>_bloqueada.png    256x256, gris + candado
  <id>_brillo.png       tira horizontal de 24 cuadros de 128x128 (bucle en reposo)
  <id>_desbloqueo.png   tira horizontal de 30 cuadros de 192x192 (una vez)
  preview/<id>_*.webp   animaciones para ver en el navegador
"""
import math, os, random
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

D = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(D, "png")
OUT = os.path.join(D, "assets_medallas")
PRE = os.path.join(D, "preview")
os.makedirs(OUT, exist_ok=True)
os.makedirs(PRE, exist_ok=True)

BRILLO_N, BRILLO_PX = 24, 128
DESB_N, DESB_PX = 30, 192
COLOR_CHISPA = {"tnps": (255, 150, 60), "tmg": (110, 160, 255)}


def cargar(nombre, px):
    im = Image.open(os.path.join(SRC, f"{nombre}_512.png")).convert("RGBA")
    return im.resize((px, px), Image.LANCZOS)


def brillo(base, t):
    """t en [0,1): el destello cruza en la primera mitad del ciclo, luego reposa."""
    w, h = base.size
    out = base.copy()
    fase = t / 0.6
    if fase < 1:
        banda = Image.new("L", (w * 3, h * 3), 0)
        dr = ImageDraw.Draw(banda)
        cx = int(w + (-0.35 + 1.7 * fase) * w)
        ancho = w * 3 // 7
        dr.rectangle([cx - ancho // 2, 0, cx + ancho // 2, h * 3], fill=170)
        dr.rectangle([cx - ancho // 6, 0, cx + ancho // 6, h * 3], fill=230)
        banda = banda.filter(ImageFilter.GaussianBlur(w * 3 // 40)).rotate(-28, resample=Image.BICUBIC)
        banda = banda.crop((w, h, w * 2, h * 2))
        mascara = Image.composite(banda, Image.new("L", (w, h), 0), base.split()[3])
        blanco = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        blanco.putalpha(mascara.point(lambda v: int(v * 0.75)))
        out = Image.alpha_composite(out, blanco)
    # pulso de luz suave alrededor
    pulso = 0.5 + 0.5 * math.sin(t * 2 * math.pi)
    halo = base.split()[3].filter(ImageFilter.GaussianBlur(w // 14)).point(lambda v: int(v * 0.35 * pulso))
    glow = Image.new("RGBA", (w, h), (255, 230, 150, 0))
    glow.putalpha(halo)
    fondo = Image.alpha_composite(Image.new("RGBA", (w, h), (0, 0, 0, 0)), glow)
    return Image.alpha_composite(fondo, out)


def ease_out_back(x, s=1.9):
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def desbloqueo(base, i, n, color, semilla):
    rnd = random.Random(semilla)
    W = DESB_PX
    lienzo = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    t = i / (n - 1)
    # 1) rayos que giran y se desvanecen
    if 0.15 < t < 0.95:
        k = (t - 0.15) / 0.8
        rayos = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        dr = ImageDraw.Draw(rayos)
        alfa = int(150 * math.sin(math.pi * k))
        rot = k * 40
        for r in range(12):
            a = math.radians(rot + r * 30)
            a1, a2 = a - math.radians(5), a + math.radians(5)
            L = W * 0.7
            dr.polygon([(W / 2, W / 2), (W / 2 + L * math.cos(a1), W / 2 + L * math.sin(a1)),
                        (W / 2 + L * math.cos(a2), W / 2 + L * math.sin(a2))], fill=(255, 225, 140, alfa))
        rayos = rayos.filter(ImageFilter.GaussianBlur(3))
        lienzo = Image.alpha_composite(lienzo, rayos)
    # 2) medalla con rebote (escala) y leve giro
    k = min(1.0, t / 0.45)
    esc = max(0.05, ease_out_back(k)) * 0.78
    giro = (1 - k) * -25 + math.sin(k * math.pi * 2) * 6 * (1 - k)
    px = max(2, int(W * esc))
    m = base.resize((px, px), Image.LANCZOS).rotate(giro, resample=Image.BICUBIC)
    if t < 0.12:
        m.putalpha(m.split()[3].point(lambda v: int(v * t / 0.12)))
    lienzo.alpha_composite(m, ((W - px) // 2, (W - px) // 2))
    # destello blanco al aterrizar
    if 0.35 < t < 0.6:
        f = 1 - abs(t - 0.45) / 0.15
        flash = Image.new("RGBA", (W, W), (255, 255, 255, 0))
        flash.putalpha(m.split()[3].resize((px, px)).point(lambda v: int(v * 0.6 * max(0, f))) if False else Image.new("L", (W, W), 0))
        dr = ImageDraw.Draw(flash)
        r = int(W * 0.42 * (0.6 + 0.4 * f))
        dr.ellipse([W / 2 - r, W / 2 - r, W / 2 + r, W / 2 + r], fill=(255, 255, 255, int(90 * max(0, f))))
        flash = flash.filter(ImageFilter.GaussianBlur(12))
        lienzo = Image.alpha_composite(lienzo, flash)
    # 3) chispas que salen disparadas
    if t > 0.3:
        k = (t - 0.3) / 0.7
        dr = ImageDraw.Draw(lienzo)
        for c in range(22):
            ang = rnd.uniform(0, 2 * math.pi)
            vel = rnd.uniform(0.28, 0.5)
            dist = W * 0.3 + W * vel * 0.7 * (1 - (1 - k) ** 2)
            x = W / 2 + dist * math.cos(ang)
            y = W / 2 + dist * math.sin(ang) + (k ** 2) * 18
            tam = rnd.uniform(2, 5) * (1 - k * 0.7)
            col = color if c % 3 else (255, 235, 150)
            a = int(255 * (1 - k))
            dr.ellipse([x - tam, y - tam, x + tam, y + tam], fill=col + (a,))
    return lienzo


def bloqueada(base):
    g = ImageEnhance.Color(base).enhance(0.0)
    g = ImageEnhance.Brightness(g).enhance(1.25)
    a = g.split()[3].point(lambda v: int(v * 0.55))
    g.putalpha(a)
    w, h = g.size
    dr = ImageDraw.Draw(g)
    cx, cy, s = w / 2, h * 0.56, w / 256
    dr.rounded_rectangle([cx - 30 * s, cy - 6 * s, cx + 30 * s, cy + 38 * s], radius=8 * s, fill=(70, 90, 80, 235))
    dr.arc([cx - 20 * s, cy - 34 * s, cx + 20 * s, cy + 6 * s], 180, 360, fill=(70, 90, 80, 235), width=int(9 * s))
    dr.rectangle([cx - 20 * s, cy - 15 * s, cx - 11 * s, cy - 4 * s], fill=(70, 90, 80, 235))
    dr.rectangle([cx + 11 * s, cy - 15 * s, cx + 20 * s, cy - 4 * s], fill=(70, 90, 80, 235))
    dr.ellipse([cx - 6 * s, cy + 8 * s, cx + 6 * s, cy + 20 * s], fill=(235, 240, 237, 255))
    return g


def tira(cuadros):
    w, h = cuadros[0].size
    t = Image.new("RGBA", (w * len(cuadros), h), (0, 0, 0, 0))
    for i, c in enumerate(cuadros):
        t.alpha_composite(c, (i * w, 0))
    return t


if __name__ == "__main__":
    ids = sorted(f[:-8] for f in os.listdir(SRC) if f.endswith("_512.png"))
    for n, mid in enumerate(ids):
        b256 = cargar(mid, 256)
        bdes = cargar(mid, DESB_PX)
        b128 = cargar(mid, BRILLO_PX)
        b256.save(os.path.join(OUT, f"{mid}.png"), optimize=True)
        bloqueada(b256).save(os.path.join(OUT, f"{mid}_bloqueada.png"), optimize=True)
        br = [brillo(b128, i / BRILLO_N) for i in range(BRILLO_N)]
        tira(br).quantize(256, method=Image.Quantize.FASTOCTREE).save(os.path.join(OUT, f"{mid}_brillo.png"), optimize=True)
        col = COLOR_CHISPA["tmg"] if mid.startswith("tmg") else COLOR_CHISPA["tnps"]
        de = [desbloqueo(bdes, i, DESB_N, col, n) for i in range(DESB_N)]
        tira(de).quantize(256, method=Image.Quantize.FASTOCTREE).save(os.path.join(OUT, f"{mid}_desbloqueo.png"), optimize=True)
        br[0].save(os.path.join(PRE, f"{mid}_brillo.webp"), save_all=True, append_images=br[1:], duration=60, loop=0, lossless=True)
        de[0].save(os.path.join(PRE, f"{mid}_desbloqueo.webp"), save_all=True, append_images=de[1:] + [de[-1]] * 20, duration=40, loop=0, lossless=True)
        print("ok", mid)
