"""Generate the Hoardling3D logo SVGs: a little hoard dragon coiled around a benchy-style tugboat."""
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

GREEN = "#34c27a"
GREEN_DARK = "#156b45"
BELLY = "#d6f7b0"
ORANGE = "#ff7a2f"
ORANGE_DARK = "#b8481a"
ORANGE_LIGHT = "#ffa25e"
GOLD = "#ffcc3d"
GOLD_DARK = "#b9861b"
INK = "#3a1d10"


def body(d):
    """A dragon body segment: dark outline, green fill, segmented belly."""
    return (
        f'<path d="{d}" fill="none" stroke="{GREEN_DARK}" stroke-width="46" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="{d}" fill="none" stroke="{GREEN}" stroke-width="36" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="{d}" fill="none" stroke="{BELLY}" stroke-width="10" stroke-linecap="round" stroke-dasharray="2 16" opacity="0.8"/>'
    )


# Body path: the tail and bow coils pass behind the hull; the neck comes round in front.
TAIL_BEHIND = "M 370 330 C 440 300 474 250 458 206"
BOW_BEHIND = "M 156 334 C 96 316 62 296 82 262"
NECK_FRONT = "M 82 262 C 104 226 170 236 204 196"

COINS = "".join(
    f'<ellipse cx="{x}" cy="{y}" rx="17" ry="7" fill="{GOLD}" stroke="{GOLD_DARK}" stroke-width="3"/>'
    for x, y in [(384, 284), (384, 276), (384, 268), (384, 260), (406, 284), (406, 276)]
)

BOAT = f"""
  <!-- hull -->
  <path d="M 92 276 L 410 288 L 400 350 Q 393 382 360 384 L 204 384 Q 128 380 92 276 Z"
        fill="{ORANGE}" stroke="{ORANGE_DARK}" stroke-width="6" stroke-linejoin="round"/>
  <path d="M 100 284 L 404 295" stroke="{ORANGE_LIGHT}" stroke-width="7" stroke-linecap="round"/>
  <circle cx="132" cy="304" r="8" fill="{INK}"/>
  <!-- chimney -->
  <path d="M 302 194 L 306 150 L 336 150 L 340 194 Z" fill="{ORANGE}" stroke="{ORANGE_DARK}" stroke-width="6" stroke-linejoin="round"/>
  <rect x="298" y="138" width="44" height="14" rx="4" fill="{ORANGE_LIGHT}" stroke="{ORANGE_DARK}" stroke-width="6"/>
  <!-- cabin -->
  <rect x="228" y="204" width="124" height="86" fill="{ORANGE}" stroke="{ORANGE_DARK}" stroke-width="6" stroke-linejoin="round"/>
  <rect x="210" y="190" width="160" height="18" rx="5" fill="{ORANGE_LIGHT}" stroke="{ORANGE_DARK}" stroke-width="6"/>
  <path d="M 248 290 V 248 A 18 18 0 0 1 284 248 V 290 Z" fill="{INK}"/>
  <circle cx="322" cy="244" r="15" fill="{ORANGE_LIGHT}" stroke="{ORANGE_DARK}" stroke-width="5"/>
  <circle cx="322" cy="244" r="8" fill="{INK}"/>
  <!-- the hoard -->
  {COINS}
"""

# The far wing sits behind the neck in a darker shade, so it reads as the other side of her body.
WING_FAR = f"""
  <path d="M 166 220 C 162 176 156 124 146 84 Q 164 104 180 104 Q 178 128 198 132 Q 198 154 216 160 Z"
        fill="#24995c" stroke="{GREEN_DARK}" stroke-width="6" stroke-linejoin="round"/>
  <path d="M 168 212 L 150 100 M 178 206 L 176 120" stroke="{GREEN_DARK}" stroke-width="4" stroke-linecap="round"/>
"""

WING = f"""
  <path d="M 132 234 C 116 196 100 150 70 120 Q 98 136 114 138 Q 112 160 134 162 Q 134 184 156 188 Q 162 206 178 208 Z"
        fill="{GREEN}" stroke="{GREEN_DARK}" stroke-width="6" stroke-linejoin="round"/>
  <path d="M 132 228 L 104 148 M 140 222 L 128 172 M 150 216 L 148 194" stroke="{GREEN_DARK}" stroke-width="4" stroke-linecap="round"/>
"""

TAIL_TIP = f"""
  <path d="M 458 214 C 440 204 434 182 450 160 C 460 176 474 180 490 180 C 484 198 474 210 458 214 Z" fill="{GREEN}" stroke="{GREEN_DARK}" stroke-width="6" stroke-linejoin="round"/>
"""

