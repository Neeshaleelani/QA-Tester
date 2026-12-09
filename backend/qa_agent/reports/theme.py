"""Brand palette and status colours (UI/UX Brief).

Single source of truth: the template reads these, and a test checks that every
text/background pair meets WCAG AA (4.5:1). The brief's suggested amber and orange
did not all pass, so the status fills below are slightly darker than suggested.
"""

# Brand
MAROON = "#450C3F"
SAGE = "#B9D175"
MINT = "#D9EFBD"
CREAM = "#F5FBDA"
WHITE = "#FFFFFF"

# Status fills (each is always shown with a word AND an icon, never colour alone)
CRITICAL = "#B42318"
HIGH = "#B8500A"  # brief suggested #C2570C, which is exactly on the 4.5:1 limit
AMBER = "#8A5A0A"  # brief suggested #B7791F: 3.6:1 with white, fails AA

# (foreground, background, minimum ratio) pairs actually used in the report CSS
TEXT_PAIRS = [
    (MAROON, CREAM, 4.5),
    (MAROON, MINT, 4.5),
    (MAROON, SAGE, 4.5),
    (WHITE, CRITICAL, 4.5),
    (WHITE, HIGH, 4.5),
    (WHITE, AMBER, 4.5),
    (CRITICAL, CREAM, 4.5),  # severity words used as text on the page
]


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
