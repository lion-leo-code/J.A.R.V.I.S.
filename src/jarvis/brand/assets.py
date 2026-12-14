"""turns the logo into files: svg (vector), png, ico, monochrome and the horizontal lockup.
this is build-time work (run by scripts/make_brand.py); the running app only needs `logo.draw_logo`.
the svg files are produced by painting the same code into qt's svg generator, so they cannot drift
from what the app draws."""

from __future__ import annotations

import re
import struct
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath

from jarvis.brand.logo import draw_logo
from jarvis.ui.tokens import COLORS

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
WORDMARK = "jarvis"
FONT_FAMILY = "Space Grotesk"
HEX = re.compile(r"#[0-9a-fA-F]{6}")


def render_image(size: int, *, plate: bool = True, variant: str | None = None) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        draw_logo(painter, size, plate=plate, center=(size / 2, size / 2), variant=variant)
    finally:
        painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def ico_bytes(sizes: tuple[int, ...] = ICO_SIZES) -> bytes:
    """a windows .ico: every size drawn by its own hand-tuned variant, png-compressed."""
    pngs = [(size, png_bytes(render_image(size))) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = len(header) + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, png in pngs:
        edge = 0 if size >= 256 else size  # 0 means 256 in the ico format
        entries += struct.pack("<BBBBHHII", edge, edge, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    return header + entries + blobs


def mono_image(size: int, colour: str) -> QImage:
    """one flat colour, keeping only the shape (alpha) of the plateless logo."""
    image = render_image(size, plate=False)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(image.rect(), QColor(colour))
    painter.end()
    return image


def _svg(size_w: int, size_h: int, paint: Callable[[QPainter], None], title: str) -> str:
    from PySide6.QtSvg import QSvgGenerator

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    gen = QSvgGenerator()
    gen.setOutputDevice(buffer)
    gen.setSize(gen.size().__class__(size_w, size_h))
    gen.setViewBox(QRectF(0, 0, size_w, size_h))
    gen.setTitle(title)
    gen.setDescription("jarvis personal intelligence system")
    painter = QPainter(gen)
    try:
        paint(painter)
    finally:
        painter.end()
    buffer.close()
    return bytes(data.data()).decode("utf-8")


def icon_svg(size: int = 512, *, plate: bool = True, variant: str | None = None) -> str:
    return _svg(size, size, lambda p: draw_logo(p, size, plate=plate, center=(size / 2, size / 2), variant=variant),
                "jarvis")


def recolour_svg(svg: str, colour: str) -> str:
    """every colour in the svg becomes `colour`; opacity (the shape and the glow) is kept."""
    return HEX.sub(colour, svg)


def wordmark_path(height_px: float) -> QPainterPath:
    font = QFont(FONT_FAMILY)
    font.setPixelSize(round(height_px))
    font.setWeight(QFont.Weight.Medium)
    font.setVariableAxis(QFont.Tag("wght"), 520.0)  # the bundled typeface is variable: ask for medium weight
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, height_px * 0.02)
    path = QPainterPath()
    path.addText(QPointF(0, 0), font, WORDMARK)
    return path


def lockup_svg(*, on_light: bool = False, icon_size: int = 256, gap: int = 56) -> str:
    """the icon with the lowercase wordmark beside it. the text is converted to outlines, so the
    file looks the same on a computer that does not have the typeface."""
    text = wordmark_path(icon_size * 0.50)
    box = text.boundingRect()
    width = round(icon_size + gap + box.width() + icon_size * 0.06)
    colour = COLORS.background_alt if on_light else COLORS.text

    def paint(painter: QPainter) -> None:
        draw_logo(painter, icon_size, center=(icon_size / 2, icon_size / 2))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(icon_size + gap - box.left(), icon_size / 2 - box.top() - box.height() / 2)
        painter.fillPath(text, QColor(colour))

    return _svg(width, icon_size, paint, "jarvis")


def write_all(folder: Path) -> list[Path]:
    """every brand file, written into `folder`. returns the paths."""
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def put(name: str, content: str | bytes) -> None:
        path = folder / name
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(content)
        written.append(path)

    put("jarvis-icon.svg", icon_svg(512))
    put("jarvis-icon-compact.svg", icon_svg(64, variant="compact"))
    put("jarvis-icon-micro.svg", icon_svg(32, variant="micro"))
    flat = icon_svg(512, plate=False)
    put("jarvis-icon-mono-white.svg", recolour_svg(flat, "#ffffff"))
    put("jarvis-icon-mono-navy.svg", recolour_svg(flat, COLORS.background_alt))
    put("jarvis-lockup.svg", lockup_svg())
    put("jarvis-lockup-onlight.svg", lockup_svg(on_light=True))
    for size in PNG_SIZES:
        put(f"jarvis-icon-{size}.png", png_bytes(render_image(size)))
    for name, colour in (("white", "#ffffff"), ("navy", COLORS.background_alt)):
        put(f"jarvis-icon-mono-{name}-256.png", png_bytes(mono_image(256, colour)))
    put("jarvis.ico", ico_bytes())
    return written
