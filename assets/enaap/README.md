# Enaap — avatar

Mascota de MDY Call Reminder v2. "Masita" rosa con diadema de call center y ojos
"I I". Diseño original (inspirado en el lenguaje de coucou/Mochi, sin copiarlo).

## Archivos

| Archivo | Uso |
|---|---|
| `enaap.png` | Avatar principal, 512×512, fondo transparente, sin sombra. |
| `enaap_feliz.png` | Variante feliz (ojos ^ ^), 512×512. |
| `enaap_sin_diadema.png` | Sin diadema, 512×512. |
| `enaap_256.png` / `enaap_128.png` | Tamaños menores (avatares, chips). |
| `enaap.ico` | Icono multi-tamaño (16–256) para apps de Windows. |
| `enaap_estados.png` | Hoja de referencia: tranquilo / feliz / alerta / enojado / triste. |

## Paleta

- Cuerpo (calma): `#F0B9C8` (rosa pálido) → tensión `#C6821E` (ámbar) → alerta `#C0433C` (rojo)
- Ojos: `#3A2A32` · Diadema: `#2A3A44`

## Regenerar / otros estados

Se dibuja por código con Pillow (`v2/mascota.py`). Para re-exportar en otro
tamaño o estado, instanciar `Mascota`, fijar `sin_sombra=True` y llamar
`_frame()`. Estados: `enojado`, `triste`, `react="caricia"` (feliz), `agit`
(0..1) para el viraje de color.
