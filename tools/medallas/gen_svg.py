"""Genera los SVG de las medallas MDY (256x256, sin texto: los nombres van en la UI)."""
import math, os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "svg")
os.makedirs(OUT, exist_ok=True)

METAL = {
    "bronce": ("#FFE0C2", "#E3A06A", "#9C5527", "#6B3415"),
    "plata":  ("#FFFFFF", "#D9E1E8", "#8E9BA8", "#55606B"),
    "oro":    ("#FFF7C2", "#F7C948", "#C98A00", "#7A5200"),
    "verde":  ("#E6FFF1", "#7FD1A8", "#188A5C", "#0B4D32"),
}
# cara (claro, medio, oscuro) y cinta (a, b)
TEMA = {
    "fuego":  (("#FFB26B", "#F2701F", "#B83A08"), ("#E8590C", "#9A3412")),
    "rayo":   (("#8FB5FF", "#3767E8", "#1A3399"), ("#1D4ED8", "#0F2A80")),
    "corona": (("#B98CFF", "#7A3FE0", "#3F1A8F"), ("#7C3AED", "#4C1D95")),
    "uno":    (("#FFE38A", "#F2B21B", "#A86A00"), ("#188A5C", "#0B4D32")),
    "subida": (("#7FE3B4", "#1FAA6B", "#0B5E3A"), ("#188A5C", "#0B4D32")),
    "leyenda":(("#2A2A35", "#14141C", "#000000"), ("#C98A00", "#7A5200")),
}

ICON = {
    "fuego": '<path d="M128 62c8 22 34 36 34 70a34 34 0 0 1-68 0c0-14 6-24 14-31 1 12 8 18 16 18-4-22 1-40 4-57z" fill="#FFFFFF"/>'
             '<path d="M128 120c4 10 14 16 14 30a14 14 0 0 1-28 0c0-8 6-14 9-18 1 5 3 7 5 7-1-8 0-13 0-19z" fill="{c}"/>',
    "rayo": '<path d="M140 58 92 136h32l-12 62 52-86h-34z" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="4" stroke-linejoin="round"/>',
    "corona": '<path d="M78 158 70 96l30 26 28-44 28 44 30-26-8 62z" fill="#FFFFFF"/><rect x="78" y="164" width="100" height="12" rx="4" fill="#FFFFFF"/>'
              '<circle cx="70" cy="92" r="7" fill="#FFFFFF"/><circle cx="128" cy="74" r="8" fill="#FFFFFF"/><circle cx="186" cy="92" r="7" fill="#FFFFFF"/>',
    "uno": '<path d="M116 82h22v92h20v14H96v-14h20v-66l-18 10-6-12z" fill="#FFFFFF"/>',
    "subida": '<path d="M70 168l36-38 24 22 38-46" fill="none" stroke="#FFFFFF" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>'
              '<path d="M150 92h32v32z" fill="#FFFFFF"/>',
    "leyenda": '<path d="M128 70l16 34 37 4-28 25 8 37-33-19-33 19 8-37-28-25 37-4z" fill="url(#oroIcon)"/>',
}


def estrella(cx, cy, r, color):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(f"{cx + rr * math.cos(a):.1f},{cy + rr * math.sin(a):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{color}" stroke="#00000033" stroke-width="1"/>'


def poligono_estrellado(cx, cy, r_out, r_in, puntas):
    pts = []
    for i in range(puntas * 2):
        a = -math.pi / 2 + i * math.pi / puntas
        rr = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + rr * math.cos(a):.1f},{cy + rr * math.sin(a):.1f}")
    return " ".join(pts)


def hexagono(cx, cy, r):
    return " ".join(f"{cx + r * math.cos(math.pi / 6 + i * math.pi / 3):.1f},{cy + r * math.sin(math.pi / 6 + i * math.pi / 3):.1f}" for i in range(6))


def laurel(lado, color):
    s = -1 if lado == "izq" else 1
    R, cy0 = 108, 136
    a0, a1 = (100, 205) if s == -1 else (80, -25)
    tallo_pts = []
    hojas = []
    n = 7
    for i in range(n):
        a = math.radians(a0 + (a1 - a0) * i / (n - 1))
        cx, cy = 128 + R * math.cos(a), cy0 + R * math.sin(a)
        tallo_pts.append((cx, cy))
        tang = math.degrees(a) + (90 if s == -1 else -90)
        for lado_h in (-1, 1):
            off = math.radians(math.degrees(a)) 
            hx = cx + lado_h * 9 * math.cos(a)
            hy = cy + lado_h * 9 * math.sin(a)
            hojas.append(f'<ellipse cx="{hx:.1f}" cy="{hy:.1f}" rx="6" ry="13" transform="rotate({tang + lado_h * 35:.1f} {hx:.1f} {hy:.1f})" fill="{color}" stroke="#00000030" stroke-width="1"/>')
    d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in tallo_pts)
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round"/>' + "".join(hojas)


