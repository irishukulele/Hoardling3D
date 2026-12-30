"""Build every icon and logo image from the one source picture, assets/logo-mark-1024.png.

Usage, from the project folder (any platform):
    .venv/bin/python tools/make_icons.py

Writes:
    hoardling/resources/icon.png   the app's own icon (window, sidebar logo, preview button, About box),
                                   with the Mac margin trimmed
    hoardling/resources/icon.ico   the Windows icon (shortcuts, taskbar), via tools/windows/make_shortcut.py
    assets/logo-wordmark.png       the logo with the name, for the top of the README

The Mac app's Dock icon is made from the same picture when tools/mac/make_app.py builds the app.

To change the logo, replace assets/logo-mark-1024.png (1024 x 1024, transparent around the rounded
square, laid out on Apple's icon grid: the square about 824 pixels wide, centred) and run this again.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # render without opening a window

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "assets" / "logo-mark-1024.png"
APP_ICON = REPO / "hoardling" / "resources" / "icon.png"
APP_ICON_SIZE = 512  # sharp up to 256 points on a Retina screen; the app never shows it larger
WORDMARK = REPO / "assets" / "logo-wordmark.png"

sys.path.insert(0, str(REPO / "tools" / "windows"))
import make_shortcut  # noqa: E402


def load_source():
    image = QImage(str(SOURCE))
    if image.isNull():
        sys.exit(f"Could not read {SOURCE}")
    return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def scaled(image, size):
    return image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _font(pixels, bold=False):
    font = QFont("Avenir Next", 1)
    font.setPixelSize(pixels)
    if bold:
        font.setWeight(QFont.Weight.Bold)
    return font


def make_wordmark(mark, path=WORDMARK):
    """The mark with "Hoardling3D" and the tagline beside it, 512 pixels high and as wide as the words."""
    title, tagline = _font(132, bold=True), _font(40)
    x, baseline = 560, 268
    title_width = QFontMetrics(title).horizontalAdvance("Hoardling3D")
    tagline_width = QFontMetrics(tagline).horizontalAdvance("Every maker needs a Hoardling.")
    width = x + max(title_width, tagline_width + 6) + 24

    img = QImage(width, 512, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    # The source has a margin around the square; enlarge it a little so the square fills the height.
    p.drawImage(QRectF(-48, -48, 608, 608), mark)
    p.setFont(title)
    p.setPen(QColor("#1f2a4a"))
    p.drawText(x, baseline, "Hoardling")
    p.setPen(QColor("#ff7a2f"))
    p.drawText(x + p.fontMetrics().horizontalAdvance("Hoardling"), baseline, "3D")
    p.setFont(tagline)
    p.setPen(QColor("#5b6785"))
    p.drawText(x + 6, 340, "Every maker needs a Hoardling.")
    p.end()
    img.save(str(path))
    return path


def main():
    QGuiApplication.instance() or QGuiApplication(sys.argv)
    mark = load_source()
    # Inside the app (and on the Windows taskbar) the icon is drawn small, beside other widgets:
    # trim the Mac margin like the Windows icon does, so the rounded square fills its space.
    scaled(mark.copy(make_shortcut.ICO_CROP), APP_ICON_SIZE).save(str(APP_ICON))
    print("wrote", APP_ICON.relative_to(REPO))
    print("wrote", make_shortcut.write_ico().relative_to(REPO))
    print("wrote", make_wordmark(mark).relative_to(REPO))


if __name__ == "__main__":
    main()
