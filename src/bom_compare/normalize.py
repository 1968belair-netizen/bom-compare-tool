"""Normalization helpers shared by both loaders.

Rules (plan section 4):
- Item numbers are text, trimmed. Numbers that Excel turned into floats
  (30807235.0) go back to their integer text.
- SAP pads purely numeric material numbers with leading zeros
  (000000000100036126). Those zeros are stripped for SAP only, and only when
  the whole value is digits. Macola numbers such as 099002102X are kept as-is.
- Macola dashes (308072-35) are stripped when the Macola loader asks for it.
- Units are trimmed and upper-cased. Equivalence/conversion is NOT done here;
  that is the Unit map's job (units.py).
"""

from __future__ import annotations

import math
import re

import pandas as pd


def _is_missing(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def to_text(value) -> str:
    """Return a trimmed text form of any cell value ('' for empty)."""
    if _is_missing(value):
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value).strip()


def normalize_part(value, strip_leading_zeros: bool = False, strip_dashes: bool = False) -> str:
    """Normalize an item / material number to comparable text.

    strip_dashes: Macola writes 308072-35 where SAP has 30807235.
    """
    text = to_text(value).upper()
    if strip_dashes:
        text = text.replace("-", "")
    if strip_leading_zeros and text.isdigit():
        text = text.lstrip("0") or "0"
    return text


def normalize_unit(value) -> str:
    return to_text(value).upper()


def to_number(value) -> float:
    """Parse a quantity. Accepts numbers and text like '1,5' or '2.000'."""
    if _is_missing(value):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "")
    if not text:
        return 0.0
    # 1.234,5 (German) -> 1234.5 ; 1,5 -> 1.5 ; 1,234.5 -> 1234.5
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    return float(text)


_HEADER_SPACES = re.compile(r"\s+")


def header_key(name) -> str:
    """Compare column headers loosely: case- and whitespace-insensitive."""
    return _HEADER_SPACES.sub(" ", to_text(name)).strip().lower()