# Head faces left toward the bow, resting on the cabin roof.
HEAD = f"""
  <g transform="translate(222 162)">
    <!-- horns -->
    <path d="M 8 -22 Q 30 -56 56 -58 Q 36 -40 30 -16 Z" fill="{GOLD}" stroke="{GOLD_DARK}" stroke-width="5" stroke-linejoin="round"/>
    <path d="M 26 -10 Q 56 -30 74 -22 Q 54 -12 40 6 Z" fill="{GOLD}" stroke="{GOLD_DARK}" stroke-width="5" stroke-linejoin="round"/>
    <!-- head and snout -->
    <ellipse cx="6" cy="2" rx="38" ry="32" fill="{GREEN}" stroke="{GREEN_DARK}" stroke-width="6"/>
    <ellipse cx="-34" cy="14" rx="30" ry="20" fill="{GREEN}" stroke="{GREEN_DARK}" stroke-width="6"/>
    <ellipse cx="6" cy="2" rx="32" ry="26" fill="{GREEN}"/>
    <ellipse cx="-50" cy="8" rx="4" ry="3" fill="{GREEN_DARK}"/>
    <path d="M -58 24 Q -36 34 -12 24" fill="none" stroke="{GREEN_DARK}" stroke-width="4" stroke-linecap="round"/>
    <!-- eye -->
    <circle cx="-4" cy="-6" r="13" fill="#ffffff" stroke="{GREEN_DARK}" stroke-width="4"/>
    <circle cx="-8" cy="-5" r="7" fill="#1b1b2b"/>
    <circle cx="-10" cy="-8" r="2.5" fill="#ffffff"/>
    <!-- blush -->
    <ellipse cx="18" cy="16" rx="8" ry="5" fill="#ff8fa3" opacity="0.6"/>
  </g>
  <!-- front paw gripping the roof -->
  <path d="M 214 198 Q 222 182 238 186 Q 246 192 240 200 Z" fill="{GREEN}" stroke="{GREEN_DARK}" stroke-width="5" stroke-linejoin="round"/>
"""

WATER = """
  <path d="M 16 370 Q 58 354 100 370 T 180 370 T 260 370 T 340 370 T 420 370 T 496 368 L 496 388 A 108 108 0 0 1 388 496 L 124 496 A 108 108 0 0 1 16 388 Z"
        fill="#1f56b0" opacity="0.95"/>
  <path d="M 70 400 Q 95 390 120 400 M 300 420 Q 325 410 350 420 M 380 396 Q 400 388 420 396"
        fill="none" stroke="#7fb4f2" stroke-width="5" stroke-linecap="round"/>
"""

SPARKLE = """
  <path d="M 432 238 L 436 250 L 448 254 L 436 258 L 432 270 L 428 258 L 416 254 L 428 250 Z" fill="#fff3b0"/>
  <path d="M 404 226 L 406 232 L 412 234 L 406 236 L 404 242 L 402 236 L 396 234 L 402 232 Z" fill="#fff3b0"/>
"""


def mark(with_background=True):
    bg = ""
    if with_background:
        bg = """
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#7fb4f2"/>
      <stop offset="1" stop-color="#4a7fcf"/>
    </linearGradient>
  </defs>
  <rect x="16" y="16" width="480" height="480" rx="108" fill="url(#bg)"/>
  <circle cx="300" cy="230" r="170" fill="#b5d6ff" opacity="0.45"/>
"""
    return (
        bg
        + body(TAIL_BEHIND) + TAIL_TIP
        + body(BOW_BEHIND)
        + BOAT
        + SPARKLE
        + (WATER if with_background else "")
        + WING_FAR
        + WING
        + body(NECK_FRONT)
        + HEAD
    )


def svg(width, height, content):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">{content}</svg>\n'
    )


(OUT / "logo-mark.svg").write_text(svg(512, 512, mark(True)))
(OUT / "logo-mark-transparent.svg").write_text(svg(512, 512, mark(False)))

wordmark = (
    f'<g>{mark(True)}</g>'
    '<text x="540" y="268" font-family="Avenir Next, Helvetica Neue, Arial, sans-serif" '
    'font-weight="bold" font-size="132" fill="#1f2a4a">Hoardling<tspan fill="#ff7a2f">3D</tspan></text>'
    '<text x="546" y="340" font-family="Avenir Next, Helvetica Neue, Arial, sans-serif" '
    'font-size="40" fill="#5b6785">Every maker needs a Hoardling.</text>'
)
(OUT / "logo-wordmark.svg").write_text(svg(1380, 512, wordmark))
