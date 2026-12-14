"""the jarvis insignia: a compact, carefully composed portrait of the animated reactor.

it is not a separate drawing. the geometry (ring radii, segmented arcs, ticks, nodes, core) comes from
`reactor_geometry`, and it is painted by the same renderer the live reactor uses, so the logo, the
reactor and the gold awakening share one identity. what the logo adds:

    * four hand-tuned sizes (emblem, standard, compact, micro), so the 16 px taskbar icon is a real
      design with its own weights and not a shrunken big one;
    * heavier strokes and fewer details at small sizes, but always: the core, the major rings and
      distinct segmented arcs;
    * a solid deep-navy disc, so the silhouette reads on any taskbar colour;
    * restrained metallic gold on chosen parts only: two outer segments, one orbit arc, a few nodes.

`draw_logo` paints into any QPainter (pixmap, svg generator, widget). colours come from the palette tokens.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPen, QRadialGradient

from jarvis.ui import reactor_geometry as geo
from jarvis.ui.painting import qcolor
from jarvis.ui.reactor_frame import REST_ANGLES, ReactorFrame
from jarvis.ui.reactor_geometry import Arc
from jarvis.ui.reactor_renderer import MARGIN_PX, _Drawing
from jarvis.ui.tokens import COLORS

EMBLEM_FROM = 128  # large artwork: website, github, installer
STANDARD_FROM = 40  # 48 px taskbar and up
COMPACT_FROM = 22  # 24 and 32 px
VARIANTS = ("emblem", "standard", "compact", "micro")


def _heavier(arcs: tuple[Arc, ...], factor: float, floor: float = 0.0) -> tuple[Arc, ...]:
    return tuple(Arc(a.start, a.span, max(floor, a.width * factor)) for a in arcs)


# -- the four specs: each starts from a reactor spec, then is tuned for its size -----------------

EMBLEM = replace(
    geo.LARGE, name="emblem", min_px=1.2,
    bezel_radius=0.975, bezel_width=0.012, dash_radius=0.925,
    tick_count=90, tick_major_every=6, tick_minor=0.026, tick_major=0.058,
    outer_radius=0.80, outer_track=0.006,
    outer_arcs=(Arc(-14, 96, 0.052), Arc(92, 44, 0.030), Arc(150, 74, 0.058),
                Arc(232, 36, 0.026), Arc(276, 58, 0.044)),
    band_width=0.105, band_blocks=(Arc(8, 44, 0.07), Arc(134, 28, 0.07), Arc(214, 62, 0.07)),
    node_size=0.024,
    orbit_a=_heavier(geo.LARGE.orbit_a, 1.45), orbit_b=_heavier(geo.LARGE.orbit_b, 1.4),
    contain_width=0.016, contain_ticks=36,
    spokes=geo.LARGE.spokes[:3], particles=geo.LARGE.particles[:4],
    point_radius=0.07,
)  # fmt: skip

STANDARD = replace(
    geo.MEDIUM, name="standard", min_px=1.1,
    bezel_radius=0.97, bezel_width=0.02,
    tick_count=48, tick_major_every=4, tick_outer=0.945, tick_minor=0.04, tick_major=0.08,
    outer_radius=0.78, outer_track=0.01,
    outer_arcs=(Arc(-14, 96, 0.07), Arc(100, 46, 0.045), Arc(160, 70, 0.075), Arc(250, 80, 0.055)),
    band_radius=0.63, band_width=0.12, band_notches=0,
    band_blocks=(Arc(8, 44, 0.085), Arc(150, 30, 0.085), Arc(220, 60, 0.085)),
    node_angles=(12, 83, 160, 238, 306), node_size=0.034,
    orbit_a=_heavier(geo.MEDIUM.orbit_a, 1.5), orbit_b=_heavier(geo.MEDIUM.orbit_b, 1.4),
    contain_width=0.024, spokes=(), particles=(), point_radius=0.075,
)  # fmt: skip

COMPACT = replace(
    geo.SMALL, name="compact", min_px=1.3,
    bezel_radius=0.955, bezel_width=0.04, tick_count=0,
    outer_radius=0.72, outer_arcs=(Arc(-20, 96, 0.12), Arc(104, 52, 0.1), Arc(182, 104, 0.12)),
    band_radius=0.52, band_width=0.1, band_blocks=(Arc(10, 76, 0.1), Arc(206, 84, 0.1)),
    node_angles=(40, 160, 280), node_size=0.075,
    orbit_a_radius=0.33, orbit_a=(Arc(30, 170, 0.07),),
    halo_radius=0.34, plasma_radius=0.24, point_radius=0.11,
)  # fmt: skip

MICRO = replace(
    geo.SMALL, name="micro", min_px=1.5,
    bezel_radius=0.95, bezel_width=0.0, tick_count=0,
    outer_radius=0.74, outer_arcs=(Arc(-30, 100, 0.17), Arc(105, 70, 0.17), Arc(205, 95, 0.17)),
    orbit_a_radius=0.44, orbit_a=(Arc(20, 120, 0.1), Arc(200, 100, 0.1)),
    halo_radius=0.30, plasma_radius=0.22, point_radius=0.15,
)  # fmt: skip

SPECS = {"emblem": EMBLEM, "standard": STANDARD, "compact": COMPACT, "micro": MICRO}
# which outer arcs, orbit arc and band nodes carry gold, per variant (indexes into the spec)
GOLD_OUTER = {"emblem": (1, 3), "standard": (1, 3), "compact": (1,), "micro": (1,)}
# which layers each variant draws: small sizes drop the fine ones instead of turning them to mush
LAYERS = {
    "emblem": ("bezel", "ticks", "outer", "energy", "band", "track", "orbits", "contain", "spokes", "particles", "core"),
    "standard": ("bezel", "ticks", "outer", "band", "track", "orbits", "contain", "core"),
    "compact": ("bezel", "outer", "simple_band", "orbits", "core"),
    "micro": ("outer", "ring", "core"),
}
GOLD_ORBIT = {"emblem": (2,), "standard": (1,), "compact": (), "micro": ()}
GOLD_NODES = {"emblem": (1, 4), "standard": (1, 3), "compact": (1,), "micro": ()}


def variant_for(diameter: float) -> str:
    if diameter >= EMBLEM_FROM:
        return "emblem"
    if diameter >= STANDARD_FROM:
        return "standard"
    if diameter >= COMPACT_FROM:
        return "compact"
    return "micro"


def logo_frame() -> ReactorFrame:
    """the still look of the logo: the idle reactor with a slightly stronger core."""
    return ReactorFrame(tint=COLORS.cyan, pulse_color=COLORS.cyan, glow=1.2, accent=1.0, node_phase=0.25,
                        angles=dict(REST_ANGLES))


class _LogoDrawing(_Drawing):
    def __init__(self, painter, radius, frame, spec, variant: str, plate: bool) -> None:
        super().__init__(painter, radius, frame, spec)
        self.variant = variant
        self.with_plate = plate

    def plate(self) -> None:
        if not self.with_plate:
            return
        # opaque deep-navy disc with a lit rim: the silhouette must read on a light or a dark taskbar
        gradient = QRadialGradient(QPointF(0, 0), self.r)
        gradient.setColorAt(0.0, qcolor(COLORS.panel, 1.0))
        gradient.setColorAt(0.55, qcolor(COLORS.background_alt, 1.0))
        gradient.setColorAt(1.0, qcolor(COLORS.background, 1.0))
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(gradient)
        self.p.drawEllipse(self.rect(1.0))
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        rim = QPen(qcolor(COLORS.blue, 0.85))
        rim.setWidthF(max(1.0, 0.018 * self.r))
        self.p.setPen(rim)
        self.p.drawEllipse(self.rect(0.995))

    def draw(self) -> None:
        self.plate()
        for layer in LAYERS[self.variant]:
            getattr(self, layer)()
        self.gold()

    def ring(self) -> None:
        """micro only: one thin blue ring between the outer segments and the core, so there is depth."""
        self.circle(0.46, self.pen(COLORS.blue, 0.9, 0.07))

    def simple_band(self) -> None:
        """the mechanical band reduced to what survives at 24-32 px: a dark ring, lit blocks, nodes."""
        s, f = self.s, self.f
        rot = f.angle_of("band")
        self.circle(s.band_radius, self.pen(COLORS.panel_elevated, 0.9, s.band_width))
        for a in s.band_blocks:
            self.arc(s.band_radius, a.start + rot, a.span, self.pen(COLORS.blue, 0.95, a.width))
        for angle in s.node_angles:
            self.dot(angle + rot, s.band_radius, s.node_size, COLORS.text, 0.95, floor=1.2)

    def gold(self) -> None:
        """metallic gold, placed with care: a few outer segments, one orbit arc, a few nodes."""
        s, f, v = self.s, self.f, self.variant
        outer_rot = f.angle_of("outer")
        for i in GOLD_OUTER[v]:
            a = s.outer_arcs[i]
            width = a.width * 1.05
            self.arc(s.outer_radius, a.start + outer_rot, a.span,
                     self.pen(COLORS.amber, 0.95, width, Qt.PenCapStyle.FlatCap))
            self.arc(s.outer_radius, a.start + outer_rot, a.span,
                     self.pen(COLORS.gold, 1.0, width * 0.72, Qt.PenCapStyle.FlatCap))
            if v in ("emblem", "standard"):  # a champagne highlight along the lit edge
                self.arc(s.outer_radius + width * 0.18, a.start + outer_rot + a.span * 0.08, a.span * 0.55,
                         self.pen(COLORS.champagne, 0.9, width * 0.22, Qt.PenCapStyle.FlatCap))
        orbit_rot = f.angle_of("orbit_a")
        for i in GOLD_ORBIT[v]:
            a = s.orbit_a[i]
            self.arc(s.orbit_a_radius, a.start + orbit_rot, a.span,
                     self.pen(COLORS.gold, 0.95, a.width * 1.1, Qt.PenCapStyle.FlatCap))
        band_rot = f.angle_of("band")
        for i in GOLD_NODES[v]:
            angle = s.node_angles[i] + band_rot
            x, y = geo.polar(angle, s.band_radius * self.r)
            self.glow(x, y, max(3.0, s.node_size * self.r * 3.2), COLORS.gold, 0.55)
            self.dot(angle, s.band_radius, s.node_size * 1.15, COLORS.champagne, 1.0, floor=1.3)


def draw_logo(painter: QPainter, diameter: float, *, plate: bool = True, frame: ReactorFrame | None = None,
              center: tuple[float, float] | None = None, variant: str | None = None) -> None:
    """paint the logo into a square of `diameter` pixels (centred on `center`, or on the painter's origin).
    `plate=False` leaves out the dark disc (for monochrome and for placing on your own background)."""
    variant = variant or variant_for(diameter)
    radius = diameter / 2 - MARGIN_PX
    if radius < 5:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if center is not None:
        painter.translate(*center)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _LogoDrawing(painter, radius, frame or logo_frame(), SPECS[variant], variant, plate).draw()
    painter.restore()


def gold_share(variant: str) -> float:
    """how many of the outer arcs are gold (the brief: gold is selective, never most of it)."""
    spec = SPECS[variant]
    return len(GOLD_OUTER[variant]) / max(1, len(spec.outer_arcs))