def medalla(nombre, tema, metal, forma="circulo", estrellas=0, laurel_on=False):
    cara, cinta = TEMA[tema]
    m = METAL[metal]
    defs = f'''<defs>
<linearGradient id="metal" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{m[0]}"/><stop offset=".35" stop-color="{m[1]}"/><stop offset=".7" stop-color="{m[2]}"/><stop offset="1" stop-color="{m[3]}"/></linearGradient>
<linearGradient id="metal2" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{m[0]}"/><stop offset=".5" stop-color="{m[2]}"/><stop offset="1" stop-color="{m[1]}"/></linearGradient>
<radialGradient id="cara" cx=".38" cy=".32" r=".8"><stop offset="0" stop-color="{cara[0]}"/><stop offset=".55" stop-color="{cara[1]}"/><stop offset="1" stop-color="{cara[2]}"/></radialGradient>
<linearGradient id="brillo" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".55"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></linearGradient>
<linearGradient id="oroIcon" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFF7C2"/><stop offset=".5" stop-color="#F7C948"/><stop offset="1" stop-color="#C98A00"/></linearGradient>
<filter id="sombra" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="4" flood-color="#000" flood-opacity=".35"/></filter>
</defs>'''
    # cintas (detrás)
    cintas = (f'<path d="M92 18h34l-6 104-30-14z" fill="{cinta[0]}"/><path d="M104 18h10l-4 96-8-3z" fill="{cinta[1]}" opacity=".6"/>'
              f'<path d="M130 18h34l-2 90-30 14z" fill="{cinta[0]}"/><path d="M142 18h10l2 92-8 3z" fill="{cinta[1]}" opacity=".6"/>')
    cx, cy = 128, 136
    if forma == "estrella":
        borde = f'<polygon points="{poligono_estrellado(cx, cy, 100, 86, 16)}" fill="url(#metal)" filter="url(#sombra)"/>'
        aro = f'<circle cx="{cx}" cy="{cy}" r="78" fill="url(#metal2)"/>'
        r_cara = 68
    elif forma == "hexagono":
        borde = f'<polygon points="{hexagono(cx, cy, 98)}" fill="url(#metal)" filter="url(#sombra)"/>'
        aro = f'<polygon points="{hexagono(cx, cy, 84)}" fill="url(#metal2)"/>'
        r_cara = None
    else:
        borde = f'<circle cx="{cx}" cy="{cy}" r="92" fill="url(#metal)" filter="url(#sombra)"/>'
        aro = f'<circle cx="{cx}" cy="{cy}" r="80" fill="url(#metal2)"/>'
        r_cara = 72
    if r_cara:
        cara_el = f'<circle cx="{cx}" cy="{cy}" r="{r_cara}" fill="url(#cara)"/>'
        brillo = f'<ellipse cx="{cx}" cy="{cy - r_cara * .45}" rx="{r_cara * .78}" ry="{r_cara * .48}" fill="url(#brillo)"/>'
    else:
        cara_el = f'<polygon points="{hexagono(cx, cy, 74)}" fill="url(#cara)"/>'
        brillo = f'<ellipse cx="{cx}" cy="{cy - 34}" rx="56" ry="32" fill="url(#brillo)"/>'
    lau = (laurel("izq", m[1]) + laurel("der", m[1])) if laurel_on else ""
    icono = f'<g transform="translate(0 {cy - 128}) translate(128 128) scale(.78) translate(-128 -128)" filter="url(#sombra)">{ICON[tema].format(c=cara[1])}</g>'
    st = ""
    if estrellas:
        sep = 26
        x0 = cx - sep * (estrellas - 1) / 2
        st = "".join(estrella(x0 + i * sep, cy + 88 + abs(i - (estrellas - 1) / 2) * -5, 12, m[0]) for i in range(estrellas))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">{defs}'
           f'{cintas}{lau}{borde}{aro}{cara_el}{brillo}{icono}{st}</svg>')
    with open(os.path.join(OUT, f"{nombre}.svg"), "w", encoding="utf-8") as f:
        f.write(svg)


MEDALLAS = [
    # id, tema, metal, forma, estrellas, laurel
    ("tnps_chispa", "fuego", "bronce", "circulo", 1, False),
    ("tnps_llama", "fuego", "plata", "circulo", 2, False),
    ("tnps_corazon_fuego", "fuego", "oro", "estrella", 3, True),
    ("tmg_agil", "rayo", "bronce", "circulo", 1, False),
    ("tmg_relampago", "rayo", "plata", "circulo", 2, False),
    ("tmg_maestro_tiempo", "rayo", "oro", "estrella", 3, True),
    ("doble_corona", "corona", "oro", "hexagono", 2, False),
    ("numero_uno", "uno", "oro", "estrella", 0, True),
    ("remontada", "subida", "plata", "hexagono", 0, False),
    ("leyenda_mdy", "leyenda", "oro", "estrella", 3, True),
]

if __name__ == "__main__":
    for args in MEDALLAS:
        medalla(*args)
    print("ok", len(MEDALLAS))
