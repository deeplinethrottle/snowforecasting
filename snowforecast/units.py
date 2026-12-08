"""Snow amounts in centimetres with inches alongside, e.g. "25 cm (10 in)"."""
from __future__ import annotations

import re

CM_PER_IN = 2.54


def inches(cm: float | None) -> str:
    """Whole inches, or one decimal under 1 in (2 cm -> "0.8"); "–" when unknown."""
    if cm is None:
        return "–"
    i = cm / CM_PER_IN
    if 0 < i < 1:
        return f"{round(i, 1):g}"
    return str(int(round(i)))


_CM = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:–|-|to)\s*(\d+(?:\.\d+)?))?\s*cm\b"
    r"(?!\s*\(\s*[<~]?[\d.]+(?:\s*(?:–|-|to)\s*[\d.]+)?\s*(?:in|\")\b)",
    re.IGNORECASE,
)


def add_inches(text: str) -> str:
    """Put inches after each "N cm" or "N–M cm" in free text that doesn't already have them."""
    def sub(m: re.Match) -> str:
        a, b = float(m.group(1)), m.group(2)
        amt = f"{inches(a)}–{inches(float(b))}" if b is not None else inches(a)
        unit = "IN" if m.group(0)[-2:] == "CM" else "in"
        return f"{m.group(0)} ({amt} {unit})"
    return _CM.sub(sub, text or "")
