"""
Enaap — mascota animada de MDY Call Reminder v2.

Una "masita" rosa de esquinas muy redondeadas, con diadema de call center y ojos
en barra vertical ("I I"). No tiene boca: toda la emoción va en los ojos y las
cejas. El cuerpo vira de rosa a ámbar/rojo según el tiempo de silencio/mute, y se
puede interactuar con el clic:

  - clic izquierdo  -> caricia  (ojos ^ ^, saltito feliz)
  - clic derecho    -> golpe    (se marea; golpes seguidos = más mareo)

Se dibuja con Pillow (gradientes y bordes suaves) y se muestra como imagen dentro
del pill. Si Pillow no estuviera disponible, cae a un dibujo simple con Canvas.
"""

import math
import random
import tkinter as tk

try:
    from PIL import Image, ImageDraw, ImageTk, ImageFilter
    _PIL = True
except Exception:   # pragma: no cover
    _PIL = False


# --- Paleta propia de la mascota (independiente del tema de la app) ----------
BASE    = (240, 185, 200)   # rosa pálido  #F0B9C8
WARN    = (198, 130,  30)   # ámbar        #C6821E
DANGER  = (192,  67,  60)   # rojo         #C0433C
OJO     = ( 58,  42,  50)   # ojos         #3A2A32
DIADEMA = ( 42,  58,  68)   # diadema      #2A3A44
DIAD_HI = ( 92, 110, 120)


def _lerp(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(round(a[i] + (b[i] - a[i]) * f)) for i in range(3))


def _light(c, f):
    return tuple(int(round(v + (255 - v) * f)) for v in c)


def _dark(c, f):
    return tuple(int(round(v * (1 - f))) for v in c)


