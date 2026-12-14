import colorsys
import dataclasses
import re

import pytest

from jarvis.core.state import AssistantState
from jarvis.ui import tokens as t

C = t.COLORS


def _lum(hex_color: str) -> float:
    def channel(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in t.hex_to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _all_hex() -> dict[str, str]:
    return {f.name: getattr(C, f.name) for f in dataclasses.fields(C)}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("background", "#030712"),
        ("background_alt", "#071426"),
        ("panel", "#0B1D33"),
        ("panel_elevated", "#102A46"),
        ("blue", "#087BCE"),
        ("cyan", "#36D9FF"),
        ("text", "#F2F8FF"),
        ("text_muted", "#849BB5"),
        ("success", "#42E6A4"),
        ("error", "#FF5268"),
    ],
)
def test_palette_matches_the_specification(name, expected):
    assert getattr(C, name) == expected


def test_reactor_metals_are_refined_gold_not_yellow_or_orange():
    for name in _REACTOR_METALS:
        r, g, b = (v / 255 for v in t.hex_to_rgb(getattr(C, name)))
        hue, _l, sat = colorsys.rgb_to_hls(r, g, b)
        assert 32 <= hue * 360 <= 48, f"{name} drifted off titanium gold"
        assert sat < 0.75, f"{name} is too saturated to read as metal"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("gold", "#D6B56D"), ("champagne", "#F0D69A"), ("amber", "#8F672B"), ("technical", "#496B86")],
)
def test_reactor_accent_palette(name, expected):
    assert getattr(C, name) == expected


def test_every_colour_is_a_valid_hex():
    for name, value in _all_hex().items():
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", value), name


_REACTOR_METALS = {"gold", "champagne", "amber"}  # reactor-only accents, allowed to be warm


def test_no_warm_hues_outside_the_reactor_metals():
    # warm metallic hues sit roughly between 15 and 70 degrees; only the reactor accents may
    for name, value in _all_hex().items():
        if name in _REACTOR_METALS:
            continue
        r, g, b = (v / 255 for v in t.hex_to_rgb(value))
        hue, _lightness, sat = colorsys.rgb_to_hls(r, g, b)
        degrees = hue * 360
        assert not (15 <= degrees <= 70 and sat > 0.15), f"{name} looks warm/metallic"


@pytest.mark.parametrize("surface", ["background", "background_alt", "panel", "panel_elevated"])
def test_main_text_is_highly_readable(surface):
    assert contrast(C.text, getattr(C, surface)) >= 12


@pytest.mark.parametrize("surface", ["background", "background_alt", "panel", "panel_elevated"])
def test_muted_text_meets_aa_contrast(surface):
    assert contrast(C.text_muted, getattr(C, surface)) >= 4.5


def test_status_colours_are_readable_on_the_background():
    for colour in (C.success, C.error, C.cyan, C.blue):
        assert contrast(colour, C.background) >= 4.5


def test_with_alpha_formats_for_qss():
    assert t.with_alpha("#36D9FF", 0.25) == "rgba(54, 217, 255, 0.25)"
    assert t.with_alpha("#000000", 1) == "rgba(0, 0, 0, 1)"
    with pytest.raises(ValueError):
        t.with_alpha("#000000", 1.5)


def test_derived_borders_use_cyan():
    assert C.border.startswith("rgba(54, 217, 255")
    assert C.border != C.border_strong


def test_spacing_is_on_a_4px_grid_and_increasing():
    values = [getattr(t.SPACING, f.name) for f in dataclasses.fields(t.SPACING)]
    assert all(v % 4 == 0 for v in values)
    assert values == sorted(values)


def test_radii_stay_restrained():
    values = [getattr(t.RADIUS, f.name) for f in dataclasses.fields(t.RADIUS)]
    assert values == sorted(values)
    assert max(values) <= 12


def test_durations_increase_and_stay_snappy():
    m = t.MOTION
    assert m.instant < m.fast < m.normal < m.slow <= 500
    assert m.overlay_in <= 250 and m.overlay_out <= 250


def test_fonts_are_the_three_specified_families():
    assert {t.TYPE.display, t.TYPE.body, t.TYPE.data} == {"Space Grotesk", "Inter", "IBM Plex Sans"}


def test_every_assistant_state_has_a_reactor_colour():
    assert set(t.REACTOR_COLOR) == set(AssistantState)
    assert t.REACTOR_COLOR[AssistantState.OFFLINE] == C.offline
    assert t.REACTOR_COLOR[AssistantState.COMPLETED] == C.success
    assert t.REACTOR_COLOR[AssistantState.ERROR] == C.error
    assert t.REACTOR_COLOR[AssistantState.INITIALISING] == C.gold
