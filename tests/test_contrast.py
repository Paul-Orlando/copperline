"""Text colours in static/styles.css meet 4.5:1 contrast on the backgrounds they're used on."""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parent.parent / "static" / "styles.css").read_text(encoding="utf-8")
ROOT = re.search(r":root\s*\{(.*?)\}", CSS, re.S).group(1)
TOKENS = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", ROOT))
LIGHT_BLOCK = re.search(r':root\[data-theme="light"\]\s*\{(.*?)\}', CSS, re.S).group(1)
LIGHT = {**TOKENS, **dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", LIGHT_BLOCK))}
THEMES = {"night": TOKENS, "day": LIGHT}

# (text colour, background) pairs that appear on screen, in both themes.
TEXT_PAIRS = [
    ("text", "bg"),
    ("text", "surface"),
    ("text", "surface-2"),
    ("muted", "bg"),
    ("muted", "surface"),
    ("muted", "surface-2"),
    ("copper-strong", "surface"),
    ("copper-strong", "bg"),
    ("on-copper", "copper"),
    ("up", "surface"),
    ("up", "surface-2"),
    ("down", "surface"),
    ("down", "surface-2"),
    ("down", "bg"),
    ("on-up", "up"),
    ("on-down", "down"),
    ("bg", "text"),  # selected segment
    ("strip-text", "strip-bg"),
]


def luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("fg, bg", TEXT_PAIRS)
def test_text_contrast(theme, fg, bg):
    tokens = THEMES[theme]
    ratio = contrast(tokens[fg], tokens[bg])
    assert ratio >= 4.5, f"{theme}: --{fg} on --{bg} is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", THEMES)
def test_focus_ring_visible(theme):
    # Non-text contrast for the focus outline: at least 3:1 against the page and panels.
    tokens = THEMES[theme]
    for bg in ("bg", "surface", "surface-2"):
        assert contrast(tokens["focus"], tokens[bg]) >= 3


def test_day_mode_sets_every_colour():
    day_names = set(re.findall(r"--([\w-]+):\s*#", LIGHT_BLOCK))
    assert set(TOKENS) <= day_names, set(TOKENS) - day_names


def test_copper_accent_is_the_plan_colour():
    assert TOKENS["copper"].lower() == "#c8773a"
