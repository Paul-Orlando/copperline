"""Text colours in static/styles.css meet 4.5:1 contrast on the backgrounds they're used on."""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parent.parent / "static" / "styles.css").read_text(encoding="utf-8")
ROOT = re.search(r":root\s*\{(.*?)\}", CSS, re.S).group(1)
TOKENS = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", ROOT))

# (text colour, background) pairs that appear on screen.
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


@pytest.mark.parametrize("fg, bg", TEXT_PAIRS)
def test_text_contrast(fg, bg):
    ratio = contrast(TOKENS[fg], TOKENS[bg])
    assert ratio >= 4.5, f"--{fg} on --{bg} is {ratio:.2f}:1"


def test_focus_ring_visible():
    # Non-text contrast for the focus outline: at least 3:1 against the page and panels.
    for bg in ("bg", "surface", "surface-2"):
        assert contrast(TOKENS["focus"], TOKENS[bg]) >= 3


def test_copper_accent_is_the_plan_colour():
    assert TOKENS["copper"].lower() == "#c8773a"
