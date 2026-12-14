"""draws one reactor frame with qpainter. pure functions: geometry in, frame in, pixels out.

nothing here knows about widgets, timers or assistant state. the three detail levels come from
`reactor_geometry.SPECS`; every stroke goes through `px_width`, so thin lines never vanish
at small sizes, and small sizes get their own layout rather than a shrunken large one.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen, QPolygonF, QRadialGradient

from jarvis.ui import reactor_geometry as geo
from jarvis.ui.painting import mix, qcolor
from jarvis.ui.reactor_frame import ReactorFrame
from jarvis.ui.tokens import COLORS

MARGIN_PX = 1.0


def draw_reactor(painter: QPainter, diameter: float, frame: ReactorFrame, spec: geo.Spec | None = None,
                 center: tuple[float, float] | None = None) -> None:
    """paint the reactor into a square of `diameter` pixels (centred on `center`, or on the
    painter's origin when no centre is given)."""
    spec = spec or geo.spec_for(diameter)
    radius = diameter / 2 - MARGIN_PX
    if radius < 6:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if center is not None:
        painter.translate(*center)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _Drawing(painter, radius, frame, spec).draw()
    painter.restore()


class _Drawing:
    def __init__(self, painter: QPainter, radius: float, frame: ReactorFrame, spec: geo.Spec):
        self.p = painter
        self.r = radius
        self.f = frame
        self.s = spec

    # -- helpers -----------------------------------------------------------------

    def colour(self, layer: str, base: str | None = None) -> str:
        return mix(base or self.f.tint, COLORS.gold, self.f.gold_of(layer))

    def alpha(self, layer: str, value: float) -> float:
        return value * self.f.dim * self.f.reveal_of(layer)

    def pen(self, colour: str, alpha: float, unit_width: float, cap=Qt.PenCapStyle.FlatCap) -> QPen:
        pen = QPen(qcolor(colour, alpha))
        pen.setWidthF(geo.px_width(unit_width, self.r, self.s))
        pen.setCapStyle(cap)
        return pen

    def rect(self, unit_radius: float) -> QRectF:
        px = unit_radius * self.r
        return QRectF(-px, -px, 2 * px, 2 * px)

    def circle(self, unit_radius: float, pen: QPen) -> None:
        self.p.setPen(pen)
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        self.p.drawEllipse(self.rect(unit_radius))

    def arc(self, unit_radius: float, start: float, span: float, pen: QPen) -> None:
        if span <= 0.2:
            return
        self.p.setPen(pen)
        a, b = geo.qt_arc(start, span)
        self.p.drawArc(self.rect(unit_radius), a, b)

    def line(self, angle: float, r0: float, r1: float, pen: QPen) -> None:
        self.p.setPen(pen)
        x0, y0 = geo.polar(angle, r0 * self.r)
        x1, y1 = geo.polar(angle, r1 * self.r)
        self.p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

    def dot(self, angle: float, unit_radius: float, unit_size: float, colour: str, alpha: float,
            floor: float = 0.9) -> None:
        x, y = geo.polar(angle, unit_radius * self.r)
        size = max(floor, unit_size * self.r)
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(qcolor(colour, alpha))
        self.p.drawEllipse(QPointF(x, y), size, size)
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def glow(self, x: float, y: float, px: float, colour: str, alpha: float) -> None:
        """a soft additive glow; the only place light is allowed to bloom."""
        gradient = QRadialGradient(QPointF(x, y), px)
        gradient.setColorAt(0.0, qcolor(colour, alpha))
        gradient.setColorAt(1.0, qcolor(colour, 0.0))
        self.p.save()
        self.p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(gradient)
        self.p.drawEllipse(QPointF(x, y), px, px)
        self.p.restore()

    # -- the layers, back to front ---------------------------------------------------

    def draw(self) -> None:
        self.plate()
        self.bezel()
        self.ticks()
        self.outer()
        self.energy()
        self.band()
        self.track()
        self.orbits()
        self.contain()
        self.spokes()
        self.particles()
        self.core()
        self.pulse()

    def plate(self) -> None:
        gradient = QRadialGradient(QPointF(0, 0), self.r * 0.98)
        gradient.setColorAt(0.0, qcolor(COLORS.background_alt, 0.92))
        gradient.setColorAt(0.8, qcolor(COLORS.background, 0.88))
        gradient.setColorAt(1.0, qcolor(COLORS.background, 0.0))
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(gradient)
        self.p.drawEllipse(self.rect(0.98))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def bezel(self) -> None:
        s = self.s
        colour = self.colour("bezel", COLORS.technical)
        self.circle(s.bezel_radius, self.pen(self.colour("bezel"), self.alpha("bezel", 0.55), s.bezel_width))
        if s.dash_radius:
            pen = self.pen(colour, self.alpha("bezel", 0.7), 0.004)
            pen.setDashPattern([1.0, 5.0])
            self.circle(s.dash_radius, pen)

    def ticks(self) -> None:
        s, f = self.s, self.f
        reveal = f.reveal_of("ticks")
        marks = geo.tick_marks(s, self.r, f.angle_of("ticks"))
        minor = self.pen(self.colour("ticks", COLORS.technical), self.alpha("ticks", 0.9), 0.004)
        major = self.pen(self.colour("ticks"), self.alpha("ticks", 0.85), 0.007)
        min_len = 1.2 / self.r
        for tick in marks:
            if (tick.angle % 360.0) / 360.0 > reveal:
                continue
            inner = min(tick.inner, tick.outer - min_len)
            self.line(tick.angle, inner, tick.outer, major if tick.major else minor)
        if marks:  # the gold index mark at twelve o'clock
            index = self.pen(COLORS.gold, self.alpha("ticks", 0.95 * f.accent), 0.012)
            self.line(0.0, s.tick_outer - s.tick_major * 1.7, s.tick_outer + 0.012, index)

    def outer(self) -> None:
        s, f = self.s, self.f
        rotation = f.angle_of("outer")
        if s.outer_track:
            self.circle(s.outer_radius, self.pen(COLORS.technical, self.alpha("outer", 0.35), s.outer_track))
        for a in s.outer_arcs:
            colour = self.colour("outer")
            self.arc(s.outer_radius, a.start + rotation, a.span * f.reveal_of("outer"),
                     self.pen(colour, self.alpha("outer", 0.9), a.width))

    def energy(self) -> None:
        f, s = self.f, self.s
        if f.energy <= 0.01:
            return
        steps, tail = 10, 64.0
        colour = mix(mix(COLORS.text, f.tint, 0.35), COLORS.champagne, f.energy_gold)
        self.p.save()
        self.p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for i in range(steps):
            fade = (1 - i / steps) ** 1.6
            seg = tail / steps
            start = f.energy_angle - (i + 1) * seg
            pen = self.pen(colour, f.dim * f.energy * 0.85 * fade, 0.032, Qt.PenCapStyle.RoundCap)
            self.arc(s.outer_radius, start, seg + 0.8, pen)
        self.p.restore()

    def band(self) -> None:
        s, f = self.s, self.f
        rotation = f.angle_of("band")
        half = s.band_width / 2
        body = self.pen(COLORS.panel_elevated, self.alpha("band", 0.7), s.band_width)
        self.circle(s.band_radius, body)
        edge_colour = self.colour("band", COLORS.technical)
        edge = self.pen(edge_colour, self.alpha("band", 0.75), 0.004)
        self.circle(s.band_radius + half, edge)
        self.circle(s.band_radius - half, edge)
        if s.band_notches:
            notch = self.pen(COLORS.technical, self.alpha("band", 0.55), 0.004)
            for i in range(s.band_notches):
                if i % 3 == 2:
                    continue  # an uneven rhythm, not a regular comb
                self.line(rotation + i * 360.0 / s.band_notches, s.band_radius - half * 0.7,
                          s.band_radius + half * 0.7, notch)
        for a in s.band_blocks:
            pen = self.pen(self.colour("band"), self.alpha("band", 0.8), a.width)
            self.arc(s.band_radius, a.start + rotation, a.span * f.reveal_of("band"), pen)
        # metal: champagne highlight on the lit edge, deep amber on the shadow edge (stationary)
        light = self.pen(COLORS.champagne, self.alpha("band", 0.8 * f.accent), 0.007)
        shade = self.pen(COLORS.amber, self.alpha("band", 0.7 * f.accent), 0.007)
        self.arc(s.band_radius + half, -62, 46, light)
        self.arc(s.band_radius - half, 112, 52, shade)
        for i, angle in enumerate(s.node_angles):
            pulse = 0.65 + 0.35 * math.sin(2 * math.pi * (f.node_phase + i / len(s.node_angles)))
            x, y = geo.polar(angle + rotation, s.band_radius * self.r)
            alpha = self.alpha("band", 0.95)
            self.glow(x, y, max(3.0, s.node_size * self.r * 2.6), self.colour("band"), alpha * 0.45 * pulse)
            self.dot(angle + rotation, s.band_radius, s.node_size, mix(COLORS.text, self.colour("band"), 0.35),
                     alpha, floor=1.2)

    def track(self) -> None:
        s, f = self.s, self.f
        if not s.track_radius:
            return
        self.circle(s.track_radius, self.pen(COLORS.technical, self.alpha("track", 0.6), 0.004))
        ring = s.track_radius * self.r
        size = max(3.0, 0.03 * self.r)
        half = math.degrees(size * 0.6 / ring)
        rotation = f.angle_of("track")
        colour = qcolor(COLORS.gold, self.alpha("track", 0.9 * f.accent))
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(colour)
        for angle in s.track_markers:  # three small gold triangles pointing inward
            a = angle + rotation
            tip = QPointF(*geo.polar(a, ring - size))
            left = QPointF(*geo.polar(a - half, ring + size * 0.3))
            right = QPointF(*geo.polar(a + half, ring + size * 0.3))
            self.p.drawPolygon(QPolygonF([tip, left, right]))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def orbits(self) -> None:
        s, f = self.s, self.f
        for layer, radius, arcs in (("orbit_a", s.orbit_a_radius, s.orbit_a),
                                    ("orbit_b", s.orbit_b_radius, s.orbit_b)):
            if not radius:
                continue
            if layer == "orbit_a" and len(arcs) > 1:
                self.circle(radius, self.pen(COLORS.technical, self.alpha(layer, 0.3), 0.003))
            colour = self.colour(layer, COLORS.cyan if layer == "orbit_a" else f.tint)
            for a in arcs:
                self.arc(radius, a.start + f.angle_of(layer), a.span * f.reveal_of(layer),
                         self.pen(colour, self.alpha(layer, 0.9), a.width))

    def contain(self) -> None:
        s, f = self.s, self.f
        if not s.contain_radius:
            return
        colour = self.colour("contain")
        self.circle(s.contain_radius, self.pen(colour, self.alpha("contain", 0.85), s.contain_width))
        if s.contain_inner:
            self.circle(s.contain_inner, self.pen(COLORS.technical, self.alpha("contain", 0.7), 0.004))
        if s.contain_ticks:
            tick = self.pen(COLORS.technical, self.alpha("contain", 0.8), 0.004)
            for i in range(s.contain_ticks):
                length = 0.02 if i % 3 == 0 else 0.011
                self.line(f.angle_of("contain") + i * 360.0 / s.contain_ticks, s.contain_radius + 0.012,
                          s.contain_radius + 0.012 + length, tick)

    def spokes(self) -> None:
        s = self.s
        colour = self.colour("spokes")
        pen = self.pen(colour, self.alpha("spokes", 0.45), 0.004)
        for sp in s.spokes:
            self.line(sp.angle, sp.inner, sp.outer * self.f.reveal_of("spokes"), pen)
            if self.f.reveal_of("spokes") > 0.9:
                self.dot(sp.angle, sp.outer, 0.011, colour, self.alpha("spokes", 0.85), floor=1.0)

    def particles(self) -> None:
        f = self.f
        for p in self.s.particles:
            self.dot(p.angle + f.angle_of("particles") * (1.0 if p.radius < 0.6 else -0.6), p.radius, p.size,
                     mix(COLORS.text, self.colour("particles"), 0.4), self.alpha("particles", 0.8))

    def core(self) -> None:
        s, f = self.s, self.f
        reveal = f.reveal_of("core")
        strength = f.glow * f.dim * reveal
        swell = 1.0 + 0.07 * f.breath
        colour = self.colour("core")
        self.glow(0, 0, s.halo_radius * 2.1 * self.r * swell, colour, min(1.0, 0.30 * strength))
        plasma_px = max(2.4, s.plasma_radius * self.r * swell)
        gradient = QRadialGradient(QPointF(0, 0), plasma_px)
        white = mix(COLORS.text, COLORS.champagne, f.gold_of("core") * 0.7)
        gradient.setColorAt(0.0, qcolor(white, min(1.0, 0.95 * strength)))
        gradient.setColorAt(0.4, qcolor(colour, min(1.0, 0.9 * strength)))
        gradient.setColorAt(1.0, qcolor(colour, 0.0))
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(gradient)
        self.p.drawEllipse(QPointF(0, 0), plasma_px, plasma_px)
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        if s.lens_radius:
            self.circle(s.lens_radius * swell, self.pen(colour, min(1.0, 0.75 * strength), 0.006))
        point = max(1.3, s.point_radius * self.r * swell)
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(qcolor(white, min(1.0, 0.95 * strength)))
        self.p.drawEllipse(QPointF(0, 0), point, point)
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def pulse(self) -> None:
        f = self.f
        if f.pulse <= 0.01:
            return
        strength = f.pulse * f.dim
        self.circle(f.pulse_radius, self.pen(f.pulse_color, 0.25 * strength, 0.05))
        self.circle(f.pulse_radius, self.pen(f.pulse_color, 0.85 * strength, 0.01))
