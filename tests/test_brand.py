"""the logo: its sizes, its gold, its files."""

import re

import pytest
from PySide6.QtGui import QColor

from jarvis.brand import assets, logo
from jarvis.ui.tokens import COLORS


@pytest.mark.parametrize(("size", "variant"), [(512, "emblem"), (128, "emblem"), (64, "standard"), (48, "standard"),
                                               (32, "compact"), (24, "compact"), (16, "micro")])
def test_each_size_uses_its_own_variant(size, variant):
    assert logo.variant_for(size) == variant


@pytest.mark.parametrize("variant", logo.VARIANTS)
def test_every_variant_keeps_core_rings_and_distinct_arcs(variant):
    spec = logo.SPECS[variant]
    assert len(spec.outer_arcs) >= 3  # segmented, not one continuous outline
    assert spec.point_radius > 0 and spec.plasma_radius > 0  # the core
    assert "core" in logo.LAYERS[variant] and "outer" in logo.LAYERS[variant]
    for arc in spec.outer_arcs:  # deliberate gaps between segments
        assert 0 < arc.span < 180
    spans = sorted((a.start % 360, (a.start + a.span) % 360) for a in spec.outer_arcs)
    assert len(spans) == len(set(spans))


@pytest.mark.parametrize("variant", logo.VARIANTS)
def test_gold_is_selective(variant):
    assert 0 < logo.gold_share(variant) <= 0.5
    assert all(i < len(logo.SPECS[variant].outer_arcs) for i in logo.GOLD_OUTER[variant])


def test_the_logo_geometry_comes_from_the_reactor():
    from jarvis.ui import reactor_geometry as geo

    assert logo.EMBLEM.outer_radius == geo.LARGE.outer_radius and logo.EMBLEM.band_radius == geo.LARGE.band_radius
    assert logo.STANDARD.band_radius <= geo.MEDIUM.band_radius + 0.02


@pytest.mark.parametrize("size", [16, 24, 32, 48, 64, 256])
def test_every_size_is_a_solid_disc_with_a_bright_core_and_some_gold(qapp, size):
    image = assets.render_image(size)
    c = size // 2
    assert image.pixelColor(c, c).lightness() > 200  # the core is the brightest thing
    assert image.pixelColor(0, 0).alpha() == 0  # round silhouette, transparent corners
    gold = QColor(COLORS.gold)
    near = sum(1 for x in range(size) for y in range(size)
               if (px := image.pixelColor(x, y)).alpha() > 200 and abs(px.red() - gold.red()) < 40
               and abs(px.green() - gold.green()) < 40 and abs(px.blue() - gold.blue()) < 45)
    assert near >= 2  # gold is present even at 16 px
    cyan_or_blue = sum(1 for x in range(size) for y in range(size)
                       if (px := image.pixelColor(x, y)).alpha() > 200 and px.blue() > px.red() + 40)
    assert cyan_or_blue > near  # still predominantly blue-cyan


def test_the_ico_has_every_size_and_png_entries(qapp):
    import struct

    data = assets.ico_bytes()
    _, kind, count = struct.unpack_from("<HHH", data)
    assert kind == 1 and count == len(assets.ICO_SIZES)
    sizes = [struct.unpack_from("<B", data, 6 + 16 * i)[0] or 256 for i in range(count)]
    assert sizes == list(assets.ICO_SIZES)


def test_svg_files_are_vector_and_use_the_palette(qapp):
    svg = assets.icon_svg(256)
    assert svg.lstrip().startswith("<?xml") and "<svg" in svg and "<path" in svg
    colours = {c.lower() for c in assets.HEX.findall(svg)}
    assert {COLORS.cyan.lower(), COLORS.gold.lower()} <= colours
    mono = assets.recolour_svg(assets.icon_svg(256, plate=False), "#ffffff")
    assert {c.lower() for c in assets.HEX.findall(mono)} == {"#ffffff"}


def test_the_lockup_has_the_wordmark_as_outlines(qapp):
    from jarvis.ui.fonts import load_fonts

    load_fonts()
    svg = assets.lockup_svg()
    assert "<text" not in svg  # outlines: no font needed to view it
    width = float(re.search(r'viewBox="0 0 ([\d.]+) ', svg).group(1))
    assert width > 256 * 2  # icon plus word
    assert assets.lockup_svg(on_light=True) != svg


def test_write_all_makes_every_file(qapp, tmp_path):
    from jarvis.ui.fonts import load_fonts

    load_fonts()
    names = {p.name for p in assets.write_all(tmp_path)}
    for needed in ("jarvis-icon.svg", "jarvis-icon-compact.svg", "jarvis-lockup.svg", "jarvis-lockup-onlight.svg",
                   "jarvis-icon-mono-white.svg", "jarvis-icon-mono-white-256.png", "jarvis-icon-16.png",
                   "jarvis-icon-512.png", "jarvis.ico"):
        assert needed in names and (tmp_path / needed).stat().st_size > 200


def test_the_app_icon_is_the_logo(qapp):
    from jarvis.ui.icon import make_app_icon

    sizes = {s.width() for s in make_app_icon().availableSizes()}
    assert {16, 32, 256} <= sizes