class Mascota:
    def __init__(self, parent, pal, tam=32, con_diadema=True):
        self.pal = pal
        self.tam = tam
        self.con_diadema = con_diadema
        self.bg = pal.get("card", "#FFFFFF")
        self.SS = 4                      # supersampling para bordes suaves
        self.WK = tam * self.SS

        # Estado de animación
        self.agit = 0.0
        self._agit_prev = 0.0
        self.t = 0
        self.blink = 0
        self.blink_max = 2
        self.next_blink = random.randint(40, 90)
        self.squish = 0.0
        self.dizzy = 0.0
        self.jump = 0.0
        self.react = None                # 'caricia' | 'golpe' | 'feliz'
        self.react_fin = 0
        self.enojado = False             # se enciende cuando el mic está muteado
        self.triste = False              # se enciende en silencio crítico (llora)
        self.look = [0.0, 0.0]
        self._golpes = []
        self._img = None                 # referencia viva al PhotoImage

        if _PIL:
            self.widget = tk.Label(parent, bd=0, highlightthickness=0, bg=self.bg,
                                   cursor="hand2")
        else:
            self.widget = tk.Canvas(parent, width=tam, height=tam, bd=0,
                                    highlightthickness=0, bg=self.bg, cursor="hand2")
        self.widget.bind("<Button-1>", lambda e: self._reaccion("caricia"))
        self.widget.bind("<Button-3>", lambda e: self._reaccion("golpe"))

    # --- API usada por el topbar --------------------------------------------
    def pack(self, **kw):
        self.widget.pack(**kw)

    def _reaccion(self, tipo):
        self.react = tipo
        self.react_fin = self.t + 12
        if tipo == "caricia":
            self.squish = 1.0
            self.jump = 1.0
        elif tipo == "golpe":
            self.dizzy = min(1.0, self.dizzy + 0.6)
            self._golpes.append(self.t)
            self._golpes = [g for g in self._golpes if self.t - g < 12]
            if len(self._golpes) >= 3:
                self.dizzy = 1.0

    def actualizar(self, agit, muteado=False, triste=False):
        """Avanza un fotograma. `agit` 0..1; `muteado` enciende el enojo;
        `triste` lo pone a llorar (silencio crítico)."""
        self.enojado = bool(muteado)
        self.triste = bool(triste) and not bool(muteado)
        # saltito feliz cuando el agente retoma la llamada (cae de alto a casi 0)
        if self._agit_prev > 0.5 and agit < 0.12 and not muteado:
            self.react = "feliz"
            self.react_fin = self.t + 12
            self.jump = 1.0
        self._agit_prev = agit
        self.agit = max(0.0, min(1.0, agit))
        self.t += 1

        # seguir el cursor (sutil)
        try:
            w = self.widget
            if w.winfo_width() > 1:
                px, py = w.winfo_pointerxy()
                cx = w.winfo_rootx() + w.winfo_width() / 2
                cy = w.winfo_rooty() + w.winfo_height() * 0.46
                tx = max(-1.0, min(1.0, (px - cx) / (w.winfo_width())))
                ty = max(-1.0, min(1.0, (py - cy) / (w.winfo_height())))
                # solo si el cursor está razonablemente cerca
                if abs(px - cx) > w.winfo_width() * 3:
                    tx = ty = 0.0
                self.look[0] += (tx - self.look[0]) * 0.18
                self.look[1] += (ty - self.look[1]) * 0.18
        except Exception:
            pass

        # decaimientos
        self.squish *= 0.75
        self.dizzy *= 0.9
        self.jump *= 0.8
        if self.react and self.t >= self.react_fin:
            self.react = None
        self.blink = max(0, self.blink - 1)
        if self.t > self.next_blink:
            self.blink = self.blink_max
            self.next_blink = self.t + random.randint(40, 90)

        if _PIL:
            self._render_pil()
        else:
            self._render_canvas()

    # --- Render principal (Pillow) ------------------------------------------
    def _color_cuerpo(self):
        a = self.agit
        if a < 0.5:
            col = _lerp(BASE, WARN, a / 0.5)
        else:
            col = _lerp(WARN, DANGER, (a - 0.5) / 0.5)
        if self.enojado:
            col = _lerp(col, DANGER, 0.5)
        if self.react == "caricia":
            col = _lerp(col, BASE, 0.4)
        return col

    def _render_pil(self):
        final = self._frame()
        self._img = ImageTk.PhotoImage(final)
        try:
            self.widget.config(image=self._img)
        except Exception:
            pass

    def _frame(self):
        WK = self.WK
        img = Image.new("RGBA", (WK, WK), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        t = self.t
        col = self._color_cuerpo()
        agit = self.agit
        angry = self.enojado
        worry = 1.0 if angry else max(0.0, min(1.0, (agit - 0.35) / 0.6))
        happy = self.react in ("caricia", "feliz")
        mareo = self.dizzy > 0.28
        triste = self.triste and not happy and not mareo

        R = WK * 0.30
        shake = 0.0
        if angry:
            shake = math.sin(t * 2.0) * R * 0.03
        if agit > 0.65:
            shake = math.sin(t * 1.4) * (0.4 + agit) * R * 0.04
        if self.react == "golpe" or self.dizzy > 0.25:
            shake += math.sin(t * 2.6) * R * 0.06 * max(self.dizzy, 1 if self.react == "golpe" else 0)
        sway = math.sin(t * 0.3) * R * 0.02
        up = 0.0
        if self.react == "feliz" or happy and self.jump > 0.05:
            up = self.jump * R * 0.22
        breathe = 1 + 0.045 * math.sin(t * 0.5)
        sq = self.squish * 0.3

        cx = WK / 2 + shake + sway
        cy = WK * 0.54 - up
        rx = R * (1.02 + sq * 0.5)
        ry = R * (0.94 * breathe - sq * 0.45)
        rad = min(rx, ry) * 0.82

        # sombra de contacto (se puede omitir para exportar el avatar como logo)
        if not getattr(self, "sin_sombra", False):
            sh = Image.new("RGBA", (WK, WK), (0, 0, 0, 0))
            ImageDraw.Draw(sh).ellipse(
                [cx - rx * 0.92, cy + ry * 0.98, cx + rx * 0.92, cy + ry * 0.98 + R * 0.3],
                fill=(16, 50, 33, 70))
            img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(WK * 0.02)))

        # diadema (banda que abraza la corona, detrás del cuerpo)
        if self.con_diadema:
            bw = max(1, int(R * 0.13))
            d.arc([cx - rx * 1.04, cy - ry * 1.04, cx + rx * 1.04, cy + ry * 1.04],
                  186, 354, fill=DIADEMA, width=bw)

        # cuerpo: gradiente vertical recortado por la masita
        self._cuerpo_gradiente(img, cx, cy, rx, ry, rad, col)

        # gloss superior sutil
        gl = Image.new("RGBA", (WK, WK), (0, 0, 0, 0))
        ImageDraw.Draw(gl).rounded_rectangle(
            [cx - rx * 0.8, cy - ry * 0.82, cx + rx * 0.8, cy - ry * 0.1],
            radius=rad * 0.8, fill=(255, 255, 255, 40))
        img.alpha_composite(gl.filter(ImageFilter.GaussianBlur(WK * 0.015)))

        # diadema: orejeras + micrófono (encima del cuerpo)
        if self.con_diadema:
            for s in (-1, 1):
                ex = cx + s * rx * 1.0
                ey = cy - ry * 0.02
                d.ellipse([ex - R * 0.17, ey - R * 0.3, ex + R * 0.17, ey + R * 0.3],
                          fill=DIADEMA)
                # aro interior + brillo para dar relieve a la orejera
                d.ellipse([ex - R * 0.09, ey - R * 0.2, ex + R * 0.09, ey + R * 0.2],
                          outline=DIAD_HI, width=max(1, int(R * 0.03)))
                d.ellipse([ex - R * 0.07, ey - R * 0.19, ex, ey - R * 0.08],
                          fill=DIAD_HI)
            # brazo del micrófono: curva limpia desde la orejera izquierda
            p0 = (cx - rx * 0.9, cy + R * 0.18)
            p1 = (cx - rx * 0.92, cy + ry * 0.7)
            p2 = (cx - rx * 0.12, cy + ry * 0.52)
            pts = [( (1-u)**2*p0[0] + 2*(1-u)*u*p1[0] + u*u*p2[0],
                     (1-u)**2*p0[1] + 2*(1-u)*u*p1[1] + u*u*p2[1] )
                   for u in [i/14 for i in range(15)]]
            d.line(pts, fill=DIADEMA, width=max(1, int(R * 0.06)), joint="curve")
            # espuma del micrófono
            tip = p2
            d.ellipse([tip[0] - R * 0.11, tip[1] - R * 0.11,
                       tip[0] + R * 0.11, tip[1] + R * 0.11], fill=DIADEMA)
            d.ellipse([tip[0] - R * 0.05, tip[1] - R * 0.07,
                       tip[0] + R * 0.02, tip[1]], fill=DIAD_HI)

        # mejillas (en calma)
        if agit < 0.42 or self.react == "caricia":
            ch = Image.new("RGBA", (WK, WK), (0, 0, 0, 0))
            cd = ImageDraw.Draw(ch)
            for s in (-1, 1):
                mx = cx + s * rx * 0.6
                my = cy + ry * 0.24
                cd.ellipse([mx - R * 0.12, my - R * 0.08, mx + R * 0.12, my + R * 0.08],
                           fill=(214, 78, 92, 90))
            img.alpha_composite(ch.filter(ImageFilter.GaussianBlur(WK * 0.012)))
            d = ImageDraw.Draw(img)

        # ===== ojos + cejas =====
        self._ojos(d, cx, cy, rx, ry, R, agit, worry, angry, happy, mareo, triste)

        # marca de enojo 💢
        if angry:
            self._marca_enojo(d, cx, cy, rx, ry, R, t)

        # lágrimas (triste)
        if triste:
            ex = rx * 0.4
            ey = cy + ry * 0.04
            eh = R * 0.5 * 0.9
            self._lagrimas(d, cx, ex, ey, eh, R, t)

        # reducir con buena calidad
        return img.resize((self.tam, self.tam), Image.LANCZOS)

    def _cuerpo_gradiente(self, img, cx, cy, rx, ry, rad, col):
        x0, y0 = int(cx - rx), int(cy - ry)
        w, h = int(rx * 2), int(ry * 2)
        if w <= 0 or h <= 0:
            return
        top = _light(col, 0.2)
        bot = _dark(col, 0.24)
        grad = Image.new("RGB", (1, h))
        for y in range(h):
            grad.putpixel((0, y), _lerp(top, bot, y / max(1, h - 1)))
        grad = grad.resize((w, h))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1],
                                               radius=int(rad), fill=255)
        img.paste(grad, (x0, y0), mask)

    def _ojos(self, d, cx, cy, rx, ry, R, agit, worry, angry, happy, mareo, triste=False):
        ex = rx * 0.4
        ey = cy + ry * 0.04
        ew = R * 0.15 * (1 + worry * 0.18)
        eh = R * 0.5 * (1 + worry * 0.22)
        if angry:
            eh *= 0.82
        if triste:
            ew = R * 0.16
            eh = R * 0.42
        blinkF = 1.0
        if self.blink > 0:
            blinkF = max(0.08, 1 - math.sin((self.blink_max - self.blink) /
                                            self.blink_max * math.pi))
        eh *= blinkF
        lx = self.look[0] * R * 0.1
        ly = self.look[1] * R * 0.1

        for s in (-1, 1):
            ox = cx + s * ex + lx
            oy = ey + ly

            if mareo:   # espiral de mareo
                pts = []
                for a in [i * 0.3 for i in range(int(math.pi * 3.2 / 0.3))]:
                    r = R * 0.04 + a * R * 0.03
                    ang = a + self.t * 0.18 * s
                    pts.append((ox + math.cos(ang) * r, oy + math.sin(ang) * r))
                if len(pts) > 1:
                    d.line(pts, fill=OJO, width=max(1, int(R * 0.07)), joint="curve")
                continue

            if happy:   # ojos felices ^ ^
                d.arc([ox - R * 0.19, oy - R * 0.05, ox + R * 0.19, oy + R * 0.33],
                      200, 340, fill=OJO, width=max(1, int(R * 0.1)))
                continue

            # barra vertical con inclinación
            tilt = -s * 0.12 if angry else (s * 0.1 if triste else s * (0.05 + worry * 0.42))
            dx = math.sin(tilt) * eh * 0.5
            top = (ox + dx, oy - eh / 2 + ew / 2)
            bot = (ox - dx, oy + eh / 2 - ew / 2)
            d.line([top, bot], fill=OJO, width=max(1, int(ew)))
            for p in (top, bot):
                d.ellipse([p[0] - ew / 2, p[1] - ew / 2, p[0] + ew / 2, p[1] + ew / 2],
                          fill=OJO)
            if blinkF > 0.4:
                # ojo lloroso = brillo acuoso grande; normal = brillo pequeño
                if triste:
                    d.ellipse([ox - ew * 0.46, oy - eh * 0.34, ox + ew * 0.24, oy + eh * 0.12],
                              fill=(220, 240, 255, 230))
                else:
                    d.ellipse([ox - ew * 0.34, oy - eh * 0.36, ox + ew * 0.1, oy - eh * 0.2],
                              fill=(255, 255, 255, 220))

            # cejas
            if blinkF > 0.3:
                if angry:   # ceño fruncido: V con interior bajo y junto al centro
                    by = oy - eh * 0.66
                    outer = (ox + s * ew * 1.7, by - R * 0.06)
                    inner = (ox - s * ew * 0.6, by + R * 0.2)
                    d.line([outer, inner], fill=OJO, width=max(1, int(R * 0.12)))
                    for p in (outer, inner):
                        rr = R * 0.06
                        d.ellipse([p[0] - rr, p[1] - rr, p[0] + rr, p[1] + rr], fill=OJO)
                elif triste:   # triste: interior MUY levantado, exterior caído (︶)
                    by = oy - eh * 0.72
                    inner = (ox - s * ew * 0.5, by - R * 0.04)   # junto al centro, alto
                    outer = (ox + s * ew * 1.5, by + R * 0.16)   # afuera, caído
                    d.line([inner, outer], fill=OJO, width=max(1, int(R * 0.08)))
                elif worry > 0.15:   # preocupado: interior levantado
                    by = oy - eh * 0.62 - R * 0.05
                    o1 = (ox - s * ew * 1.1, by - R * 0.02)
                    o2 = (ox + s * ew * 1.2, by + R * 0.09 * worry + R * 0.05)
                    d.line([o1, o2], fill=OJO, width=max(1, int(R * 0.08)))

    def _lagrimas(self, d, cx, ex, ey, eh, R, t):
        LAG = (150, 196, 228)
        HI = (232, 246, 255)
        for s in (-1, 1):
            ox = cx + s * ex
            bx = ox + s * R * 0.03
            by = ey + eh * 0.5 + R * 0.04
            # lágrima que brota en el borde del ojo
            self._gota(d, bx, by, R * 0.08, LAG + (235,), HI)
            # lágrima que cae (desfasada entre ojos)
            cyc = (t * 0.1 + (0.0 if s < 0 else 0.5)) % 1.0
            fy = by + R * 0.12 + cyc * R * 0.62
            a = int(230 * (1 - cyc))
            self._gota(d, bx, fy, R * 0.09, LAG + (max(0, a),), HI)

    def _gota(self, d, x, y, r, fill, hi):
        d.polygon([(x, y - r * 1.9), (x - r * 0.72, y - r * 0.2),
                   (x + r * 0.72, y - r * 0.2)], fill=fill)
        d.ellipse([x - r * 0.8, y - r * 0.4, x + r * 0.8, y + r], fill=fill)
        d.ellipse([x - r * 0.5, y - r * 0.2, x - r * 0.05, y + r * 0.25], fill=hi)

    def _marca_enojo(self, d, cx, cy, rx, ry, R, t):
        mx = cx + rx * 0.5
        mo = cy - ry * 0.6
        pulso = 0.85 + 0.15 * math.sin(t * 0.5)
        Rr = R * 0.28 * pulso
        r = R * 0.1 * pulso
        w = max(1, int(R * 0.05))
        for k in range(4):
            a = math.pi / 4 + k * math.pi / 2
            ux, uy = math.cos(a), math.sin(a)
            px, py = -uy, ux
            d.line([(mx + ux * r + px * r, mo + uy * r + py * r),
                    (mx + ux * Rr, mo + uy * Rr),
                    (mx + ux * r - px * r, mo + uy * r - py * r)],
                   fill=DANGER, width=w, joint="curve")

    # --- Fallback sin Pillow (dibujo simple con Canvas) ---------------------
    def _render_canvas(self):   # pragma: no cover
        cv = self.widget
        if not cv.winfo_exists():
            return
        cv.delete("all")
        T = self.tam
        cx = cy = T / 2
        col = "#%02X%02X%02X" % self._color_cuerpo()
        r = T * 0.4
        cv.create_rectangle(cx - r, cy - r * 0.9, cx + r, cy + r * 0.9, fill=col,
                            outline="", width=0)
        ew = T * 0.07
        for s in (-1, 1):
            ox = cx + s * r * 0.4
            cv.create_line(ox, cy - r * 0.3, ox, cy + r * 0.3,
                           fill="#%02X%02X%02X" % OJO, width=int(max(2, ew)))
